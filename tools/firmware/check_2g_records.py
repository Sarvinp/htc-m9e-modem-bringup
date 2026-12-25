"""Checks the 2G records of the phone after the first boot of a new build: did the modem really store the right values?

usage: python check_2g_records.py AFTER_DIR STOCK.img OLD.elf m12193.i [BEFORE_DIR]

  AFTER_DIR    read-only copies of MT9W_001, MT3K_002, MT3M_002, MT3O_002, MT3Q_002 and MT3S_002 from the phone
  STOCK.img    HTC's own modem image: it holds the values that are right for this phone
  OLD.elf      the build before, with the values of MediaTek's reference board
  m12193.i     the preprocessed source file m12193.c; the field names and offsets come from it
  BEFORE_DIR   the same records from before the flash (optional)

A build that works is not enough here. The modem writes a part of its 2G data into the phone once and reads the stored copy
from then on, so the stored copy has to be checked too. Prints field names and radio settings only. Exit code 0 = all right.
"""
import os
import struct
import sys

from cstruct import Layout
from elf32 import Elf

# places in HTC's image
HTC_RF_RECORD = 0x89b730
HTC_MIPI = [('MT3K_002', 'GSM850', 0x8a007c), ('MT3M_002', 'GSM900', 0x89d8cc),
            ('MT3O_002', 'DCS1800', 0x89f35c), ('MT3Q_002', 'PCS1900', 0x89e614)]
MIPI_SIZE = 3360
WRITTEN = ['l1d_custom_%s_lid_wr_status' % n for n in (
    '2grfparameters', 'gsm850_mipitable', 'gsm900_mipitable', 'dcs1800_mipitable', 'pcs1900_mipitable')]


def load(folder, name):
    path = os.path.join(folder, name)
    if not os.path.exists(path):
        return None
    with open(path, 'rb') as f:
        return f.read()


def field(data, offset, size, signed):
    code = {1: 'b', 2: 'h', 4: 'i'}[size]
    return struct.unpack_from('<' + (code if signed else code.upper()), data, offset)[0]


class Report:
    def __init__(self):
        self.failed = 0

    def line(self, ok, text):
        self.failed += not ok
        print(('OK    ' if ok else 'FAIL  ') + text)


def main(argv):
    if len(argv) < 4:
        print(__doc__)
        return 2
    after, before = argv[0], argv[4] if len(argv) > 4 else None
    with open(argv[1], 'rb') as f:
        stock = f.read()
    with open(argv[3], encoding='latin-1') as f:
        layout = Layout(f.read())
    report = Report()

    for name, band, at in HTC_MIPI:
        data = load(after, name)
        report.line(data is not None and data[:MIPI_SIZE] == stock[at:at + MIPI_SIZE], '%s (%s): HTC\'s MIPI table' % (name, band))

    fields, size, _ = layout.flat('sL1D_RF_CUSTOM_INPUT_DATA')
    htc = stock[HTC_RF_RECORD:HTC_RF_RECORD + size]
    elf = Elf(argv[2])
    symbol = elf.symbol('l1d_rf_custom_input_data')
    reference = elf.read(symbol.addr, symbol.size)
    differ = [f for f in fields if field(htc, *f[:3]) != field(reference, *f[:3])]
    for label, folder in (('before the flash', before), ('now', after)):
        data = load(folder, 'MT9W_001') if folder else None
        if folder and (data is None or len(data) < size):
            report.line(False, 'MT9W_001 %s: missing or too short' % label)
        elif folder:
            wrong = [f for f in differ if field(data, *f[:3]) != field(htc, *f[:3])]
            text = 'MT9W_001 %s: %d of the %d fields in which HTC and MediaTek differ hold HTC\'s value' % (
                label, len(differ) - len(wrong), len(differ))
            if folder is after:
                report.line(not wrong, text)
            else:
                print('      ' + text)

    status, _, _ = layout.flat('sl1CustomDRDIStautaDebugInfo')
    data = load(after, 'MT3S_002')
    values = {f[3]: field(data, *f[:3]) for f in status} if data else {}
    report.line(bool(values.get('l1d_drdi_status', 0) & 0x8000) and all(values.get(n) == 1 for n in WRITTEN),
                'MT3S_002: the modem stored its 2G data once (%d of 5 records written)' % sum(values.get(n) == 1 for n in WRITTEN))

    print('ALL OK' if not report.failed else 'FAILED: %d' % report.failed)
    return int(bool(report.failed))


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
