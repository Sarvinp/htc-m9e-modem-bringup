"""Replays the modem's table of ten AT transactions on recorded traffic and predicts which answers get lost.

usage: python replay_at_table.py RECORDING [-v] [--no-leak] [--export FILE] [--levels FILE]

  RECORDING   a traffic file (.tsv, see example/), or a folder with logcat*.txt (logcat -v time, with the radio buffer)
  -v          show every moment when the table was full
  --no-leak   the same traffic without the leak: the table never fills up
  --export    write the traffic as a small file: time from the start, channel, frame length, request name. No numbers, no text
  --levels    write how many entries were taken after every command (for a chart)

The modem, as read from its code
  - Every AT command takes one of ten entries. The final answer frees it.
  - The answer of a placeholder command (custom_test_func in the customer table) goes out as "not final".
    Its entry is never freed: a leak.
  - When no entry is free, the entries of the first channel are freed. If that does not help, the whole table is cleared.
    The answers of all commands that are running at this moment are thrown away.

The phone, as seen in its log
  - A command whose answer was thrown away gets no frame back at all, and Android sends nothing more on that channel.

The program compares both sides: "predicted" comes from the table, "seen" from the log. An entry is busy only while the modem
works on the command, so 1.5 ms of transport time is taken off.
"""
import argparse
import collections
import glob
import os
import re
import sys

ENTRIES = 10
TRANSPORT = 0.0015
MUX_CHANNEL = {1: 3, 2: 4, 3: 5, 4: 1}                     # channel of the radio daemon -> channel of the multiplexer
FIRST_CHANNEL = 1
EVENT_CHANNEL = 2                                          # this one also carries messages that the modem sends by itself
FINAL_LENGTHS = (6, 9, 18, 19)                             # OK, ERROR, +CME ERROR
INIT_LENGTHS = [9, 7, 10, 10, 10, 11, 11, 14, 10, 19]      # the start-up commands of the event channel; no. 6 is AT+CGREG=1

LINE = re.compile(r'(\d\d)-(\d\d) (\d\d):(\d\d):(\d\d\.\d+) [VDIWEFA]/(.*?)\(\s*\d+\): ?(.*)')
WRITE = re.compile(r'Write a frame on channel (\d+) with length (\d+)')
READ = re.compile(r'Get a complete frame\. ch:(\d+), ctrl:\d+, len:(\d+)')
REQUEST = re.compile(r'(\w+) pRI=\S+ p=\S+ execute on RIL_CMD_PROXY_\d using channel (\d)')


class Command:
    def __init__(self, time, channel, length, request, position):
        self.time, self.channel, self.length = time, channel, length
        self.request, self.position = request, position    # position: first, second, ... command of this request
        self.done = None                                   # time of the last answer frame
        self.lost = False
        self.leaks = ''

    def __str__(self):
        return '%s sent %s' % (self.request, clock(self.time))


