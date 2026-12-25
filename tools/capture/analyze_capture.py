"""Finds the first failure of the modem in one recording made by boot-capture.ps1.

usage: python -I analyze_capture.py FOLDER [--elf MODEM.elf] [--kal kal_error_code.h]

A modem that crashes at every start leaves hundreds of error messages. Only the first one of the first start matters; all later
ones are echoes. This tool splits the kernel log into the "lives" of the modem, shows how far each life got, and prints the
first failure together with the modem's own exception record.

Input (everything is optional, whatever the recording has):
  devlog/kernel_log*   the kernel log that the phone keeps itself, also gzip-packed parts
  dmesg-arm.txt, kmsg.txt, dmesg-final.txt   the kernel log recorded by dev-capture.sh
  mdlog-dump.bin       memory of the modem after an exception; it holds the exception record
  ex_info.txt          the kernel's copy of that record
  poll.tsv, logcat*.txt, summary.txt
  --elf                the image under test: turns the address in the record into a function name
  --kal                kal_error_code.h of the modem source: turns an error number into its name

Long numbers and serial numbers are masked in everything that is printed. The raw files stay private.
"""
import argparse
import bisect
import collections
import datetime
import gzip
import os
import re
import struct
import sys

MASKS = [(re.compile(r'(?<!\d)(\d{3})\d{9,14}(?!\d)'), r'\1***'),              # card and device identifiers
         (re.compile(r'\b([A-Z]{2}\d)[0-9A-Z]{9}\b'), r'\1***')]               # serial number
KERNEL_TIME = re.compile(r'(?:<\d+>)?\[\s*(\d+\.\d+)\]')
WALL_CLOCK = re.compile(r'^(\d\d-\d\d \d\d:\d\d:\d\d)')

LIFE_START = re.compile(r'\[ccci1/mcd\]CLDMA modem is starting')
STEPS = [('image loaded, signature accepted', re.compile(r'sign check success|Load /etc/firmware/modem')),
         ('modem started', re.compile(r'CLDMA modem started')),
         ('modem ready', re.compile(r'md_s=3\b')),
         ('radio daemon connected', re.compile(r'by mtkrild'))]
FAILURES = [
    ('exception', re.compile(r'MD exception|exception type\s*\(?\d+|md1 exception|mdee', re.I)),
    # only lines of the modem driver count: other drivers also print "line=..." about their own source
    ('assert', re.compile(r'\[ccci\d*/\w+\]\s*(filename\s*=\s*\S+|line\s*=\s*\d+)', re.I)),
    ('fatal', re.compile(r'fatal error code|Fatal error', re.I)),
    ('flag', re.compile(r'ril\.mux\.ee\.md1\s*[=:]\s*1\b', re.I)),
    ('processor', re.compile(r'data abort|prefetch abort|undefined instruction|'
                             r'(?<!kick )(wdt|watchdog)\s*(timeout|bark|bite|reset|irq)', re.I)),
]
KNOWN = [
    (re.compile(r'ephy_rf_error_check\.c(:|,\s*)171\b', re.I),
     'LTE front-end table and band list do not fit together; the parameters are mode (0 receive, 1 transmit), band, row',
     'compare the tables of this build with those of the stock modem, slot by slot; never switch the check off'),
    (re.compile(r'ephy_rf_error_check|ephy.*\b(85|135|177)\b', re.I), 'a row of an LTE front-end table is not valid',
     'find the row in the data; the check is right'),
    (re.compile(r'mml1|(:|,\s*)387\b', re.I), 'empty rows in a common radio table', 'data, not code'),
    (re.compile(r'wrevent|(:|,\s*)529\b', re.I), '3G transmit events without valid data', 'check which version of the 3G records is read'),
    (re.compile(r'RFD_MIPIevent', re.I), 'the signal processor found an empty entry in the radio tables',
     'compare the event tables with the stock modem'),
    (re.compile(r'code 0x209\b.*task SIM|STACKOVERFLOW_BY_MPU.*SIM', re.I), 'the stack of the SIM task ran over',
     'look for code that calls itself again; a larger stack only delays it'),
]
EXCEPTIONS = ['invalid', 'undefined instruction', 'SWI', 'prefetch abort', 'data abort', 'assert', 'fatal error (task)',
              'fatal error (buffer)', 'lockup', 'assert with dump', 'assert (native)', 'DSP assert', 'DSP exception',
              'DSP fatal error', 'stack access']


