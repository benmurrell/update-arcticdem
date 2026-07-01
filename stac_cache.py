"""Fetch & cache PGC STAC item geometries for the configured collection.

The coverage tools match each ``file_list.txt`` tile (filename minus the
``_dem.tif`` suffix) to its STAC item id and use that item's authoritative WGS84
footprint polygon. Geometries are cached to ``.stac_cache/<collection>.json`` so
repeated renders don't re-page the API.
"""
import json
from pathlib import Path

import requests

import pgc_config as cfg

CACHE_DIR = Path(__file__).parent / '.stac_cache'


def _cache_path():
    return CACHE_DIR / f'{cfg.STAC_COLLECTION}.json'


def fetch_all_geometries():
    """Page the STAC collection's items, returning ``{item_id: geometry}``."""
    url = f'{cfg.STAC_BASE}collections/{cfg.STAC_COLLECTION}/items'
    params = {'limit': 1000}
    geoms = {}
    page = 0
    while url:
        r = requests.get(url, params=params, timeout=120)
        r.raise_for_status()
        fc = r.json()
        for feat in fc.get('features', []):
            geoms[feat['id']] = feat['geometry']
        page += 1
        print(f'  STAC page {page}: {len(geoms):,} items so far')
        url = None
        params = None  # the `next` href already carries the cursor
        for link in fc.get('links', []):
            if link.get('rel') == 'next':
                url = link['href']
                break
    return geoms


def load_geometries(refresh=False):
    """Return ``{item_id: geometry}``, using the on-disk cache when present."""
    path = _cache_path()
    if path.exists() and not refresh:
        return json.loads(path.read_text())
    print(f'fetching STAC geometries for {cfg.STAC_COLLECTION} ...')
    geoms = fetch_all_geometries()
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(geoms))
    print(f'cached {len(geoms):,} STAC geometries to {path}')
    return geoms


def item_id_from_url(url):
    """Tile URL -> STAC item id (basename minus the ``_dem.tif`` suffix)."""
    name = url.rstrip().split('/')[-1]
    if name.endswith(cfg.DEM_SUFFIX):
        name = name[: -len(cfg.DEM_SUFFIX)]
    return name
