"""Timeline of the calls, the network type and the data link of one recording, from Android's radio log.

usage: python call_timeline.py FOLDER [--since HH:MM:SS] [--until HH:MM:SS] [--events]

FOLDER holds logcat.txt, logcat-2.txt ... as written by boot-capture.ps1 ("logcat -v time"). A line that is in two files
counts once.

The radio log contains the dialled numbers. This tool prints none of them: every printed value is a time, a word from the
lists below, or a small number that is known to be harmless. No operator, cell, area or address is printed either.
"""
import argparse
import os
import re
import sys

NETWORK = {0: 'none', 1: 'GPRS (2G)', 2: 'EDGE (2G)', 3: 'UMTS (3G)', 9: 'HSDPA (3G)', 10: 'HSUPA (3G)', 11: 'HSPA (3G)',
           14: 'LTE', 15: 'HSPA+ (3G)', 16: 'GSM (2G)'}
STATE = {0: 'not registered', 1: 'registered', 2: 'searching', 3: 'denied', 4: 'unknown', 5: 'roaming',
         10: 'not registered', 12: 'searching', 13: 'denied', 14: 'unknown'}
MODE = {0: '3G/2G', 1: '2G only', 2: '3G only', 3: '3G/2G', 9: '4G/3G/2G', 11: '4G only', 12: '4G/3G'}
LINE = re.compile(r'^(\d\d-\d\d) (\d\d:\d\d:\d\d\.\d+) [VDIWEF]/RILJ\s*\(\s*\d+\): (.*)$')
CALL = re.compile(r'id=(\d{1,2}),([A-Z]+),toa=\d+,[a-z]+,(mo|mt)\b')
REGISTRATION = re.compile(r'< VOICE_REGISTRATION_STATE \{(\d{1,2}),[^,}]*,[^,}]*,\s*(\d{1,2})\b')
SET_MODE = re.compile(r'> REQUEST_SET_PREFERRED_NETWORK_TYPE : (\d{1,2})\b')
END_CAUSE = re.compile(r'<.*LAST_CALL_FAIL_CAUSE\D{0,12}(\d{1,3})\b')
SIGNAL = re.compile(r'UNSOL_SIGNAL_STRENGTH SignalStrength: (\d{1,2}) ')
DATA_FIELD = re.compile(r'\b(status|active|ifname)=(\w+)')


def seconds(clock):
    h, m, s = clock.split(':')
    return int(h) * 3600 + int(m) * 60 + float(s)


def read_lines(folder):
    """[(day, clock, message)] of all log files, sorted, without repeated lines"""
    names = [f for f in os.listdir(folder) if re.fullmatch(r'logcat(-\d+)?\.txt', f)]
    found = set()
    for name in names:
        with open(os.path.join(folder, name), encoding='utf-8', errors='replace') as f:
            found.update(m.groups() for m in map(LINE.match, f) if m)
    return sorted(found, key=lambda r: r[:2])


