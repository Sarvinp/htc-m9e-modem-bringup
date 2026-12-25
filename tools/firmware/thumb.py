"""The few facts about 32-bit Thumb code that the other tools need: where a branch goes, and which words are literals.

A literal pool is data in the middle of code. A tool that reads it as instructions reports differences that do not exist,
so sweep() first finds every PC-relative load and marks the words that those loads read.
"""
import struct


def branch_target(code, offset, addr):
    """Target of the BL, BLX or B.W whose first halfword is at code[offset] (address addr), or None."""
    if not 0 <= offset <= len(code) - 4:
        return None
    h1, h2 = struct.unpack_from('<HH', code, offset)
    if (h1 & 0xf800) != 0xf000 or not h2 & 0x8000:
        return None
    link, thumb = h2 >> 14 & 1, h2 >> 12 & 1
    if not thumb and not (link and not h2 & 1):            # conditional branches and other instructions
        return None
    s = h1 >> 10 & 1
    i1, i2 = 1 - (h2 >> 13 & 1 ^ s), 1 - (h2 >> 11 & 1 ^ s)
    distance = (s << 24) | (i1 << 23) | (i2 << 22) | ((h1 & 0x3ff) << 12) | ((h2 & 0x7ff) << 1)
    if s:
        distance -= 1 << 25
    if thumb:                                              # BL, B.W: stays in Thumb state
        return addr + 4 + distance
    return ((addr + 4) & ~3) + (distance & ~3)             # BLX: goes to ARM code, word aligned


def sweep(elf, addr, size):
    """Splits a function into items (offset, kind, bytes): 'ins' instruction, 'call' BL/BLX, 'jump' B.W that leaves the
    function, 'lit' literal word. Literals behind the end of the function belong to it. Returns (code bytes, items)."""
    code = elf.read(addr, size + 0x200)
    literals, items = set(), []
    i, end = 0, size
    while i < end:
        if i in literals:
            items.append((i, 'lit', 4))
            i += 4
            continue
        h1, = struct.unpack_from('<H', code, i)
        if h1 >> 11 in (0x1d, 0x1e, 0x1f):                 # 32-bit instruction
            h2, = struct.unpack_from('<H', code, i + 2)
            base = (addr + i + 4) & ~3
            up = h1 >> 7 & 1
            if h1 & 0xff7f in (0xf85f, 0xf81f, 0xf83f, 0xf91f, 0xf93f):                 # LDR.W, LDRB, LDRH, LDRSB, LDRSH
                at = base + (h2 & 0xfff) if up else base - (h2 & 0xfff)
                literals.add((at - addr) & ~3)
            elif h1 & 0xff7f == 0xe95f or (h1 & 0xff3f == 0xed1f and h2 >> 9 & 7 == 5):  # LDRD, VLDR
                at = base + ((h2 & 0xff) << 2) if up else base - ((h2 & 0xff) << 2)
                literals.add(at - addr)
                if h1 & 0xff7f == 0xe95f or h2 >> 8 & 1:   # two words
                    literals.add(at - addr + 4)
            kind = 'ins'
            if h1 & 0xf800 == 0xf000 and h2 & 0xd000 in (0xd000, 0xc000):
                kind = 'call'
            elif h1 & 0xf800 == 0xf000 and h2 & 0xd000 == 0x9000:
                target = branch_target(code, i, addr + i)
                if not addr <= target < addr + size:
                    kind = 'jump'
            items.append((i, kind, 4))
            i += 4
        else:
            if h1 & 0xf800 == 0x4800:                      # LDR Rt, [PC, #imm]
                literals.add(((addr + i + 4) & ~3) + (h1 & 0xff) * 4 - addr)
            items.append((i, 'ins', 2))
            i += 2
        if literals:
            end = max(end, max(literals) + 4)
    return code, items
