"""Read-only helper for 32-bit little-endian ELF files: sections, symbols, and the bytes behind an address.

Standard library only. Used by the other tools in this folder.

    from elf32 import Elf
    elf = Elf('modem.elf')
    table = elf.symbol('FREQ_RANGE')
    data = elf.read(table.addr, table.size)
"""
import bisect
import collections
import struct

PROGBITS, SYMTAB = 1, 2          # section types
ALLOC, EXEC = 2, 4               # section flags
OBJECT, FUNC = 1, 2              # symbol kinds

Section = collections.namedtuple('Section', 'name type flags addr offset size link')
Symbol = collections.namedtuple('Symbol', 'addr size kind name')


class Elf:
    def __init__(self, path):
        with open(path, 'rb') as f:
            self.data = data = f.read()
        if data[:6] != b'\x7fELF\x01\x01':
            raise ValueError('not a 32-bit little-endian ELF file: %s' % path)
        table, = struct.unpack_from('<I', data, 0x20)
        entry_size, count, name_section = struct.unpack_from('<HHH', data, 0x2e)
        raw = [struct.unpack_from('<10I', data, table + i * entry_size) for i in range(count)]
        names = raw[name_section][4]
        self.sections = [Section(self._text(names + r[0]), *r[1:7]) for r in raw]
        self.symbols = sorted(self._read_symbols())
        self._starts = [s.addr for s in self.symbols]
        self._by_name = {}
        for s in self.symbols:
            self._by_name.setdefault(s.name, s)

    def _text(self, offset):
        return self.data[offset:self.data.index(b'\0', offset)].decode('ascii', 'replace')

    def _read_symbols(self):
        for sec in self.sections:
            if sec.type != SYMTAB:
                continue
            strings = self.sections[sec.link].offset
            for i in range(sec.size // 16):
                name, addr, size, info = struct.unpack_from('<IIIB', self.data, sec.offset + i * 16)
                kind = info & 0xf
                if addr and kind in (OBJECT, FUNC):
                    if kind == FUNC:
                        addr &= ~1                      # bit 0 only says "Thumb code"
                    yield Symbol(addr, size, kind, self._text(strings + name))

    def symbol(self, name):
        """the symbol with this name, or None"""
        return self._by_name.get(name)

    def names(self):
        return self._by_name.keys()

    def symbol_at(self, addr):
        """(symbol, distance from its start) for the symbol that covers addr, or None"""
        i = bisect.bisect_right(self._starts, addr) - 1
        while i >= 0 and addr - self.symbols[i].addr <= 0x100000:
            s = self.symbols[i]
            if s.addr <= addr < s.addr + max(s.size, 1):
                return s, addr - s.addr
            i -= 1
        return None

    def section_at(self, addr):
        for s in self.sections:
            if s.flags & ALLOC and s.addr <= addr < s.addr + s.size:
                return s
        return None

    def read(self, addr, size):
        """size bytes at addr, or None when the file holds no data for that address (for example .bss)"""
        for s in self.sections:
            if s.type == PROGBITS and s.flags & ALLOC and s.addr <= addr < s.addr + s.size:
                start = s.offset + addr - s.addr
                return self.data[start:start + size]
        return None
