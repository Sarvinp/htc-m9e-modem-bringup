"""Runs one function of the modem firmware on the PC, instruction by instruction: the lookup of customer AT commands.

usage: python run_at_lookup.py MODEM.img [MODEM2.img ...]            (needs the Python package capstone)

Question: which AT commands does this image answer from its customer table, and which ones reach the real handlers?
The answer comes from the firmware itself. Its function custom_command_hdlr is executed from the image file; only the C
library calls (strlen, strcmp, ...) and the output of the AT port are replaced by Python. An instruction that this small
machine does not know stops the run, so a wrong result cannot pass unnoticed. At the end it checks the stack and the saved
registers.

In this project it showed the fault and the fix side by side before the flash:

    command          image with the fault                 image with the fix
    AT+CGREG?        answered by a stub: b'OK'            goes to the real handler
    AT+CREG?         goes to the real handler             goes to the real handler

The addresses below belong to the builds rfport3e and rfport3g of this project. The image has a header of 64 bytes.
"""
import sys

from capstone import CS_ARCH_ARM, CS_MODE_THUMB, Cs
from capstone.arm import (ARM_CC_AL, ARM_CC_EQ, ARM_CC_GE, ARM_CC_GT, ARM_CC_HI, ARM_CC_HS, ARM_CC_LE, ARM_CC_LO, ARM_CC_LS,
                          ARM_CC_LT, ARM_CC_NE, ARM_INS_B, ARM_OP_IMM, ARM_OP_REG, ARM_SFT_LSL)

HEADER = 64
LOOKUP = 0x6a6e84                                          # custom_command_hdlr
LIBRARY = {0xe1b2c: 'strlen', 0x7506c8: 'strcmp', 0xe1b98: 'strncpy', 0xe1a68: 'strcpy', 0x3a4e68: 'at_port_write',
           0x119760: 'trace', 0x37e0ac: 'monitor'}
COMMANDS = ['AT%CUSTOM', 'AT+CGREG?', 'AT+CGREG=1', 'AT+CGREG=2', 'AT+CGREG=?', 'AT+CAPL', 'AT+EIMS=1', 'AT+ERLM=1', 'AT+HTCSBP?',
            'AT+HTCTEST', 'AT+CREG?', 'AT+CEREG=1', 'AT+EAIC=0,1,1', 'AT+CLCC', 'ATE0Q0V1', 'AT', 'AT+EXAMPLE']
REGISTERS = dict({'r%d' % i: i for i in range(13)}, sb=9, sl=10, fp=11, ip=12, sp=13, lr=14, pc=15)
RAM, RETURN = 0x0F000000, 0xFFFFFFFE
OPPOSITE = {ARM_CC_EQ: ARM_CC_NE, ARM_CC_HS: ARM_CC_LO, ARM_CC_HI: ARM_CC_LS, ARM_CC_GE: ARM_CC_LT, ARM_CC_GT: ARM_CC_LE}
OPPOSITE.update({v: k for k, v in OPPOSITE.items()})
MASK = 0xffffffff


