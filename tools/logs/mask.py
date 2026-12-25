"""Masks personal data in phone logs before a line is shown or copied anywhere.

usage: python mask.py < raw.txt > masked.txt          or in a program:  from mask import mask

Hidden: phone numbers, SIM and device identifiers (every run of seven or more digits), MAC addresses, public and private IP
addresses, and the numbers of cells and areas, which tell where the phone was. Times, local addresses and short numbers stay.
A masked log is still no public log: read it before you share it.
"""
import ipaddress
import re
import sys

_MAC = re.compile(r'(?i)\b(?:[0-9a-f]{2}:){5}[0-9a-f]{2}\b')
_IPV4 = re.compile(r'(?<![\d.])(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?![\d.])')
_IPV6 = re.compile(r'(?<![0-9A-Fa-f:])(?:[0-9A-Fa-f]{1,4}:){2,7}[0-9A-Fa-f]{0,4}(?::[0-9A-Fa-f]{1,4}){0,6}')
_PLACE = re.compile(r'(?i)\b(cid|ci|lac|tac|pci|psc|cellid|cell_id|mCi|mTac|mLac|mPci|mCid|mPsc|uarfcn|earfcn)([=: ]+)(-?\d+)')
_HEX_ID = re.compile(r'"[0-9A-Fa-f]{4,8}"')
_LONG_NUMBER = re.compile(r'(?<![0-9A-Za-z])\+?\d{7,}')
_TIME = re.compile(r'\d{1,2}:\d{2}:\d{2}')


def _ipv4(m):
    text = '.'.join(m.groups())
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:                                     # a version number, not an address
        return text
    if ip.is_loopback or ip.is_link_local or text.startswith('0.') or text == '255.255.255.255':
        return text
    return m.group(1) + '.x.x.x' if ip.is_private else 'PUBLIC.x.x.x'


def _ipv6(m):
    text = m.group(0)
    if text.count(':') < 2 or not re.search(r'[0-9A-Fa-f]{2}', text) or _TIME.match(text):
        return text
    return 'fe80::LOCAL' if text.lower().startswith('fe80') else 'IPV6'


def mask(line):
    line = _MAC.sub('MAC', line)
    line = _IPV4.sub(_ipv4, line)
    line = _IPV6.sub(_ipv6, line)
    line = _PLACE.sub(lambda m: m.group(1) + m.group(2) + '#', line)
    line = _HEX_ID.sub('"ID"', line)
    return _LONG_NUMBER.sub('#', line)


if __name__ == '__main__':
    for text in sys.stdin:
        sys.stdout.write(mask(text))