def clock(seconds):
    return '%d:%06.3f' % divmod(seconds, 60) if seconds < 3600 else '%d:%02d:%06.3f' % (
        seconds // 3600, seconds // 60 % 60, seconds % 60)


# ---- input -----------------------------------------------------------------------------------------------------------
def read_logcat(folder):
    """[(seconds, kind, channel, value)] with kind W (written), R (read), X (request), START (multiplexer started)"""
    events, last = [], None
    for path in sorted(glob.glob(os.path.join(folder, 'logcat*.txt')), key=lambda p: (len(p), p)):
        rows = []
        with open(path, encoding='utf-8', errors='replace') as f:
            for line in f:
                m = LINE.match(line)
                if not m:
                    continue
                month, day, hour, minute, second, tag, text = m.groups()
                time = ((int(month) * 31 + int(day)) * 24 + int(hour)) * 3600 + int(minute) * 60 + float(second)
                if 'RILMUXD' in tag:
                    for kind, pattern in (('W', WRITE), ('R', READ)):
                        g = pattern.search(text)
                        if g:
                            rows.append((time, kind, int(g.group(1)), int(g.group(2))))
                            break
                    else:
                        if 'main(): Enter' in text:
                            rows.append((time, 'START', 0, 0))
                elif tag.strip() == 'RILC-MTK':
                    g = REQUEST.search(text)
                    if g:
                        rows.append((time, 'X', int(g.group(2)), g.group(1)))
        if rows:                                           # a second file starts with old lines that are already known
            newest = max(r[0] for r in rows)
            events += [r for r in rows if last is None or r[0] > last]
            last = newest if last is None else max(last, newest)
    events.sort(key=lambda e: e[0])
    start = events[0][0] if events else 0
    return [(t - start, kind, channel, value) for t, kind, channel, value in events]


def read_tsv(path):
    events = []
    with open(path, encoding='ascii') as f:
        for line in f:
            if line.startswith('#') or not line.strip():
                continue
            time, kind, channel, value = line.rstrip('\n').split('\t')
            events.append((float(time), kind, int(channel), value if kind == 'X' else int(value)))
    return events


def split_lives(events):
    """one list per start of the modem"""
    lives = [[]]
    for e in events:
        if e[1] == 'START':
            lives.append([])
        else:
            lives[-1].append(e)
    return lives


# ---- from frames to commands -----------------------------------------------------------------------------------------
def commands_of(life):
    commands, answers = [], collections.defaultdict(list)
    request, position = {}, collections.Counter()
    for number, (time, kind, channel, value) in enumerate(life):
        time += number * 1e-9                              # keeps the order of the log inside one millisecond
        if kind == 'X':
            request[MUX_CHANNEL[channel]] = value
            position[MUX_CHANNEL[channel]] = 0
        elif value > 0 and kind == 'W':
            position[channel] += 1
            commands.append(Command(time, channel, value, request.get(channel) or 'init', position[channel]))
        elif value > 0:
            answers[channel].append((time, value))

    by_channel = collections.defaultdict(list)
    for c in commands:
        by_channel[c.channel].append(c)
    for channel, own in by_channel.items():
        for c, following in zip(own, own[1:] + [None]):
            frames = [(t, n) for t, n in answers[channel] if t >= c.time and (following is None or t <= following.time)]
            if channel == EVENT_CHANNEL:
                final = [t for t, n in frames if n in FINAL_LENGTHS]
                c.done = final[0] if final else c.time + 0.002
            elif frames:
                c.done = frames[-1][0]                     # everything before the next command belongs to this answer
            elif following:
                c.done = c.time + 0.001
            else:
                c.lost = True

    # the placeholder commands, recognised by channel, request and length (the log does not show their text)
    start_up = by_channel[EVENT_CHANNEL]
    for i in range(len(start_up) - len(INIT_LENGTHS)):
        if [c.length for c in start_up[i:i + len(INIT_LENGTHS)]] == INIT_LENGTHS:
            start_up[i + 5].leaks = 'AT+CGREG=1 at start-up'
    for c in commands:
        if c.channel == 3 and (c.request, c.length, c.position) == ('DATA_REGISTRATION_STATE', 10, 1):
            c.leaks = 'AT+CGREG?'
        elif c.channel == 3 and (c.request, c.length, c.position) == ('SCREEN_STATE', 11, 2):
            c.leaks = 'AT+CGREG=1/2'
    return commands


# ---- the table -------------------------------------------------------------------------------------------------------
def replay(commands, leak=True):
    """([(time, commands whose answer was thrown away)], [(time, entries in use)])"""
    jobs = [(c.time, 0, c) for c in commands]
    for c in commands:                                     # the voice part of the modem sends one command to itself
        if (c.channel, c.request, c.length) == (4, 'SET_CALL_INDICATION', 14):
            inner = Command(c.time, 99, 0, 'internal command of the voice module', 0)
            inner.done = c.time + 0.001
            jobs.append((c.time + 0.0005, 1, inner))
    table, full, levels = [None] * ENTRIES, [], []
    leaks = lambda c: leak and c.leaks
    for time, _, command in sorted(jobs, key=lambda j: j[:2]):
        for i, c in enumerate(table):
            if c and not leaks(c) and c.done is not None and c.done - TRANSPORT <= time:
                table[i] = None
        if None not in table:
            table = [c if c.channel != FIRST_CHANNEL else None for c in table]
        if None not in table:
            full.append((time, [c for c in table if not leaks(c)]))
            table = [None] * ENTRIES
        table[table.index(None)] = command
        levels.append((time, ENTRIES - table.count(None)))
    return full, levels


def main(argv):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('recording')
    p.add_argument('-v', '--verbose', action='store_true')
    p.add_argument('--no-leak', action='store_true')
    p.add_argument('--export', metavar='FILE')
    p.add_argument('--levels', metavar='FILE')
    args = p.parse_args(argv)
    events = read_logcat(args.recording) if os.path.isdir(args.recording) else read_tsv(args.recording)
    if args.export:
        with open(args.export, 'w', encoding='ascii', newline='\n') as f:
            f.write('# seconds\tkind (W written, R read, X request, START multiplexer started)\tchannel\tframe length or request name\n')
            f.writelines('%.3f\t%s\t%d\t%s\n' % e for e in events if e[3] or e[1] == 'START')     # without empty frames

    predicted, seen, leaks, rows = set(), set(), collections.Counter(), []
    total = times_full = 0
    for number, life in enumerate(split_lives(events)):
        commands = commands_of(life)
        if not commands:
            continue
        full, levels = replay(commands, not args.no_leak)
        end = life[-1][0]
        lost = [c for c in commands if c.lost and end - c.time > 5]
        rows += [(number, t, n) for t, n in levels]
        total += len(commands)
        times_full += len(full)
        leaks.update(c.leaks for c in commands if c.leaks)
        predicted |= {(number, str(c)) for _, dropped in full for c in dropped}
        seen |= {(number, str(c)) for c in lost}
        if args.verbose:
            print('modem start %d: %s to %s, %d commands, %d leaks, highest level %d of %d'
                  % (number, clock(commands[0].time), clock(end), len(commands), sum(bool(c.leaks) for c in commands),
                     max(n for _, n in levels), ENTRIES))
            for time, dropped in full:
                print('   %s  table full and cleared; answers thrown away: %s' % (clock(time), ', '.join(map(str, dropped)) or 'none'))
    if args.levels:
        with open(args.levels, 'w', encoding='ascii', newline='\n') as f:
            f.write('# modem start\tseconds\tentries in use\n')
            f.writelines('%d\t%.3f\t%d\n' % r for r in rows)

    print('commands: %d   leaks: %s   table full: %d times' % (total, dict(leaks) if not args.no_leak else 'off', times_full))
    for title, found in (('predicted and seen', predicted & seen), ('only predicted', predicted - seen), ('only seen', seen - predicted)):
        print('%-19s %d' % (title + ':', len(found)))
        for number, text in sorted(found):
            print('   modem start %d: %s' % (number, text))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