def mask(text):
    for pattern, replacement in MASKS:
        text = pattern.sub(replacement, text)
    return text


class Recording:
    def __init__(self, folder):
        self.folder = folder
        self.boot_clock = ''                               # wall clock of uptime 0, "MM-DD HH:MM:SS"

    def path(self, *name):
        return os.path.join(self.folder, *name)

    def lines(self, *name):
        path = self.path(*name)
        if not os.path.exists(path):
            return []
        with open(path, 'rb') as f:
            data = f.read()
        if data[:2] == b'\x1f\x8b':
            data = gzip.decompress(data)
        return data.decode('utf-8-sig', 'replace').splitlines()

    def rotated(self, prefix):
        """prefix.N ... prefix.1, prefix: oldest first"""
        if not os.path.isdir(self.path('devlog')):
            return []
        names = [n for n in os.listdir(self.path('devlog')) if re.fullmatch(re.escape(prefix) + r'(\.\d+)?', n)]
        return sorted(names, key=lambda n: -int(n.rsplit('.', 1)[1]) if '.' in n else 0)

    def kernel(self):
        """[(uptime, text)] of the current boot only"""
        rows = []
        for name in self.rotated('kernel_log'):
            for line in self.lines('devlog', name):
                m = KERNEL_TIME.search(line)
                if m:
                    w = WALL_CLOCK.match(line[:m.start()])
                    clock = datetime.datetime.strptime('2000-' + w.group(1), '%Y-%m-%d %H:%M:%S') if w else None
                    rows.append((float(m.group(1)), line[m.end():].strip(), clock))
        # The uptime starts again at every boot, but lines of one boot can also step back a few seconds. So a small step back
        # counts as a new boot only if the wall clock says that the phone was started after the line before it was written.
        start = 0
        for i in range(1, len(rows)):
            back = rows[i - 1][0] - rows[i][0]
            if back > 100:
                start = i
            elif back > 5 and rows[i - 1][2] and rows[i][2]:
                if rows[i][2] - datetime.timedelta(seconds=rows[i][0] - 5) >= rows[i - 1][2]:
                    start = i
        rows = rows[start:]
        for uptime, _, clock in rows:
            if clock:
                self.boot_clock = (clock - datetime.timedelta(seconds=uptime)).strftime('%m-%d %H:%M:%S')
                break
        rows = [r[:2] for r in rows]
        for name in ('dmesg-arm.txt', 'kmsg.txt', 'dmesg-final.txt'):
            for line in self.lines(name):
                m = KERNEL_TIME.search(line)
                if m:
                    rows.append((float(m.group(1)), line[m.end():].strip()))
        return sorted(dict.fromkeys(rows), key=lambda r: r[0])

    def exception_info(self):
        """texts of /proc/ccci_ex_info without the time in front"""
        return [re.sub(r'^\d{8} [\d:.]+,\s*', '', line.split('modem fatal:', 1)[1].strip())
                for line in self.lines('ex_info.txt') if 'modem fatal:' in line]

    def exception_record(self):
        """The modem writes a 512-byte record before it dies; it lies right before the text "[LoadInfo](" in the dump.
        +0 type, +2 number, +0x10 clock in microseconds, +0x19 task, +0xB0 return address, +0xD8 file and line of an assert,
        or code, address and task of a fatal error."""
        if not os.path.exists(self.path('mdlog-dump.bin')):
            return None
        with open(self.path('mdlog-dump.bin'), 'rb') as f:
            data = f.read()
        text = lambda at, size: mask(re.sub(r'[^\x20-\x7e]', '.', data[at:at + size].split(b'\0', 1)[0].decode('latin-1')))
        word = lambda at: struct.unpack_from('<I', data, at)[0]
        for m in re.finditer(rb'\[LoadInfo\]\((?!%s)', data):
            at = m.start() - 0x200
            if at >= 0 and 1 <= data[at] < len(EXCEPTIONS):
                r = {'type': EXCEPTIONS[data[at]], 'task': text(at + 0x19, 8), 'after': word(at + 0x10) / 1e6, 'return': word(at + 0xb0)}
                if data[at] in (5, 10, 11):
                    r.update(file=text(at + 0xd8, 24), line=word(at + 0xf0))
                else:
                    r.update(code=word(at + 0xd8), address=word(at + 0xdc), task=text(at + 0xf8, 8))
                return r
        return None


