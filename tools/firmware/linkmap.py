"""Reads a GNU ld map file: which object file put which section where, and the address of every symbol.

Used by compare_builds.py and compare_maps.py.
"""
import collections
import re

_ONE_LINE = re.compile(r'^ (\S+)\s+0x([0-9a-f]+)\s+0x([0-9a-f]+)\s+(\S.*)$')
_NAME_ONLY = re.compile(r'^ (\S+)$')                       # a long section name: address and object are on the next line
_NEXT_LINE = re.compile(r'^\s+0x([0-9a-f]+)\s+0x([0-9a-f]+)\s+(\S.*)$')
_OUTPUT = re.compile(r'^(\S+)\s+0x([0-9a-f]+)\s+0x([0-9a-f]+)')
_SYMBOL = re.compile(r'^\s+0x([0-9a-f]+)\s+([A-Za-z_$][\w$.]*)\s*$')
_NUMBER = re.compile(r'\.\d+$')                            # GCC numbers its local sections (.rodata.str1.4 ...)


class LinkMap:
    """sections: {(section name, object file): [(address, size), ...]}, outputs: {name: (address, size)},
    symbols: {name: address}, fill: padding bytes"""

    def __init__(self, path):
        self.sections = collections.defaultdict(list)
        self.outputs = {}
        self.symbols = {}
        self.fill = 0
        waiting = None
        started = False
        with open(path, encoding='latin-1') as f:
            for line in f:
                line = line.rstrip('\r\n')
                if not started:
                    started = line.startswith('Linker script and memory map')
                    continue
                if waiting is not None:
                    m = _NEXT_LINE.match(line)
                    name, waiting = waiting, None
                    if m:
                        self._add(name, m.group(3), m.group(1), m.group(2))
                        continue
                if line.startswith(' *fill*'):
                    parts = line.split()
                    if len(parts) >= 3:
                        self.fill += int(parts[2], 16)
                    continue
                m = _ONE_LINE.match(line)
                if m and not m.group(1).startswith('0x'):
                    self._add(m.group(1), m.group(4), m.group(2), m.group(3))
                    continue
                m = _NAME_ONLY.match(line)
                if m and not m.group(1).startswith(('0x', '*')):
                    waiting = m.group(1)
                    continue
                m = _OUTPUT.match(line)
                if m:
                    self.outputs[m.group(1)] = (int(m.group(2), 16), int(m.group(3), 16))
                    continue
                m = _SYMBOL.match(line)
                if m:
                    self.symbols.setdefault(m.group(2), int(m.group(1), 16))

    def _add(self, name, obj, addr, size):
        self.sections[(_NUMBER.sub('.N', name), obj.strip())].append((int(addr, 16), int(size, 16)))
