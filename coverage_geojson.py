#!/usr/bin/env python3
# Export tile footprints as GeoJSON (WGS84) for external map review (see README).
import argparse
import json
from pathlib import Path

import pgc_config as cfg
import stac_cache

THIS_DIR = Path(__file__).parent
CATALOG = THIS_DIR / 'mapterhorn' / 'source-catalog'


def load_lines(path):
    if not path.exists():
        return []
    return [ln.strip() for ln in path.read_text().splitlines() if ln.strip()]


def collect_urls(new_only):
    """Return [(band, url), ...] across all bands (full list, or the deltas)."""
    out = []
    for band in cfg.band_names():
        if new_only:
            urls = load_lines(THIS_DIR / f'new_file_list_{band}.txt')
        else:
            urls = load_lines(CATALOG / band / 'file_list.txt')
        out += [(band, u) for u in urls]
    return out


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--new-only', action='store_true',
                    help='use the per-band new_file_list_<band>.txt deltas instead of the full lists')
    ap.add_argument('--out', default=None)
    ap.add_argument('--refresh', action='store_true', help='refresh the STAC geometry cache')
    args = ap.parse_args()

    pairs = collect_urls(args.new_only)
    if not pairs:
        print('no tiles found (run create_file_list.py first)')
        return

    geoms = stac_cache.load_geometries(refresh=args.refresh)
    features = []
    missing = 0
    for band, url in pairs:
        iid = stac_cache.item_id_from_url(url)
        g = geoms.get(iid)
        if not g:
            missing += 1
            continue
        features.append({
            'type': 'Feature',
            'properties': {'id': iid, 'band': band},
            'geometry': g,
        })

    default = 'new_files.geojson' if args.new_only else 'coverage.geojson'
    out = Path(args.out) if args.out else (THIS_DIR / default)
    out.write_text(json.dumps({'type': 'FeatureCollection', 'features': features}))
    note = f' ({missing} missing from STAC cache)' if missing else ''
    print(f'wrote {len(features):,} features to {out}{note}')


if __name__ == '__main__':
    main()
