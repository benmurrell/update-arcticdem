#!/usr/bin/env python3
# Merge a band's prior published tiles with its freshly-downloaded delta (see README).
# Incremental-update workflow adapted from wipfli/swissalti3d-update.
import shutil
import sys
from pathlib import Path

STORE = Path(__file__).parent / 'source-store'


def move_tifs(src, dest, label):
    if not src.exists():
        print(f'  {label}: {src} not found, skipping')
        return 0
    n = 0
    for tif in sorted(src.glob('*.tif')):
        target = dest / tif.name
        if target.exists():
            target.unlink()  # immutable filename -> identical content; new wins
        shutil.move(str(tif), str(target))
        n += 1
    print(f'  {label}: moved {n} tif(s) from {src.name}/')
    return n


def main():
    if len(sys.argv) != 2:
        print('Usage: merge.py <band>')
        sys.exit(1)
    band = sys.argv[1]
    dest = STORE / band
    dest.mkdir(parents=True, exist_ok=True)
    old_n = move_tifs(STORE / f'old{band}', dest, 'old (prior tarball)')
    new_n = move_tifs(STORE / f'update{band}', dest, 'new (delta)')
    total = len(list(dest.glob('*.tif')))
    print(f'merged into {dest}: {total} tif(s) ({old_n} old + {new_n} new before collisions)')


if __name__ == '__main__':
    main()
