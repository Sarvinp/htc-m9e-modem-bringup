"""Replays on the PC what the modem does with its LTE radio data while it boots, with the settings files of the real phone.

usage: python replay_lte_boot.py OUR.elf STOCK.img DUMP.hd [DUMP.hd ...]

  OUR.elf     our build, with symbols
  STOCK.img   HTC's own modem image
  DUMP.hd     NVRAM files of the phone as text: a line "== NAME_VERSION", then the output of `hd` for that file

The steps are taken from the decompiled firmware:
  1. EPHY_RF_READ_NVRAM_DATA_ALL copies the radio records from NVRAM into RAM: the band list, then for each of 14 band
     slots the MIPI events and data. A size table says how many bytes of each record are copied.
  2. EPHY_RF_CheckRFMipiDataTable compares the frequencies of every row with the band of its slot. The first wrong row stops
     the modem: ephy_rf_error_check.c, line 171, with (mode, band, row).
  3. ephy_rf_setRFMipiDataTable builds the tables for the radio. A row without a valid type stops the modem in line 85.

Three questions are answered in one run:
  A  our build as it is             -> must stop where the real phone stopped, or this model is wrong
  B  only the record versions of HTC's modem   -> is the small fix enough?
  C  versions, size tables and buffers of HTC  -> is the complete port enough?

Result in this project: A stopped with (1,5,0), exactly as the phone did. B, which had been proposed as the fix, stopped two
steps later in line 85. C passed. C was built, and the phone passed this check.
"""
import re
import struct
import sys

from anchor_tables import DATA_DELTA, HEADER
from elf32 import Elf
from thumb import sweep

ROW, EVENT = 48, 12              # bytes of one data row and of one event
SLOTS, BYPASS_SLOTS = 14, 5
NOT_IN_DUMP = range(0x115, 0x119)  # antenna-switch offsets: no check reads them
RX_EVENT, TX_EVENT, TPC_EVENT, PA_TPC, RX_DATA, TX_DATA = 0x119, 0x127, 0x135, 0x143, 0x151, 0x15f
BYPASS_DATA, BYPASS_TX_EVENT, BYPASS_TPC_EVENT, BYPASS_PA_TPC = 0x16d, 0x173, 0x178, 0x17d
NAMES = {RX_EVENT: 'RX event', TX_EVENT: 'TX event', TPC_EVENT: 'TPC event', PA_TPC: 'PA TPC', RX_DATA: 'RX data',
         TX_DATA: 'TX data', BYPASS_TX_EVENT: 'bypass TX event', BYPASS_TPC_EVENT: 'bypass TPC event',
         BYPASS_PA_TPC: 'bypass PA TPC', BYPASS_DATA: 'bypass TX data'}

# places in HTC's image (found with anchor_tables.py and by reading the code that uses them)
STOCK_MAIN_GROUPS, STOCK_BYPASS_GROUPS = 0x899378, 0x89945c
STOCK_CHECK_BYPASS, STOCK_FREQ_RANGE = 0x1f871c, 0x747d2e

u16 = lambda b, at=0: struct.unpack_from('<H', b, at)[0]
u32 = lambda b, at=0: struct.unpack_from('<I', b, at)[0]


def stock_offset(addr):
    return addr - DATA_DELTA if addr >= 0xf0000000 else addr + HEADER


def read_dumps(paths):
    """{'EL2T_001': bytes} from the text dumps"""
    files, current = {}, None
    for path in paths:
        with open(path, encoding='utf-8-sig', errors='replace') as f:
            for line in f:
                line = line.strip().lstrip('\ufeff')
                m = re.match(r'== (EL[0-9A-Z]{2}_\d{3})$', line)
                if m:
                    current = files.setdefault(m.group(1), bytearray())
                    del current[:]
                    continue
                if line == '*':
                    print('WARNING: hd left out repeated lines; use hd -v')
                m = re.search(r'([0-9a-f]{8}):\s+((?:[0-9a-f]{2} )+)', line)
                if m and current is not None:
                    at, part = int(m.group(1), 16), bytes.fromhex(m.group(2).replace(' ', ''))
                    current.extend(bytes(max(0, at - len(current))))
                    current[at:at + len(part)] = part
    return files