def error_name(path, code):
    """name of an error number in kal_error_code.h, where most numbers are only "the one before plus one" """
    value = -1
    if path:
        with open(path, encoding='utf-8', errors='replace') as f:
            for line in f:
                m = re.match(r'\s*X_KAL_ERROR(_ASSIGN)?\(\s*(\w+)(?:\s*,\s*(0x[0-9a-fA-F]+|\d+))?', line)
                if m:
                    value = int(m.group(3), 0) if m.group(1) else value + 1
                    if value == code:
                        return m.group(2)
    return ''


def function_at(path, address):
    if not path:
        return ''
    with open(path, 'rb') as f:
        data = f.read()
    table, = struct.unpack_from('<I', data, 0x20)
    size, count = struct.unpack_from('<HH', data, 0x2e)
    sections = [struct.unpack_from('<10I', data, table + i * size) for i in range(count)]
    functions = []
    for s in sections:
        if s[1] == 2:
            for at in range(s[4], s[4] + s[5], 16):
                name, value, length, info = struct.unpack_from('<IIIB', data, at)
                if info & 0xf == 2 and value:
                    functions.append((value & ~1, length, sections[s[6]][4] + name))
    functions.sort()
    i = bisect.bisect_right(functions, (address & ~1, 1 << 32, 0)) - 1
    if i >= 0 and functions[i][0] <= address & ~1 < functions[i][0] + max(functions[i][1], 2):
        at = functions[i][2]
        return '%s+0x%x' % (data[at:data.index(b'\0', at)].decode('ascii', 'replace'), (address & ~1) - functions[i][0])
    return ''


def split_lives(kernel):
    lives, current, started = [], [], False
    for row in kernel:
        if LIFE_START.search(row[1]):
            if started:
                lives.append(current)
                current = []
            started = True
        current.append(row)
    return lives + [current] if current else lives


def report_lives(lives):
    """prints every life; returns (number, uptime, lines) of the first failure and the lives that ended without one"""
    first, quiet = None, []
    for number, life in enumerate(lives, 1):
        print('\nstart %d of the modem: %.1f s to %.1f s' % (number, life[0][0], life[-1][0]))
        for name, pattern in STEPS:
            at = next((t for t, text in life if pattern.search(text)), None)
            if at is not None:
                print('    reached: %s at %.2f s' % (name, at))
        failed = [(t, kind, text) for t, text in life for kind, pattern in FAILURES if pattern.search(text)]
        if failed:
            block = [f for f in failed if f[0] - failed[0][0] <= 2.0]
            print('    FIRST FAILURE at %.3f s:' % failed[0][0])
            for t, kind, text in block[:10]:
                print('      [%10.3f] %-9s %s' % (t, kind, mask(text)[:140]))
            first = first or (number, failed[0][0], [text for _, _, text in block])
        else:
            print('    no failure')
            if number < len(lives):
                quiet.append(number)
    if quiet:
        print('\n%d restart(s) without a modem exception (after start %s): Android restarted the modem.\n'
              '  Look for the radio daemon and "MD Reset" in logcat at these times.' % (len(quiet), ', '.join(map(str, quiet))))
    return first, quiet


