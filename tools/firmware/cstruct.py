"""Byte offsets of the fields of a C struct, for ARM EABI (char 1, short 2, int, long, pointer and enum 4 bytes).

Reads the 'typedef struct {...} NAME;' blocks of a preprocessed source file (gcc -E), so all macros are already numbers.
With it a stored record can be read field by field instead of as a row of bytes.

    from cstruct import Layout
    fields, size, align = Layout(open('m12193.i').read()).flat('sL1D_RF_CUSTOM_INPUT_DATA')
    # fields: [(offset, size in bytes, signed, 'name[2].member'), ...]
"""
import re

_BASIC = {                       # name: (size and alignment, signed)
    'char': (1, True), 'signed char': (1, True), 'unsigned char': (1, False),
    'short': (2, True), 'signed short': (2, True), 'unsigned short': (2, False),
    'short int': (2, True), 'unsigned short int': (2, False),
    'int': (4, True), 'signed int': (4, True), 'unsigned int': (4, False), 'unsigned': (4, False),
    'long': (4, True), 'signed long': (4, True), 'unsigned long': (4, False),
    'long int': (4, True), 'unsigned long int': (4, False),
    'kal_uint8': (1, False), 'kal_int8': (1, True), 'kal_uint16': (2, False), 'kal_int16': (2, True),
    'kal_uint32': (4, False), 'kal_int32': (4, True), 'kal_char': (1, True), 'kal_bool': (1, False),
}
_ALIAS = re.compile(r'typedef\s+([A-Za-z_][\w ]*?)\s+([A-Za-z_]\w*)\s*;')
_STRUCT = re.compile(r'typedef\s+struct\s*\w*\s*\{([^{}]*?)\}\s*([A-Za-z_]\w*)\s*;', re.S)
_MEMBER = re.compile(r'^(.+?)\s*\b([A-Za-z_]\w*)\s*((?:\[[^\]]+\])*)$')
_NUMBER_ONLY = re.compile(r'^[\s\d()+\-*/xXa-fA-FuUlL]+$')


def _dimension(text):
    if not _NUMBER_ONLY.match(text):
        raise ValueError('array size is not a number: %r' % text)
    return int(eval(re.sub(r'(?<=[0-9a-fA-F])[uUlL]+', '', text), {'__builtins__': {}}))


class Layout:
    def __init__(self, text):
        self.alias = {m.group(2): ' '.join(m.group(1).split()) for m in _ALIAS.finditer(text)}
        self.structs = {m.group(2): self._members(m.group(1)) for m in _STRUCT.finditer(text)}

    @staticmethod
    def _members(body):
        """[(type, name, [dimensions])], or None when a member is something this small parser does not know"""
        members = []
        for line in body.split(';'):
            line = ' '.join(line.replace('const ', '').replace('volatile ', '').split())
            if not line:
                continue
            m = _MEMBER.match(line)
            if not m or '(' in m.group(1):
                return None
            members.append((' '.join(m.group(1).split()), m.group(2), re.findall(r'\[([^\]]+)\]', m.group(3))))
        return members

    def _type(self, name):
        """(size, alignment, signed, fields of a struct or None)"""
        name = ' '.join(name.split())
        for _ in range(10):
            if name in _BASIC or name in self.structs or name not in self.alias:
                break
            name = self.alias[name]
        if name.endswith('*'):
            return 4, 4, False, None
        if name in _BASIC:
            size, signed = _BASIC[name]
            return size, size, signed, None
        if name in self.structs:
            fields, size, align = self.flat(name)
            return size, align, None, fields
        raise KeyError('unknown type %r' % name)

    def flat(self, name):
        """every basic field of the struct, also inside arrays and inner structs: (fields, size, alignment)"""
        if self.structs[name] is None:
            raise ValueError('struct %s could not be parsed' % name)
        offset, struct_align, out = 0, 1, []
        for type_name, member, dimensions in self.structs[name]:
            dims = [_dimension(d) for d in dimensions]
            size, align, signed, inner = self._type(type_name)
            count = 1
            for d in dims:
                count *= d
            offset = (offset + align - 1) // align * align
            struct_align = max(struct_align, align)
            for i in range(count):
                rest, index = i, []
                for d in reversed(dims):
                    index.append(rest % d)
                    rest //= d
                label = member + ''.join('[%d]' % k for k in reversed(index))
                base = offset + i * size
                if inner is None:
                    out.append((base, size, signed, label))
                else:
                    out.extend((base + o, s, sg, label + '.' + n) for o, s, sg, n in inner)
            offset += size * count
        return out, (offset + struct_align - 1) // struct_align * struct_align, struct_align