class Memory:
    """RAM of the modem: starts with the values of the ELF, .bss is zero. A write may run past the end of its table."""

    def __init__(self, elf):
        self.elf, self.changed = elf, {}

    def _table(self, addr):
        hit = self.elf.symbol_at(addr)
        if not hit or not hit[0].size:
            return None
        symbol, offset = hit
        if symbol.addr not in self.changed:
            data = self.elf.read(symbol.addr, symbol.size)
            self.changed[symbol.addr] = bytearray(data if data and len(data) == symbol.size else bytes(symbol.size))
        return self.changed[symbol.addr], offset, symbol.name

    def read(self, addr, size):
        out = bytearray()
        while size > 0:
            hit = self._table(addr)
            if hit:
                part = hit[0][hit[1]:hit[1] + size]
            else:
                part = self.elf.read(addr, 1) or b'\0'
            out += part
            addr, size = addr + len(part), size - len(part)
        return bytes(out)

    def write(self, addr, data):
        """returns the names of all tables that were touched"""
        touched = set()
        while data:
            hit = self._table(addr)
            n = 1
            if hit:
                table, offset, name = hit
                n = min(len(data), len(table) - offset)
                table[offset:offset + n] = data[:n]
                touched.add(name)
            addr, data = addr + n, data[n:]
        return touched


class Firmware:
    """what both images say about the records: names, versions, sizes, addresses"""

    def __init__(self, elf, stock, files):
        self.elf, self.stock, self.files = elf, stock, files
        table = next(s for s in elf.sections if s.name == 'CACHED_EXTSRAM_NVRAM_LTABLE')
        ours = elf.data[table.offset:table.offset + table.size]
        entry = rb'(EL[0-9A-Z]{2})\x00([0-9]{3})\x00'
        self.file_name, self.version, self.stock_version = {}, {}, {}
        for m in re.finditer(entry, ours):
            record = u16(ours, m.start() - 18)
            self.file_name[record], self.version[record] = m.group(1).decode(), m.group(2).decode()
        for m in re.finditer(entry, stock):
            record = u16(stock, m.start() - 18)
            if self.file_name.get(record) == m.group(1).decode():
                self.stock_version[record] = m.group(2).decode()
        self.frequencies = struct.unpack('<180H', self.symbol_bytes('FREQ_RANGE', 360))
        self.main = self._groups('NvramRFCustomSetting_MipiByBand', 6)
        self.bypass = self._groups('NvramRFCustomSetting_MipiBypassByBand', 4)
        self.stock_sizes = {}
        for at, count in ((STOCK_MAIN_GROUPS, 6), (STOCK_BYPASS_GROUPS, 4)):
            for i in range(count):
                record, _, _, sizes = struct.unpack_from('<4I', stock, at + 16 * i)
                self.stock_sizes[record] = struct.unpack_from('<15I', stock, stock_offset(sizes))
        self.bypass_bands = elf.symbol('LTE_MIPI_BYPASS_BandIndArray').addr - 2    # the check starts one entry earlier

    def symbol_bytes(self, name, size):
        return self.elf.read(self.elf.symbol(name).addr, size)

    def _groups(self, name, count):
        """(first record, pointer array, record size, size table) for every group of records"""
        data = self.symbol_bytes(name, 16 * count)
        return [struct.unpack_from('<4I', data, 16 * i) for i in range(count)]

    def record(self, number, versions, size):
        """(file name, content or None) of a record in the version that this build, or HTC's, asks for"""
        version = self.version[number]
        if versions == 'stock':
            version = self.stock_version.get(number, version)
        key = '%s_%s' % (self.file_name[number], version)
        data = self.files.get(key)
        if data is None:
            return key, None
        return key, bytes(data[:size]) if len(data) >= size + 2 else bytes(data) + bytes(size - len(data))

    def range_of(self, band, mode):
        """lowest and highest channel of a band; mode 0 = receive, 1 and 2 = transmit"""
        f = self.frequencies
        return (f[band], f[band + 45]) if mode == 0 else (f[band + 90], f[band + 135])


# ---- the checks of the firmware ------------------------------------------------------------------------------------
def count_rows(read):
    n = 0
    while n < 256 and u16(read(ROW * n, 2)):
        n += 1
    return n


def check_rows(fw, read, band, mode):
    """line 171: number of the first row that does not fit the band, or None"""
    low, high = fw.range_of(band, mode)
    for i in range(256):
        row = read(ROW * i, ROW)
        if u16(row) == 0:
            return None
        channels = [u16(row, at) for at in (8, 16, 24, 32, 40)]
        if channels[0] != low or channels[4] != high or channels != sorted(channels):
            return i
    return 256


def check_power_sections(fw, read, band):
    w = [u16(read(364 * k, 2)) for k in range(5)]
    low, high = fw.range_of(band, 1)
    return w[0] == low and w[4] == high and w == sorted(w)


