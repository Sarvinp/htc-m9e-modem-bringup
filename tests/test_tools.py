"""Tests of the tools and the patches. They need no phone, no firmware and no extra package.

    python -m unittest discover tests

All data here is made up, except tools/logs/example/at-traffic.tsv: that is the traffic of a real test, reduced to time,
channel, frame length and request name.
"""
import contextlib
import hashlib
import io
import os
import re
import struct
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, 'tools', d) for d in ('firmware', 'logs', 'capture')]

import analyze_capture
import call_timeline
import compare_builds
import compare_maps
import replay_at_table
from cstruct import Layout
from elf32 import FUNC, OBJECT, Elf
from mask import mask
from thumb import branch_target, sweep


def output_of(function, *arguments):
    """(what the tool prints, exit code)"""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = function(list(arguments))
    return out.getvalue(), code


def branch(address, target, link=True):
    """the four bytes of BL (or B.W) at address"""
    distance = target - address - 4
    s = int(distance < 0)
    bit = lambda n: distance >> n & 1
    first = 0xf000 | s << 10 | distance >> 12 & 0x3ff
    second = 0x9000 | link << 14 | (1 - (bit(23) ^ s)) << 13 | (1 - (bit(22) ^ s)) << 11 | distance >> 1 & 0x7ff
    return struct.pack('<HH', first, second)


def make_elf(path, code_addr, code, data_addr, data, symbols):
    """a small but complete ELF file with .text and .data. symbols: [(name, address, size, kind)]"""
    names = b'\0.text\0.data\0.symtab\0.strtab\0.shstrtab\0'
    strings, table = b'\0', bytes(16)
    for name, addr, size, kind in symbols:
        table += struct.pack('<IIIBBH', len(strings), addr | (kind == FUNC), size, 0x10 | kind, 0, 1 if kind == FUNC else 2)
        strings += name.encode() + b'\0'
    parts = [('.text', 1, 6, code_addr, code, 0), ('.data', 1, 3, data_addr, data, 0), ('.symtab', 2, 0, 0, table, 4),
             ('.strtab', 3, 0, 0, strings, 0), ('.shstrtab', 3, 0, 0, names, 0)]
    offset, body, sections = 52 + 2 * 32, b'', [bytes(40)]
    segments = b''
    for name, kind, flags, addr, content, link in parts:
        sections.append(struct.pack('<10I', names.index(name.encode()), kind, flags, addr, offset + len(body), len(content), link, 0, 4,
                                    16 if kind == 2 else 0))
        if flags:
            segments += struct.pack('<8I', 1, offset + len(body), addr, addr, len(content), len(content), 5, 4)
        body += content + bytes(-len(content) % 4)
    header = b'\x7fELF\x01\x01\x01' + bytes(9) + struct.pack('<HHIIIIIHHHHHH', 2, 40, 1, code_addr, 52, offset + len(body), 0, 52, 32, 2,
                                                          40, len(sections), len(sections) - 1)
    with open(path, 'wb') as f:
        f.write(header + segments + body + b''.join(sections))


