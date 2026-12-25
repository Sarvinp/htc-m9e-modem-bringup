"""Compares two builds of the same firmware word by word and explains every difference.

usage: python compare_builds.py A.elf A.map B.elf B.map

A change of a few source lines moves everything behind it, so two images can differ in thousands of words although almost
nothing changed. With the two linker maps this tool sorts the differences:
  - pointers whose target moved;
  - Thumb calls and jumps (BL, BLX, B.W) whose target moved;
  - pointers into merged string sections that still point to the same text.
What is left is the real change. It is listed by input section and object file. No data bytes are printed.

Example from this project: 15,993 words differed, and 15,970 were explained as above. The last 23 were looked at one by one:
17 were the change itself, six were addresses and gaps at the edge of the moved part, which this tool cannot assign.
"""
import bisect
import collections
import struct
import sys

from linkmap import LinkMap
from thumb import branch_target

NOT_LOADED = ('.debug', '.comment', '.ARM.attributes', '.note', '.stab', '.gnu.attributes')
NO_SECTION = ('(no section)', '')


class Build:
    """the loadable segments of an ELF file and the loaded sections of its map"""

    def __init__(self, elf_path, map_path):
        ld = LinkMap(map_path)
        self.symbols = ld.symbols
        self.sections = {k: v for k, v in ld.sections.items() if not k[0].startswith(NOT_LOADED)}
        with open(elf_path, 'rb') as f:
            data = f.read()
        header, = struct.unpack_from('<I', data, 0x1c)
        size, count = struct.unpack_from('<HH', data, 0x2a)
        self.segments = []                                 # (address, load address, bytes)
        for i in range(count):
            kind, offset, addr, load, in_file = struct.unpack_from('<5I', data, header + i * size)
            if kind == 1 and in_file:
                self.segments.append((addr, load, data[offset:offset + in_file]))
        spans = sorted((a, a + n, key) for key, places in self.sections.items() for a, n in places if n)
        self._spans, self._starts = spans, [s[0] for s in spans]

    def owner(self, addr):
        """(section name, object file) that holds addr"""
        i = bisect.bisect_right(self._starts, addr) - 1
        while i >= 0:
            if addr < self._spans[i][1]:
                return self._spans[i][2]
            i -= 1
        return NO_SECTION

    def text(self, addr):
        """the string at addr, or None"""
        for start, _, data in self.segments:
            if start <= addr < start + len(data):
                end = data.find(b'\0', addr - start)
                return data[addr - start:end] if 0 <= end - (addr - start) < 512 else None
        return None

    def strings(self, key):
        """how often each string occurs in the merged string section of one object file"""
        found = collections.Counter()
        for addr, size in self.sections.get(key, []):
            for start, _, data in self.segments:
                if start <= addr < start + len(data):
                    found.update(t for t in data[addr - start:addr - start + size].split(b'\0') if t)
        return found


class AddressMap:
    """turns an address of build A into the address of the same thing in build B"""

    def __init__(self, a, b):
        shift = {}
        for key in set(a.sections) & set(b.sections):
            for (x, size), (y, _) in zip(a.sections[key], b.sections[key]):
                if size and (x or y):
                    shift[x] = y - x
        for name in set(a.symbols) & set(b.symbols):
            shift.setdefault(a.symbols[name], b.symbols[name] - a.symbols[name])
        self._keys = sorted(shift)
        self._shift = [shift[k] for k in self._keys]

    def __call__(self, addr):
        i = bisect.bisect_right(self._keys, addr) - 1
        return addr + (self._shift[i] if i >= 0 else 0)


def halfword(data, offset):
    return struct.unpack_from('<H', data, offset)[0] if 0 <= offset <= len(data) - 2 else None


def is_moved_branch(da, a_addr, db, b_addr, addr, to_b):
    """True when the word at addr differs only because it is part of a call or jump whose target moved"""
    for h in (addr, addr + 2):
        if halfword(da, h - a_addr) == halfword(db, h - b_addr):
            continue
        for start in (h - 2, h):                           # the halfword is the second or the first half of the instruction
            ta = branch_target(da, start - a_addr, start)
            tb = branch_target(db, start - b_addr, start)
            if ta is not None and tb is not None and to_b(ta) == tb:
                break
        else:
            return False
    return True


def main(argv):
    if len(argv) != 4:
        print(__doc__)
        return 2
    a, b = Build(argv[0], argv[1]), Build(argv[2], argv[3])
    to_b = AddressMap(a, b)
    pointers = same_text = branches = 0
    rest, first = collections.Counter(), {}

    print('loadable segments: A %d, B %d' % (len(a.segments), len(b.segments)))
    for (a_addr, a_load, da), (b_addr, b_load, db) in zip(a.segments, b.segments):
        print('  segment at A 0x%08x B 0x%08x: load address A 0x%08x B 0x%08x, size A 0x%x B 0x%x'
              % (a_addr, b_addr, a_load, b_load, len(da), len(db)))
        for offset in range(0, len(da) - 3, 4):
            addr = a_addr + offset
            there = to_b(addr) - b_addr
            if 0 <= there <= len(db) - 4:
                wa, = struct.unpack_from('<I', da, offset)
                wb, = struct.unpack_from('<I', db, there)
                if wa == wb:
                    continue
                if to_b(wa) == wb or (wa & 1 and to_b(wa & ~1) | 1 == wb):
                    pointers += 1
                    continue
                if a.owner(wa)[0].startswith('.rodata.str'):
                    text = a.text(wa)
                    if text is not None and text == b.text(wb):
                        same_text += 1
                        continue
                where = a.owner(addr)
                if where[0].startswith('.rodata.str'):
                    continue                               # inside merged strings: compared as sets of strings below
                if there == addr - b_addr and where[0].startswith('.text') and is_moved_branch(da, a_addr, db, b_addr, addr, to_b):
                    branches += 1
                    continue
            where = a.owner(addr)
            rest[where] += 1
            first.setdefault(where, addr)

    print('words that differ only because a pointer target moved: %d' % pointers)
    print('pointers into merged string sections that point to the same text: %d' % same_text)
    print('code words that differ only in a call or jump whose target moved: %d' % branches)
    for key in sorted(k for k in set(a.sections) | set(b.sections) if k[0].startswith('.rodata.str')):
        sa, sb = a.strings(key), b.strings(key)
        if sa != sb:
            show = lambda c: sorted(t.decode('latin-1')[:24] for t in c)[:8]
            print('  strings of %s %s: only in A %s; only in B %s'
                  % (key[0], key[1].split('(')[-1].rstrip(')'), show(sa - sb), show(sb - sa)))
    print('other differing words: %d, by input section of A:' % sum(rest.values()))
    for key, n in rest.most_common(60):
        print('  %5d  %-34s %s  (first at A 0x%08x)' % (n, key[0][:34], key[1][-75:], first[key]))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