def channel_list(read):
    """all channels of the rows; the firmware has room for ten. Returns (channels, error or None)"""
    found = []
    for i in range(256):
        row = read(ROW * i, ROW)
        if u16(row) == 0:
            break
        for k in range(5):
            channel = u16(row, 8 + 8 * k)
            if channel == 0:
                return sorted(found), 'SubFreq_Zero (row %d)' % i
            if channel not in found:
                found.append(channel)
                if len(found) > 10:
                    return sorted(found), 'SubFreq_Max'
    return sorted(found), None


def build_table(events, rows, channels, event_type):
    """line 85 and its neighbours: first error while the events are turned into radio commands, or None"""
    for channel in channels or [0]:                        # without channels only the event types are checked
        for e in range(25):
            event = events(EVENT * e, EVENT)
            start, stop, kind = u16(event, 2), u16(event, 4), u16(event, 6)
            if kind == 0:
                break
            if kind not in (1, 2):
                return 'TRx_Event_Type (event %d, type %d)' % (e, kind)
            if kind != event_type:
                continue
            for i in range(start, stop + 1) if channel else ():
                row = rows(ROW * i, ROW)
                steps = [u16(row, 8 + 8 * k) for k in range(5)]
                if steps[0] > channel:
                    return 'SubFreq_Lower_Bound (event %d, row %d)' % (e, i)
                if not any(channel < s or s == 0 for s in steps[1:]) and steps[4] != channel:
                    return 'SubFreq_Upper_Bound (event %d, row %d)' % (e, i)
                if u16(row, 4) not in (1, 2, 3, 4, 5):
                    return 'Data_Seq_Type, line 85 (event %d, row %d, type %d)' % (e, i, u16(row, 4))
    return None