class Timeline:
    def __init__(self):
        self.events, self.calls, self.signal = [], [], {}
        self.call = None                                   # the call that is going on
        self.network = None
        self.hang_up = 0.0

    def note(self, clock, text):
        self.events.append((clock, text))

    def begin(self, clock, kind):
        if self.call is None:
            self.call = {'kind': kind, 'start': clock, 'network': self.network, 'during': [], 'states': {}}

    def feed(self, clock, text):
        self._calls(clock, text)
        self._network(clock, text)
        if '> SETUP_DATA_CALL' in text:
            self.note(clock, 'data link requested')
        elif '< SETUP_DATA_CALL' in text:
            f = dict(DATA_FIELD.findall(text))
            self.note(clock, 'data link answer: status %s, active %s, %s' % tuple(f.get(k, '?') for k in ('status', 'active', 'ifname')))
        elif '> DEACTIVATE_DATA_CALL' in text:
            self.note(clock, 'data link switched off')
        m = SIGNAL.search(text)
        if m and self.network:
            self.signal.setdefault(self.network, []).append(int(m.group(1)))

    def _calls(self, clock, text):
        if re.search(r'> DIAL\b', text):
            self.note(clock, 'dial request')
            self.begin(clock, 'outgoing')
        elif 'UNSOL_INCOMING_CALL_INDICATION' in text:
            self.note(clock, 'incoming call')
            self.begin(clock, 'incoming')
        elif re.search(r'> ANSWER\b', text):
            self.note(clock, 'answered on this phone')
            if self.call:
                self.call['answered'] = clock
        elif re.search(r'> HANGUP', text):
            self.note(clock, 'hung up on this phone')
            self.hang_up = seconds(clock)
        elif '< GET_CURRENT_CALLS' in text:
            now = CALL.findall(text)
            for _, state, direction in now:
                self.begin(clock, 'outgoing' if direction == 'mo' else 'incoming')
                if state not in self.call['states']:
                    self.call['states'][state] = clock
                    self.note(clock, 'call state %s' % state)
            if not now and self.call and self.call['states']:
                by = 'this phone' if seconds(clock) - self.hang_up < 5 else 'the other side'
                self.finish(clock, by)
                self.note(clock, 'call ended (by %s)' % by)
        else:
            m = END_CAUSE.search(text)
            if m:
                self.note(clock, 'end cause %s' % m.group(1))
                if self.calls:
                    self.calls[-1]['cause'] = m.group(1)

    def _network(self, clock, text):
        m = SET_MODE.search(text)
        if m:
            self.note(clock, 'network mode set to %s' % MODE.get(int(m.group(1)), m.group(1)))
        m = REGISTRATION.search(text)
        if not m:
            return
        state, network = STATE.get(int(m.group(1)), '?'), NETWORK.get(int(m.group(2)), '?')
        if state in ('registered', 'roaming') and network != self.network:
            self.note(clock, 'network: %s' % network)
            self.network = network
            if self.call and network not in self.call['during']:
                self.call['during'].append(network)
            if self.calls and 'after' not in self.calls[-1]:
                self.calls[-1]['after'] = '%s at %s' % (network, clock)
        elif state not in ('registered', 'roaming') and self.network != 'no network':
            self.note(clock, 'network: none (%s)' % state)
            self.network = 'no network'

    def finish(self, clock, by):
        self.call.update(end=clock, by=by)
        self.calls.append(self.call)
        self.call = None


def show(t, with_events):
    print('calls: %d' % len(t.calls))
    for i, c in enumerate(t.calls, 1):
        active = c['states'].get('ACTIVE')
        talk = '%.1f s' % (seconds(c['end']) - seconds(active)) if active and c['by'] else '-'
        ring = 'ringing there %s' % c['states'].get('ALERTING', '-') if c['kind'] == 'outgoing' else 'answered %s' % c.get('answered', '-')
        print('  %d. %s, start %s, network at the start: %s' % (i, c['kind'], c['start'], c['network']))
        print('       %s, connected %s, end %s by %s, talk time %s, end cause %s'
              % (ring, active or '-', c['end'], c['by'] or '-', talk, c.get('cause', '-')))
        print('       network during the call: %s; after it: %s' % (', '.join(c['during']) or 'no change', c.get('after', 'no change')))
    print('\nsignal by network (0 to 31; 99 = unknown is left out):')
    for network, values in t.signal.items():
        known = [v for v in values if v != 99]
        print('  %-12s %4d reports  %s' % (network, len(values), 'min %d, max %d, last %d' % (min(known), max(known), known[-1])
                                           if known else 'all unknown'))
    if with_events:
        print('\nevents:')
        for clock, text in t.events:
            print('  %s  %s' % (clock, text))


def main(argv):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('folder')
    p.add_argument('--since', default='00:00:00')
    p.add_argument('--until', default='99')
    p.add_argument('--events', action='store_true')
    args = p.parse_args(argv)
    timeline = Timeline()
    for _, clock, text in read_lines(args.folder):
        if args.since <= clock <= args.until:
            timeline.feed(clock, text)
    if timeline.call:
        timeline.finish('(still going on at the end of the log)', '')
    show(timeline, args.events)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
