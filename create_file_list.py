#!/usr/bin/env python3
# Enumerate PGC 2 m mosaic DEM tiles on S3 into per-band file lists (see README).
# Derived from mapterhorn us1 tooling by Christopher Varjas.
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

import requests

import pgc_config as cfg
import stac_cache

NS = {'s3': 'http://s3.amazonaws.com/doc/2006-03-01/'}
THIS_DIR = Path(__file__).parent
CATALOG = THIS_DIR / 'mapterhorn' / 'source-catalog'

# Web Mercator (EPSG:3857) coverage limit; nothing maps poleward of this.
WEBMERC_LAT = 85.0511287798066  # atan(sinh(pi))


def list_s3_objects(prefix):
    """Yield ``(key, size_bytes)`` for every object under ``prefix``, paginated.

    Anonymous ``list-type=2`` over the public ``pgc-opendata-dems`` bucket with no
    delimiter, so every key under the prefix is returned recursively. S3 returns
    keys in stable UTF-8 binary order, which makes first-run output deterministic.
    The ``<Size>`` field comes back for free, so we use it for per-band size totals.
    """
    token = None
    while True:
        params = {'list-type': '2', 'prefix': prefix}
        if token:
            params['continuation-token'] = token

        response = requests.get(cfg.S3_BASE, params=params, timeout=60)
        response.raise_for_status()
        root = ET.fromstring(response.content)

        for c in root.findall('.//s3:Contents', NS):
            key = c.findtext('s3:Key', namespaces=NS)
            if key:
                yield key, int(c.findtext('s3:Size', default='0', namespaces=NS))

        truncated = root.findtext('s3:IsTruncated', default='false', namespaces=NS)
        token = root.findtext('s3:NextContinuationToken', namespaces=NS)
        if truncated != 'true' or not token:
            break


def merge_preserving_order(existing_urls, new_urls):
    """Keep existing lines in place (dropping removed), then append new tiles.

    Ported from the us1 catalog (grid_utils.merge_preserving_order): avoids
    ``sorted(set(...))`` churn so a periodic re-run yields a minimal diff -
    surviving tiles stay put, removed tiles disappear, new tiles append.
    """
    new_set = set(new_urls)
    seen = set()
    merged = []
    for url in existing_urls:
        if url in new_set and url not in seen:
            merged.append(url)
            seen.add(url)
    for url in new_urls:
        if url not in seen:
            merged.append(url)
            seen.add(url)
    return merged


def write_band(band, new_urls):
    """Merge a band's new tile list into its source-catalog file_list.txt.

    Returns (total, added, removed) counts. Also writes the per-band delta to
    new_file_list_<band>.txt for the incremental download step.
    """
    out_file = CATALOG / band / 'file_list.txt'
    existing = []
    if out_file.exists():
        existing = [ln.strip() for ln in out_file.read_text().splitlines() if ln.strip()]

    merged = merge_preserving_order(existing, new_urls)
    existing_set = set(existing)
    added = [u for u in merged if u not in existing_set]
    removed = sorted(existing_set - set(merged))

    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text('\n'.join(merged) + '\n')
    (THIS_DIR / f'new_file_list_{band}.txt').write_text(
        '\n'.join(added) + ('\n' if added else '')
    )
    return merged, added, removed


def within_web_mercator(url, geometries):
    """Whether the tile's footprint has any coverage inside Web Mercator.

    False only if the STAC footprint lies entirely poleward of ``WEBMERC_LAT`` -
    wholly north (ArcticDEM near the pole) or wholly south (REMA near the pole);
    those tiles can't appear on a web map. Tiles with no STAC geometry are kept.
    """
    geom = geometries.get(stac_cache.item_id_from_url(url))
    if geom is None:
        return True
    lats = []
    stack = [geom['coordinates']]
    while stack:
        c = stack.pop()
        if c and isinstance(c[0], (int, float)):
            lats.append(c[1])
        else:
            stack.extend(c)
    return min(lats) <= WEBMERC_LAT and max(lats) >= -WEBMERC_LAT


def main():
    print(f'Listing s3://pgc-opendata-dems/{cfg.S3_PREFIX} ...')
    geometries = stac_cache.load_geometries()
    by_band = defaultdict(list)
    by_band_bytes = defaultdict(int)
    scanned = 0
    total_tiles = 0
    total_bytes = 0
    outside = 0
    for key, size in list_s3_objects(cfg.S3_PREFIX):
        scanned += 1
        if key.endswith(cfg.DEM_SUFFIX):
            url = f'{cfg.S3_BASE}{key}'
            if not within_web_mercator(url, geometries):
                outside += 1
                continue
            band = cfg.band_for_url(url)
            by_band[band].append(url)
            by_band_bytes[band] += size
            total_tiles += 1
            total_bytes += size
        if scanned % 50000 == 0:
            print(f'  scanned {scanned:,} keys, {total_tiles:,} DEM tiles so far')
    TiB = 1024 ** 4
    print(f'Found {total_tiles:,} {cfg.DEM_SUFFIX} tiles, {total_bytes / TiB:.2f} TiB raw '
          f'({scanned:,} keys scanned; {outside} excluded outside Web Mercator)\n')

    grand_added = grand_removed = 0
    for band in cfg.band_names():  # stable order; empty bands still rewritten
        merged, added, removed = write_band(band, by_band.get(band, []))
        grand_added += len(added)
        grand_removed += len(removed)
        raw = by_band_bytes.get(band, 0)
        flag = f'  (+{len(added)} / -{len(removed)})' if (added or removed) else ''
        print(f'  {band}: {len(merged):,} tiles, {raw / TiB:.3f} TiB raw '
              f'(~{raw / 2 / TiB:.3f} TiB tarball){flag}')

    unknown = set(by_band) - set(cfg.band_names())
    if unknown:
        print(f'  WARNING: {sum(len(by_band[b]) for b in unknown)} tiles fell outside '
              f'known bands: {sorted(unknown)}')

    print(f'\nTotal: {total_tiles:,} tiles across {len(cfg.band_names())} bands  '
          f'(+{grand_added} new / -{grand_removed} removed since last run)')
    if grand_added:
        print('Per-band deltas written to new_file_list_<band>.txt')


if __name__ == '__main__':
    main()