# ---- one boot ------------------------------------------------------------------------------------------------------
def boot(fw, scenario):
    versions = 'ours' if scenario == 'A' else 'stock'
    memory, loaded = Memory(fw.elf), {}
    for i in range(10):                                    # band list, band data, feature switches
        number, target, size = struct.unpack_from('<3I', fw.symbol_bytes('NvramRFCustomSetting', 120), 12 * i)
        key, data = fw.record(number, versions, size)
        if data is not None:
            memory.write(target, data)
        elif number not in NOT_IN_DUMP:
            print('  MISSING %s' % key)
    word = lambda name: u16(memory.read(fw.elf.symbol(name).addr, 2))
    bands = struct.unpack('<15H', memory.read(fw.elf.symbol('lteBandIndArray').addr, 30))
    bypass_on = word('LTE_MIPI_BYPASS_FEATURE_ENABLE') == 1
    print('\n=== %s: bands %s, MIPI %d, bypass %d' % (scenario, [b for b in bands if b], word('LTE_MIPI_ENABLE'), bypass_on))

    for groups, slots in ((fw.main, SLOTS), (fw.bypass if bypass_on else [], BYPASS_SLOTS)):
        for first, pointers, size, size_table in groups:
            sizes = struct.unpack('<15I', fw.elf.read(size_table, 60) or bytes(60))
            for slot in range(1, slots + 1):
                key, data = fw.record(first - 1 + slot, versions, size)
                if data is None:
                    print('  MISSING %s' % key)
                    continue
                n = size
                if sizes[0]:
                    n = fw.stock_sizes[first][slot] if scenario == 'C' else sizes[slot]
                if scenario == 'C':                        # buffers of HTC's size: nothing can run over
                    loaded[first, slot] = (key, data, n, bytes(data[:n]) + bytes(4096))
                    continue
                target = u32(fw.elf.read(pointers, 64), 4 * slot)
                hit = fw.elf.symbol_at(target)
                room = hit[0].size - hit[1] if hit else 0
                touched = memory.write(target, data[:n])
                if n > room:
                    print('  OVERFLOW %s slot %d: %d bytes into a table of %d, also writes %s'
                          % (NAMES[first], slot, n, room, sorted(touched - {hit[0].name if hit else ''})))
                loaded[first, slot] = (key, data, n, target)

    def table(first, slot):
        place = loaded[first, slot][3]
        if scenario == 'C':
            return lambda at, size: place[at:at + size]
        return lambda at, size: memory.read(place + at, size)

    def compiled(name, slot):
        place = u32(fw.symbol_bytes(name, 64), 4 * slot)
        return lambda at, size: memory.read(place + at, size)

    stops = []
    print('   slot band  table           file      rows in file  bytes copied  rows in RAM  check 171     loaded')

    def check(slot, band, first, mode):
        key, data, n, _ = loaded[first, slot]
        read = table(first, slot)
        bad = check_rows(fw, read, band, mode)
        if bad is not None:
            stops.append('line 171 (%d,%d,%d), slot %d %s' % (mode, band, bad, slot, NAMES[first]))
        in_file = count_rows(lambda at, size: data[at:at + size] if at + ROW <= len(data) else bytes(size))
        state = 'all rows'
        if in_file == 0:
            state = 'file has no rows'
        elif n == 0:
            state = 'NOTHING (size 0)'
        elif n < ROW * in_file:
            state = 'CUT: %d of %d rows' % (n // ROW, in_file)
        print('   %4d %4d  %-15s %-9s %12d %13d %12d  %-13s %s'
              % (slot, band, NAMES[first], key, in_file, n, count_rows(read), 'pass' if bad is None else 'STOP, row %d' % bad, state))

    def check_power(slot, band, event, sections, data_table):
        if u16(table(event, slot)(0, 2)) and u16(compiled(data_table, slot)(0, 2)) == 4:
            if not check_power_sections(fw, table(sections, slot), band):
                stops.append('power sections of band %d, slot %d' % (band, slot))

    for slot in range(1, SLOTS + 1):
        if bands[slot]:
            check(slot, bands[slot], RX_DATA, 0)
            check(slot, bands[slot], TX_DATA, 1)
            check_power(slot, bands[slot], TPC_EVENT, PA_TPC, 'LTE_MIPI_TPC_DATA_TABLE')
    bypass_bands = struct.unpack('<6H', memory.read(fw.bypass_bands, 12))
    for slot in range(1, BYPASS_SLOTS + 1) if bypass_on else ():
        if bypass_bands[slot]:
            check(slot, bypass_bands[slot], BYPASS_DATA, 2)
            check_power(slot, bypass_bands[slot], BYPASS_TPC_EVENT, BYPASS_PA_TPC, 'LTE_MIPI_BYPASS_TPC_DATA_TABLE')
    print('   line 171 and power sections: %s' % ('; '.join(stops[:4]) + (' ... %d in all' % len(stops)) if stops else 'pass'))
    if stops:
        return

    # the next step looks at every slot, also at those without a band
    order = [('RX', RX_EVENT, RX_DATA, slot) for slot in range(1, SLOTS + 1)] + \
            [('TX', TX_EVENT, TX_DATA, slot) for slot in range(1, SLOTS + 1)] + \
            [('bypass TX', BYPASS_TX_EVENT, BYPASS_DATA, slot) for slot in range(1, BYPASS_SLOTS + 1) if bypass_on]
    channels, stop = {}, None
    for kind, _, data, slot in order:
        channels[data, slot], error = channel_list(table(data, slot))
        stop = stop or (error and '%s in %s slot %d' % (error, kind, slot))
    for kind, event, data, slot in order:
        for event_type in (1, 2):
            if not stop:
                error = build_table(table(event, slot), table(data, slot), channels[data, slot], event_type)
                stop = error and '%s in %s slot %d' % (error, kind, slot)
    print('   building the radio tables: %s' % ('STOP: ' + stop if stop else 'pass'))


def stock_literals(fw, name, stock_addr):
    """address in our build -> address in HTC's image, for the literals of a function that is identical in both"""
    fn = fw.elf.symbol(name)
    code, items = sweep(fw.elf, fn.addr, fn.size)
    return {u32(code, at): u32(fw.stock, stock_offset(stock_addr) + at) for at, kind, _ in items if kind == 'lit'}


def main(argv):
    if len(argv) < 3:
        print(__doc__)
        return 2
    with open(argv[1], 'rb') as f:
        stock = f.read()
    fw = Firmware(Elf(argv[0]), stock, read_dumps(argv[2:]))
    print('NVRAM files of the phone: %d' % len(fw.files))
    for scenario in 'ABC':
        boot(fw, scenario)
    print('\ntables that both images hold only in the code:')
    print('   frequency ranges equal: %s' % (fw.frequencies == struct.unpack_from('<180H', stock, STOCK_FREQ_RANGE)))
    there = stock_literals(fw, 'EPHY_RF_CheckRFMipiBypassDataTable', STOCK_CHECK_BYPASS).get(fw.bypass_bands)
    if there:
        at = stock_offset(there)
        print('   bypass bands equal: %s' % (fw.elf.read(fw.bypass_bands + 2, 10) == stock[at + 2:at + 12]))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
