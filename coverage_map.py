#!/usr/bin/env python3
# Render a polar coverage map of the per-band tiles (committed / current / diff; see README).
# Derived from mapterhorn us1 tooling by Christopher Varjas.
import argparse
import subprocess
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.collections import PatchCollection
from matplotlib.patches import Polygon as MplPolygon
from pyproj import Transformer

import pgc_config as cfg
import stac_cache

THIS_DIR = Path(__file__).parent
SUBMODULE = THIS_DIR / 'mapterhorn'

# Distinct per-split fill colours (tab10/tab20-ish); indexed by band order.
BAND_PALETTE = [
    '#1f77b4', '#ff7f0e', '#2ca02c', '#d62728', '#9467bd',
    '#8c564b', '#e377c2', '#17becf', '#bcbd22', '#7f7f7f',
]
GRAY, GREEN, RED = '#d9d9d9', '#1a9850', '#d73027'
BAND_IDX = {name: i for i, name in enumerate(cfg.band_names())}


def band_file_rel(band):
    return f'source-catalog/{band}/file_list.txt'


def read_current():
    urls = []
    for band in cfg.band_names():
        p = SUBMODULE / band_file_rel(band)
        if p.exists():
            urls += [ln.strip() for ln in p.read_text().splitlines() if ln.strip()]
    return urls


def read_committed(ref):
    urls = []
    for band in cfg.band_names():
        r = subprocess.run(
            ['git', '-C', str(SUBMODULE), 'show', f'{ref}:{band_file_rel(band)}'],
            capture_output=True, text=True,
        )
        if r.returncode == 0:
            urls += [ln.strip() for ln in r.stdout.splitlines() if ln.strip()]
    return urls


def _rings(geometry):
    """Yield each exterior ring ([lon,lat] lists) of a (Multi)Polygon geometry."""
    t = geometry['type']
    if t == 'Polygon':
        yield geometry['coordinates'][0]
    elif t == 'MultiPolygon':
        for poly in geometry['coordinates']:
            yield poly[0]


def _polys(geometry, transformer):
    """Reproject a geometry's rings to polar metres, yielding matplotlib Polygons."""
    for ring in _rings(geometry):
        xs, ys = transformer.transform([p[0] for p in ring], [p[1] for p in ring])
        yield MplPolygon(list(zip(xs, ys)), closed=True)


def setup_panel(ax):
    ax.set_aspect('equal')
    ax.set_xticks([])
    ax.set_yticks([])
    for spine in ax.spines.values():
        spine.set_visible(False)
    ax.autoscale_view()


def save(fig, path, dpi):
    fig.savefig(path, dpi=dpi, bbox_inches='tight', pad_inches=0)
    plt.close(fig)


def coverage_map(urls, geoms, transformer, path, edge, dpi):
    """Per-split coloured coverage map with a per-band legend."""
    if not urls:
        print(f'  SKIP {path.name}: no tiles')
        return
    by_band_polys = {b: [] for b in cfg.band_names()}
    counts = {b: 0 for b in cfg.band_names()}
    missing = 0
    for url in urls:
        iid = stac_cache.item_id_from_url(url)
        g = geoms.get(iid)
        if not g:
            missing += 1
            continue
        band = cfg.band_for_url(url)
        counts[band] += 1
        by_band_polys[band].extend(_polys(g, transformer))

    fig, ax = plt.subplots(figsize=(10, 10))
    handles = []
    for band in cfg.band_names():
        polys = by_band_polys[band]
        color = BAND_PALETTE[BAND_IDX[band] % len(BAND_PALETTE)]
        if polys:
            ax.add_collection(PatchCollection(
                polys, facecolors=color,
                edgecolors='black' if edge > 0 else 'none', linewidths=edge))
        handles.append(mpatches.Patch(color=color, label=f'{band} ({counts[band]:,})'))
    setup_panel(ax)
    ax.legend(handles=handles, loc='lower left', fontsize=9, framealpha=0.9)
    save(fig, path, dpi)
    note = f' ({missing} missing from STAC cache)' if missing else ''
    print(f'  {path.name}: {sum(counts.values()):,} tiles in {len(cfg.band_names())} bands{note}')


def diff_map(committed, current, geoms, transformer, path, edge, dpi):
    if not current:
        print(f'  SKIP {path.name}: no current tiles')
        return
    cur_ids = {stac_cache.item_id_from_url(u) for u in current}
    com_ids = {stac_cache.item_id_from_url(u) for u in committed}

    def coloured(urls, other_ids, new_color):
        out = []
        for url in urls:
            iid = stac_cache.item_id_from_url(url)
            g = geoms.get(iid)
            if not g:
                continue
            color = GRAY if iid in other_ids else new_color
            out += [(p, color) for p in _polys(g, transformer)]
        return out

    items = coloured(current, com_ids, GREEN)  # current: unchanged(gray) or new(green)
    removed_ids = com_ids - cur_ids
    items += coloured(
        [u for u in committed if stac_cache.item_id_from_url(u) in removed_ids],
        set(), RED,
    )

    n_new = len(cur_ids - com_ids)
    n_same = len(cur_ids & com_ids)
    n_removed = len(removed_ids)

    fig, ax = plt.subplots(figsize=(10, 10))
    for color in (GRAY, GREEN, RED):  # red/green drawn last (on top)
        polys = [p for p, c in items if c == color]
        if polys:
            ax.add_collection(PatchCollection(
                polys, facecolors=color,
                edgecolors='black' if edge > 0 else 'none', linewidths=edge))
    setup_panel(ax)
    ax.legend(handles=[
        mpatches.Patch(color=GREEN, label=f'new ({n_new:,})'),
        mpatches.Patch(color=RED, label=f'removed ({n_removed:,})'),
        mpatches.Patch(color=GRAY, label=f'unchanged ({n_same:,})'),
    ], loc='lower left', fontsize=11, framealpha=0.9)
    save(fig, path, dpi)
    print(f'  {path.name}: {n_new:,} new / -{n_removed:,} removed / {n_same:,} unchanged')


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--which', choices=['committed', 'current', 'diff', 'all'], default='all')
    ap.add_argument('--ref', default='HEAD', help='mapterhorn commit-ish for the committed baseline')
    ap.add_argument('--out-dir', default=str(THIS_DIR))
    ap.add_argument('--edge', type=float, default=0.1, help='tile border line width (0 = none)')
    ap.add_argument('--dpi', type=int, default=300)
    ap.add_argument('--refresh', action='store_true', help='refresh the STAC geometry cache')
    args = ap.parse_args()
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    geoms = stac_cache.load_geometries(refresh=args.refresh)
    transformer = Transformer.from_crs('EPSG:4326', f'EPSG:{cfg.EPSG}', always_xy=True)

    committed = current = None
    if args.which in ('committed', 'diff', 'all'):
        print(f'reading committed ({args.ref})...')
        committed = read_committed(args.ref)
    if args.which in ('current', 'diff', 'all'):
        print('reading current (working tree)...')
        current = read_current()

    if args.which in ('committed', 'all'):
        coverage_map(committed, geoms, transformer,
                     out_dir / 'coverage_committed.png', args.edge, args.dpi)
    if args.which in ('current', 'all'):
        coverage_map(current, geoms, transformer,
                     out_dir / 'coverage_current.png', args.edge, args.dpi)
    if args.which in ('diff', 'all'):
        diff_map(committed, current, geoms, transformer,
                 out_dir / 'coverage_diff.png', args.edge, args.dpi)


if __name__ == '__main__':
    main()
