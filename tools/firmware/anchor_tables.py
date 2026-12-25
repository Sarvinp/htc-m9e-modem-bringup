"""Finds the maker's version of our tables inside a firmware image that has no symbols.

usage: python anchor_tables.py OUR.elf STOCK.img [--prefix LTE_MIPI --prefix ERF_ ...] [--found]

A byte search cannot find these tables: their content differs, and that is exactly why we need them. The code around them is
nearly the same in both images, so the code is the anchor:
  1. For every table of our ELF, find the functions whose literal pool holds the table's address.
  2. Turn such a function into a pattern in which branch targets and literal addresses are wildcards.
  3. Search this pattern in the stock image. Only a pattern with exactly one match counts.
  4. The literal at the same place of the stock copy is the address of the maker's table.

SAME = the stock table has the same bytes as ours, DIFF = other bytes, NOT ANCHORED = no usable function.
--found leaves out the tables that were not anchored.

The two offsets below turn an address into a position in HTC's image: code lies behind a 64-byte header, and the initialised
data of the external RAM is stored further back in the same file.
"""
import argparse
import re
import struct
import sys

from elf32 import Elf, EXEC, PROGBITS

HEADER = 0x40
DATA_DELTA = 0xf56e4dc8
DATA_SECTION = 'CACHED_EXTSRAM'
PREFIXES = ['LTE_MIPI', 'ERF_', 'LTE_SPLIT', 'lteBand']
MIN_FIXED = 24                   # fewer fixed bytes than this are too little to trust a match


class Anchors:
    def __init__(self, elf, stock):
        self.elf, self.stock = elf, stock
        self.known = {s.addr for s in elf.symbols} | {s.addr & ~1 for s in elf.symbols}
        self.code = [(s.addr, elf.data[s.offset:s.offset + s.size]) for s in elf.sections
                     if s.type == PROGBITS and s.flags & EXEC]
        self._cache = {}

    def stock_offset(self, addr):
        at = addr - DATA_DELTA if addr >= 0xf0000000 else addr + HEADER
        return at if 0 <= at < len(self.stock) else None

    def users(self, addr):
        """names of the functions whose code holds this address as an aligned word"""
        needle, names = struct.pack('<I', addr), set()
        for base, code in self.code:
            at = code.find(needle)
            while at >= 0:
                if (base + at) % 4 == 0:
                    hit = self.elf.symbol_at(base + at)
                    if hit:
                        names.add(hit[0].name)
                at = code.find(needle, at + 1)
        return names

    def locate(self, name):
        """(position in the stock image, {offset: literal}) when the function occurs exactly once there, else None"""
        if name not in self._cache:
            self._cache[name] = self._locate(self.elf.symbol(name))
        return self._cache[name]

    def _locate(self, fn):
        code = self.elf.read(fn.addr, fn.size)
        wild, literals = [False] * fn.size, {}
        for i in range(-fn.addr % 4, fn.size - 3, 4):
            word, = struct.unpack_from('<I', code, i)
            if word in self.known or word & ~1 in self.known:
                wild[i:i + 4] = [True] * 4
                literals[i] = word
        i = 0
        while i < fn.size - 3:
            h1, h2 = struct.unpack_from('<HH', code, i)
            if h1 & 0xf800 == 0xf000 and h2 & 0xd000 in (0xd000, 0xc000, 0x9000):      # BL, BLX, B.W
                wild[i:i + 4] = [True] * 4
                i += 2
            i += 2
        if wild.count(False) < MIN_FIXED:
            return None
        pattern = b''.join(b'.' if w else re.escape(bytes([c])) for c, w in zip(code, wild))
        hits = [m.start() for m in re.finditer(pattern, self.stock, re.DOTALL)]
        return (hits[0], literals) if len(hits) == 1 else None


def main(argv):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('elf')
    p.add_argument('stock')
    p.add_argument('--prefix', action='append', help='start of the table names (default: %s)' % ' '.join(PREFIXES))
    p.add_argument('--found', action='store_true')
    args = p.parse_args(argv)
    elf = Elf(args.elf)
    with open(args.stock, 'rb') as f:
        anchors = Anchors(elf, f.read())

    prefixes = tuple(args.prefix or PREFIXES)
    for name in sorted(n for n in elf.names() if n.startswith(prefixes)):
        table = elf.symbol(name)
        section = elf.section_at(table.addr)
        if not table.size or not section or section.type != PROGBITS or section.name != DATA_SECTION:
            continue
        users = anchors.users(table.addr)
        places = {}                                        # stock address -> functions that say so
        for fn in sorted(users, key=lambda n: (elf.symbol(n).size, n))[:6]:
            found = anchors.locate(fn)
            for at, literal in (found[1].items() if found else ()):
                if literal == table.addr:
                    addr, = struct.unpack_from('<I', anchors.stock, found[0] + at)
                    places.setdefault(addr, []).append(fn)
        if not places and not args.found:
            print('%-40s size %5d  used by %2d functions  NOT ANCHORED' % (name, table.size, len(users)))
        for addr, functions in places.items():
            at = anchors.stock_offset(addr)
            same = at is not None and anchors.stock[at:at + table.size] == elf.read(table.addr, table.size)
            print('%-40s size %5d  stock address 0x%x  file 0x%x  %s  through %s%s'
                  % (name, table.size, addr, at or 0, 'SAME' if same else 'DIFF', functions[0],
                     ' and %d more' % (len(functions) - 1) if len(functions) > 1 else ''))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