class InTemporaryFolder(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = lambda *name: os.path.join(folder.name, *name)

    def write(self, text, *name):
        os.makedirs(os.path.dirname(self.path(*name)), exist_ok=True)
        with open(self.path(*name), 'wb') as f:
            f.write(text if isinstance(text, bytes) else text.encode())
        return self.path(*name)


class Firmware(InTemporaryFolder):
    def test_branches(self):
        for address, target in ((0x1000, 0x1100), (0x1000, 0x0800), (0x6a6e84, 0xe1b2c), (0x100000, 0x100004 + 0xfffffe)):
            self.assertEqual(branch_target(branch(address, target), 0, address), target)
            self.assertEqual(branch_target(branch(address, target, link=False), 0, address), target)
        self.assertIsNone(branch_target(bytes.fromhex('0020704700bf00bf'), 0, 0x1000))

    def test_sweep_does_not_read_a_literal_as_code(self):
        # ldr r0, [pc, #4]; bl 0x2000; bx lr; literal 0x20001234
        code = bytes.fromhex('0148') + branch(0x1002, 0x2000) + bytes.fromhex('7047') + struct.pack('<I', 0x20001234)
        make_elf(self.path('a.elf'), 0x1000, code + bytes(0x300), 0x8000, b'data', [('f', 0x1000, 8, FUNC)])
        elf = Elf(self.path('a.elf'))
        _, items = sweep(elf, 0x1000, 8)
        self.assertEqual(items, [(0, 'ins', 2), (2, 'call', 4), (6, 'ins', 2), (8, 'lit', 4)])

    def test_elf(self):
        make_elf(self.path('a.elf'), 0x1000, bytes(64), 0x8000, bytes(range(32)),
                 [('f', 0x1000, 8, FUNC), ('table', 0x8010, 8, OBJECT)])
        elf = Elf(self.path('a.elf'))
        self.assertEqual(elf.symbol('f').addr, 0x1000)     # without the Thumb bit
        self.assertEqual((elf.symbol_at(0x8013)[0].name, elf.symbol_at(0x8013)[1]), ('table', 3))
        self.assertEqual(elf.read(0x8010, 4), bytes([16, 17, 18, 19]))
        self.assertIsNone(elf.symbol_at(0x8018))
        self.assertEqual(elf.section_at(0x8000).name, '.data')

    def test_struct_offsets(self):
        layout = Layout('typedef unsigned short port;\n'
                        'typedef struct { signed char x; int y[2]; } inner;\n'
                        'typedef struct { char a; port b; inner c[2]; char d[(1+1)*2]; char e; } outer;')
        fields, size, align = layout.flat('outer')
        self.assertEqual([(f[3], f[0], f[1]) for f in fields],
                         [('a', 0, 1), ('b', 2, 2), ('c[0].x', 4, 1), ('c[0].y[0]', 8, 4), ('c[0].y[1]', 12, 4), ('c[1].x', 16, 1),
                          ('c[1].y[0]', 20, 4), ('c[1].y[1]', 24, 4), ('d[0]', 28, 1), ('d[1]', 29, 1), ('d[2]', 30, 1),
                          ('d[3]', 31, 1), ('e', 32, 1)])
        self.assertEqual((size, align), (36, 4))

    def build(self, name, shift, value):
        """a build of one program: "shift" bytes of new code move the function helper; value is in a table"""
        helper = 0x1010 + shift
        code = branch(0x1000, helper) + struct.pack('<I', helper | 1) + bytes.fromhex('00bf') * 4 + bytes(shift) + bytes.fromhex('7047c046')
        make_elf(self.path(name + '.elf'), 0x1000, code, 0x8000, struct.pack('<II', 7, value), [('main', 0x1000, 8, FUNC)])
        lines = ['Linker script and memory map', '', '.text           0x00001000 0x%08x' % len(code),
                 ' .text.main     0x00001000 0x00000010 main.o', '                0x00001000                main']
        if shift:
            lines.append(' .text.new      0x00001010 0x%08x new.o' % shift)
        lines += [' .text.helper   0x%08x 0x00000004 helper.o' % helper,
                 '                0x%08x                helper' % helper, '.data           0x00008000 0x00000008',
                 ' .data.table    0x00008000 0x00000008 table.o', '                0x00008000                table']
        self.write('\n'.join(lines) + '\n', name + '.map')
        return self.path(name + '.elf'), self.path(name + '.map')

    def test_builds_only_the_real_change_is_left(self):
        old, new = self.build('old', 0, 1), self.build('new', 8, 2)
        text, code = output_of(compare_builds.main, *old, *new)
        self.assertEqual(code, 0)
        self.assertIn('because a pointer target moved: 1\n', text)
        self.assertIn('call or jump whose target moved: 1\n', text)
        self.assertRegex(text, r'other differing words: 1, by input section of A:\n +1  \.data\.table +table\.o')
        text, _ = output_of(compare_maps.main, old[1], new[1])
        self.assertIn('helper at 0x00001010, move +8', text)


class Logs(InTemporaryFolder):
    EXAMPLE = os.path.join(ROOT, 'tools', 'logs', 'example', 'at-traffic.tsv')

    def test_recorded_traffic(self):
        """the main result of docs/lost-answers.md"""
        text, _ = output_of(replay_at_table.main, self.EXAMPLE)
        self.assertIn('commands: 1790 ', text)
        self.assertIn('table full: 9 times', text)
        self.assertIn('predicted and seen: 6\n', text)
        self.assertIn('only predicted:     0\n', text)
        self.assertIn('only seen:          0\n', text)
        text, _ = output_of(replay_at_table.main, self.EXAMPLE, '--no-leak')
        self.assertIn('table full: 0 times', text)

    def test_ten_leaks_fill_the_table(self):
        events = [(0.0, 'START', 0, 0)]
        for i in range(9):                                 # nine commands whose entry is never freed
            events += [(i + 1.0, 'X', 1, 'DATA_REGISTRATION_STATE'), (i + 1.0, 'W', 3, 10), (i + 1.01, 'R', 3, 6)]
        events += [(20.0, 'X', 2, 'SLOW'), (20.0, 'W', 4, 12),                                    # still running at 20.5 s
                   (20.5, 'X', 3, 'OTHER'), (20.5, 'W', 5, 9), (20.51, 'R', 5, 6), (30.0, 'W', 1, 9), (30.01, 'R', 1, 6)]
        path = self.path('traffic.tsv')
        with open(path, 'w') as f:
            f.writelines('%.3f\t%s\t%d\t%s\n' % e for e in events)
        text, _ = output_of(replay_at_table.main, path)
        self.assertIn("leaks: {'AT+CGREG?': 9}   table full: 1 times", text)
        self.assertRegex(text, r'predicted and seen: 1\n +modem start 1: SLOW sent 0:20\.000')

    def test_calls_without_numbers(self):
        number = '5550100199'
        line = '12-23 10:%s D/RILJ    (  900): [0001]%s\n'
        self.write(''.join(line % l for l in (
            ('00:00.000', '< VOICE_REGISTRATION_STATE {1, 0001, 00000001, 14, 0}'),
            ('00:10.000', '> DIAL'),
            ('00:12.000', '< VOICE_REGISTRATION_STATE {1, 0001, 00000001, 9, 0}'),
            ('00:13.000', '< GET_CURRENT_CALLS  [id=1,ALERTING,toa=129,norm,mo,0,voc,noevp,%s,cli=1,,1] ' % number),
            ('00:20.000', '< GET_CURRENT_CALLS  [id=1,ACTIVE,toa=129,norm,mo,0,voc,noevp,%s,cli=1,,1] ' % number),
            ('00:50.500', '< GET_CURRENT_CALLS  '),
            ('00:50.600', '< LAST_CALL_FAIL_CAUSE {16}'))), 'logcat.txt')
        text, _ = output_of(call_timeline.main, self.path(), '--events')
        self.assertIn('1. outgoing, start 10:00:10.000, network at the start: LTE', text)
        self.assertIn('by the other side, talk time 30.5 s, end cause 16', text)
        self.assertIn('network during the call: HSDPA (3G)', text)
        self.assertNotIn(number, text)

    def test_mask(self):
        for raw, masked in (
                ('dial +15550100199 now', 'dial # now'), ('id 001010123456789', 'id #'), ('wifi 02:00:5e:10:00:ff up', 'wifi MAC up'),
                ('to 8.8.8.8 from 192.168.1.20 and 127.0.0.1', 'to PUBLIC.x.x.x from 192.x.x.x and 127.0.0.1'),
                ('addr 2001:db8:0:1:2:3:4:5', 'addr IPV6'), ('lac=1234 cid: 56789', 'lac=# cid: #'), ('+CREG: 1,"12AB","01234567"', '+CREG: 1,"ID","ID"'),
                ('12-23 10:01:02.345 uptime 123456', '12-23 10:01:02.345 uptime 123456')):
            self.assertEqual(mask(raw), masked)


class Capture(InTemporaryFolder):
    def test_first_failure(self):
        kernel = ['[ccci1/mcd]CLDMA modem is starting', '[ccci1/mcd]CLDMA modem started', '[ccci1/mcd]MD exception HIF 0']
        times = (8.0, 9.0, 10.1, 40.0, 41.0, 42.1)         # two starts of the modem, both fail
        self.write(''.join('12-23 10:00:%02d.000 <4>[%12.6f] %s\n' % (t, t, x) for t, x in zip(times, kernel * 2)), 'devlog', 'kernel_log')
        record = bytearray(0x600)
        record[0x100] = 5                                  # assert
        struct.pack_into('<I', record, 0x110, 1100000)
        record[0x119:0x11c] = b'EL1'
        record[0x1d8:0x1ed] = b'ephy_rf_error_check.c'
        struct.pack_into('<I', record, 0x1f0, 171)
        record[0x300:0x30c] = b'[LoadInfo](x'
        self.write(bytes(record), 'mdlog-dump.bin')
        text, _ = output_of(analyze_capture.main, self.path())
        self.assertIn('starts of the modem: 2', text)
        self.assertIn('RESULT: first failure in start 1 at 10.10 s -> assert ephy_rf_error_check.c:171', text)
        self.assertIn('task EL1, 1.10 s after the start of the modem', text)
        self.assertIn('never switch the check off', text)

    def test_quiet_restart(self):
        self.write(''.join('[%12.6f] [ccci1/mcd]CLDMA modem is starting\n[%12.6f] md_s=3 \n' % (t, t + 2) for t in (8, 300)), 'kmsg.txt')
        text, _ = output_of(analyze_capture.main, self.path())
        self.assertIn('no failure in this boot, but Android restarted the modem 1 time(s)', text)

    def test_mask(self):
        self.assertEqual(analyze_capture.mask('card 001010123456789, serial AB1CD23456EF'), 'card 001***, serial AB1***')


class Patches(unittest.TestCase):
    FOLDER = os.path.join(ROOT, 'patches')

    def test_form(self):
        """line counts of every hunk, and one line in SHA256SUMS for every changed file"""
        with open(os.path.join(self.FOLDER, 'SHA256SUMS')) as f:
            listed = [re.fullmatch(r'[0-9a-f]{64}  (.+)\n', line).group(1) for line in f]
        found = []
        for name in sorted(n for n in os.listdir(self.FOLDER) if n.endswith('.patch')):
            with open(os.path.join(self.FOLDER, name), 'rb') as f:
                data = f.read()
            self.assertNotIn(b'\r\n', data, name)
            old = new = 0
            for line in data.split(b'\n')[:-1]:
                m = re.match(rb'@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@', line)
                if old or new:
                    if line[:1] != b'\\':
                        self.assertIn(line[:1], (b' ', b'-', b'+'), name)
                        old -= line[:1] != b'+'
                        new -= line[:1] != b'-'
                elif m:
                    old, new = int(m.group(1) or 1), int(m.group(2) or 1)
                elif line.startswith(b'+++ b/'):
                    found.append(line[6:].decode())
            self.assertEqual((old, new), (0, 0), name)
        self.assertEqual(sorted(found), sorted(listed))
        self.assertEqual(len(found), 15)


if __name__ == '__main__':
    unittest.main()