class Machine:
    """a Thumb processor that is just large enough for this function"""

    def __init__(self, image):
        self.rom = image[HEADER:]
        self.ram = bytearray(0x4000)
        self.decoder = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
        self.decoder.detail = True
        self.r = [0] * 16
        self.n = self.z = self.c = self.v = False
        self.output = []

    # memory
    def load(self, addr, size):
        data = (self.ram, addr - RAM) if addr >= RAM else (self.rom, addr)
        return int.from_bytes(data[0][data[1]:data[1] + size], 'little')

    def store(self, addr, value, size):
        self.ram[addr - RAM:addr - RAM + size] = (value & (1 << 8 * size) - 1).to_bytes(size, 'little')

    def text(self, addr):
        out = bytearray()
        while self.load(addr, 1):
            out.append(self.load(addr, 1))
            addr += 1
        return bytes(out)

    # processor
    def compare(self, a, b):
        d = a - b & MASK
        self.n, self.z, self.c = bool(d >> 31), d == 0, a >= b
        self.v = bool((a ^ b) & (a ^ d) & 0x80000000)

    def holds(self, condition):
        return {ARM_CC_AL: True, ARM_CC_EQ: self.z, ARM_CC_NE: not self.z, ARM_CC_HS: self.c, ARM_CC_LO: not self.c,
                ARM_CC_HI: self.c and not self.z, ARM_CC_LS: not self.c or self.z, ARM_CC_GE: self.n == self.v,
                ARM_CC_LT: self.n != self.v, ARM_CC_GT: not self.z and self.n == self.v,
                ARM_CC_LE: self.z or self.n != self.v}[condition]

    def library(self, name):
        r = self.r
        if name == 'strlen':
            r[0] = len(self.text(r[0]))
        elif name == 'strcmp':
            r[0] = int(self.text(r[0]) != self.text(r[1]))
        elif name in ('strcpy', 'strncpy'):
            data = self.text(r[1]) + b'\0'
            if name == 'strncpy':
                data = data[:r[2]].ljust(r[2], b'\0')
            for i, c in enumerate(data):
                self.store(r[0] + i, c, 1)
        elif name == 'at_port_write':
            self.output.append(bytes(self.load(r[0] + i, 1) for i in range(r[1])))
        r[1] = r[2] = r[3] = r[12] = 0xDEADBEEF            # a call may destroy these; code that relies on them would fail here

    def call(self, function, command):
        """runs function(command) and returns r0"""
        r = self.r
        self.output = []
        for i, c in enumerate(command + b'\0'):
            self.store(RAM + 0x100 + i, c, 1)
        saved = list(range(0x1004, 0x100c))
        r[0], r[4:12], r[13], r[14] = RAM + 0x100, saved, RAM + 0x3000, RETURN | 1
        pc, block, steps = function, [], 0
        while pc != RETURN:
            steps += 1
            if steps > 20000:
                raise RuntimeError('the function does not end')
            i = next(self.decoder.disasm(bytes(self.rom[pc:pc + 4]), pc))
            run = self.holds(block.pop(0)) if block else i.id != ARM_INS_B or self.holds(i.cc)
            pc = self.step(i, pc, block) if run else pc + i.size
        if r[13] != RAM + 0x3000 or r[4:12] != saved:
            raise RuntimeError('stack or saved registers damaged')
        return r[0]

    def step(self, i, pc, block):
        """executes one instruction and returns the next address"""
        r, ops, after = self.r, i.operands, pc + i.size
        reg = lambda number: REGISTERS[i.reg_name(number)]

        def value(op):
            if op.type == ARM_OP_IMM:
                return op.imm & MASK
            v = r[reg(op.reg)]
            return v << op.shift.value & MASK if op.shift.type == ARM_SFT_LSL else v

        def address(op):
            base = reg(op.mem.base)
            a = ((pc + 4 & ~3) if base == 15 else r[base]) + op.mem.disp
            if op.mem.index:
                a += r[reg(op.mem.index)] << (op.shift.value if op.shift.type == ARM_SFT_LSL else op.mem.lshift)
            return a & MASK

        def result(v, carry=None):
            r[reg(ops[0].reg)] = v
            if i.update_flags:
                self.n, self.z = bool(v >> 31), v == 0
                if carry is not None:
                    self.c = carry

        name = i.insn_name()                               # without the condition and without .w
        if name == 'it':
            block[:] = [i.cc] + [i.cc if c == 't' else OPPOSITE[i.cc] for c in i.mnemonic[2:]]
        elif name == 'push':
            names = sorted(reg(o.reg) for o in ops)
            r[13] -= 4 * len(names)
            for k, x in enumerate(names):
                self.store(r[13] + 4 * k, r[x], 4)
        elif name == 'pop':
            names = sorted(reg(o.reg) for o in ops)
            for k, x in enumerate(names):
                v = self.load(r[13] + 4 * k, 4)
                if x == 15:
                    after = v & ~1
                else:
                    r[x] = v
            r[13] += 4 * len(names)
        elif name in ('bl', 'blx'):
            target = (r[reg(ops[0].reg)] if ops[0].type == ARM_OP_REG else ops[0].imm) & ~1
            if target in LIBRARY:
                self.library(LIBRARY[target])
            else:
                r[14], after = after | 1, target
        elif name == 'bx':
            after = r[reg(ops[0].reg)] & ~1
        elif name in ('cbz', 'cbnz'):
            after = ops[1].imm if (value(ops[0]) == 0) == (name == 'cbz') else after
        elif name == 'b':
            after = ops[0].imm
        elif name == 'cmp':
            self.compare(value(ops[0]), value(ops[1]))
        elif name in ('ldr', 'ldrb', 'ldrh'):
            r[reg(ops[0].reg)] = self.load(address(ops[1]), {'ldr': 4, 'ldrb': 1, 'ldrh': 2}[name])
        elif name in ('str', 'strb', 'strh'):
            self.store(address(ops[1]), value(ops[0]), {'str': 4, 'strb': 1, 'strh': 2}[name])
        elif name in ('ldrsh', 'sxth'):
            v = self.load(address(ops[1]), 2) if name == 'ldrsh' else value(ops[1]) & 0xffff
            r[reg(ops[0].reg)] = (v ^ 0x8000) - 0x8000 & MASK
        elif name in ('uxtb', 'uxth'):
            r[reg(ops[0].reg)] = value(ops[1]) & (0xff if name == 'uxtb' else 0xffff)
        elif name in ('mov', 'movw', 'mvn'):
            result(value(ops[1]) ^ (MASK if name == 'mvn' else 0))
        elif name in ('add', 'addw', 'sub', 'subw', 'adr'):
            a, b = (value(ops[0]), value(ops[1])) if len(ops) == 2 else (value(ops[1]), value(ops[2]))
            result(*((a - b & MASK, a >= b) if name[:3] == 'sub' else (a + b & MASK, a + b > MASK)))
        else:
            raise RuntimeError('unknown instruction %s %s at 0x%x' % (i.mnemonic, i.op_str, pc))
        return after


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    machines = []
    for path in argv:
        with open(path, 'rb') as f:
            machines.append(Machine(f.read()))
    print('%-16s %s' % ('command', '  '.join('%-38s' % ('image %d' % (k + 1)) for k in range(len(machines)))))
    for command in COMMANDS:
        cells = []
        for m in machines:
            taken = m.call(LOOKUP, command.encode('ascii') + b'\r')
            cells.append('answered by a stub: %r' % m.output[0] if taken else 'goes to the real handler')
        print('%-16s %s' % (command, '  '.join('%-38s' % c for c in cells)))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
