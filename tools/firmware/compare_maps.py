"""Compares two GNU ld map files of the same project: section sizes per object file, output sections, and moved symbols.

usage: python compare_maps.py A.map B.map

It answers "what did this source change do to the layout?" in a few seconds, before the images are compared word by word
(compare_builds.py). A change that only replaces data must keep every size and every address.
"""
import collections
import sys

from linkmap import LinkMap


def main(argv):
    if len(argv) != 2:
        print(__doc__)
        return 2
    a, b = LinkMap(argv[0]), LinkMap(argv[1])
    sizes = lambda ld, key: sorted(n for _, n in ld.sections.get(key, []))

    print('input sections: A %d, B %d; padding bytes A %d, B %d' % (len(a.sections), len(b.sections), a.fill, b.fill))
    changed = [k for k in sorted(set(a.sections) | set(b.sections)) if sizes(a, k) != sizes(b, k)]
    print('input sections with another size, or only on one side: %d' % len(changed))
    for k in changed[:40]:
        print('  %-48s %-70s A %s  B %s' % (k[0][:48], k[1][-70:], sizes(a, k) or '-', sizes(b, k) or '-'))

    print('output sections with another address or size:')
    show = lambda v: '0x%08x 0x%x' % v if v else '-'
    for name in sorted(set(a.outputs) | set(b.outputs)):
        if a.outputs.get(name) != b.outputs.get(name):
            print('  %-24s A %s  B %s' % (name, show(a.outputs.get(name)), show(b.outputs.get(name))))

    both = [s for s in a.symbols if s in b.symbols]
    print('symbols: A %d, B %d, in both %d' % (len(a.symbols), len(b.symbols), len(both)))
    for s in sorted(set(a.symbols) ^ set(b.symbols))[:20]:
        print('  only %s: %s' % ('A' if s in a.symbols else 'B', s))
    moves = collections.Counter(b.symbols[s] - a.symbols[s] for s in both)
    print('symbol moves (B - A): ' + ', '.join('%+d: %d' % m for m in moves.most_common(12)))
    moved = sorted((a.symbols[s], s, b.symbols[s] - a.symbols[s]) for s in both if b.symbols[s] != a.symbols[s])
    if moved:
        print('first moved symbol: %s at 0x%08x, move %+d' % (moved[0][1], moved[0][0], moved[0][2]))
        print('last moved symbol:  %s at 0x%08x, move %+d' % (moved[-1][1], moved[-1][0], moved[-1][2]))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