def report_android(rec):
    poll = rec.lines('poll.tsv')
    value = lambda line, key: (re.search(key + r'=([^|]*)', line) or [0, ''])[1].strip() or '-'
    last = None
    if poll:
        print('\nstate of the phone (uptime in s):')
    for line in poll:
        now = tuple(value(line, k) for k in ('sim', 'net', 'ee'))
        if now != last:
            print('  %9s  SIM %-10s network %-8s modem exception %s' % ((line.split('|')[0],) + now))
            last = now
    parts = sorted((n for n in os.listdir(rec.folder) if re.fullmatch(r'logcat(-\d+)?\.txt', n)), key=lambda n: (len(n), n))
    log = [line for n in parts for line in rec.lines(n)] + [line for n in rec.rotated('system_log') for line in rec.lines('devlog', n)]
    log = [line for line in log if not WALL_CLOCK.match(line) or line[:14] >= rec.boot_clock]
    if log:
        print('\nAndroid (first time, wall clock; boot at %s):' % (rec.boot_clock or '?'))
        for name, pattern in (('SIM ready', r'APPSTATE_READY'), ('registered', r'mVoiceRegState\s*=\s*0|IN_SERVICE'),
                              ('signal', r'SignalStrength:\s*-?\d+\s+-?\d+')):
            hit = next((line for line in log if re.search(pattern, line, re.I)), None)
            print('  %-12s %s' % (name, hit[:18] if hit else 'not seen'))


def main(argv):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('folder')
    p.add_argument('--elf')
    p.add_argument('--kal')
    args = p.parse_args(argv)
    rec = Recording(args.folder)
    print('recording: %s' % os.path.basename(os.path.abspath(args.folder)))
    for line in rec.lines('summary.txt'):
        print('  ' + line)
    kernel = rec.kernel()
    lives = split_lives(kernel)
    if kernel:
        print('\nkernel lines of this boot: %d, starts of the modem: %d, from %.1f s to %.1f s'
              % (len(kernel), len(lives), kernel[0][0], kernel[-1][0]))
    first, quiet = report_lives(lives)

    record, text = rec.exception_record(), ''
    if record and 'file' in record:
        text = 'assert %s:%d' % (record['file'], record['line'])
    elif record:
        text = 'fatal error code %d (code 0x%x) %s task %s entry 0x%08x %s' % (
            record['code'], record['code'], error_name(args.kal, record['code']), record['task'], record['address'],
            function_at(args.elf, record['address']))
    print('\nexception record of the modem: %s' % (text or 'none'))
    if record:
        print('    %s, task %s, %.2f s after the start of the modem, called from 0x%08x %s'
              % (record['type'], record['task'], record['after'], record['return'], function_at(args.elf, record['return'])))
    info = rec.exception_info()
    if info:
        print('\nthe kernel\'s copy, %d entries:' % len(info))
        for entry, n in collections.Counter(info).most_common(5):
            print('  %4d x  %s' % (n, mask(entry)[:140]))
        text = text or mask(info[0])

    print('\n' + '=' * 72)
    if first or text:
        print('RESULT: %s%s' % ('first failure in start %d at %.2f s' % first[:2] if first else 'no failure in the kernel log',
                                ' -> ' + text if text else ''))
        everything = ' '.join((first[2] if first else []) + [text] + info[:1])
        for pattern, meaning, advice in KNOWN:
            if pattern.search(everything):
                print('  meaning: %s\n  next:    %s' % (meaning, advice))
                break
    else:
        print('RESULT: no failure in this boot' + (', but Android restarted the modem %d time(s)' % len(quiet) if quiet else ''))
    report_android(rec)
    print('\nThe raw logs in this folder can hold phone numbers and card identifiers: keep them private.')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
