# update-arcticdem

Tooling to add and maintain the **ArcticDEM** source in
[Mapterhorn](https://github.com/mapterhorn/mapterhorn), modeled on
[`wipfli/swissalti3d-update`](https://github.com/wipfli/swissalti3d-update).

It enumerates every PGC ArcticDEM 2 m mosaic DEM tile from the public AWS Open
Data bucket, **splits them into size-bounded bands** (each its own mapterhorn
source), visualizes coverage, and drives the standard Mapterhorn source pipeline
(download -> process -> tarball) per band so the result can be contributed as PRs.
It is designed to be **re-run periodically** to pick up new upstream tiles and
produce clean, minimal diffs for follow-up PRs.

- Dataset: ArcticDEM Mosaic v4.1, 2 m, EPSG:3413 (NSIDC Sea Ice Polar Stereographic North)
- Source bucket: `s3://pgc-opendata-dems/arcticdem/mosaics/v4.1/2m/` (anonymous, us-west-2)
- Scale: **9,126 DEM tiles, 7.82 TiB raw** (~ 3.9 TiB after `source_to_cog` halving)
- Split: **7 bands `arcticdema ... arcticdemg`** (~0.5 TiB tarball each - see [Splitting](#splitting--size))
- License: data is CC-BY-4.0 (see [Attribution](#attribution)); this repo's code is Apache-2.0

## Layout

```
update-arcticdem/
├── pgc_config.py            # dataset constants + band thresholds (only per-repo file)
├── create_file_list.py      # S3 LIST -> per-band file_list.txt + per-band deltas
├── merge.py                 # incremental update: merge prior tarball + new delta (per band)
├── stac_cache.py            # fetch/cache PGC STAC tile footprints (for the map)
├── coverage_map.py          # polar PNG coverage map, colored per split (+ diff)
├── coverage_geojson.py      # tile footprints -> GeoJSON for external viewers
├── source_to_cog.py         # ─┐ symlinks into the mapterhorn submodule's pipeline
├── source_bounds.py         #  │ scripts, so the per-band build steps can run from
├── source_polygonize.py     #  │ this repo root (uv finds pyproject here)
├── source_create_tarball.py #  │
├── utils.py                 # ─┘
├── pyproject.toml           # symlink -> mapterhorn/pipelines/pyproject.toml
├── uv.lock                  # symlink -> mapterhorn/pipelines/uv.lock
└── mapterhorn/              # git submodule (mapterhorn/mapterhorn)
    └── source-catalog/
        ├── arcticdema/      # one PR payload per band (arcticdema ... arcticdemg)
        │   ├── file_list.txt   # generated per band by create_file_list.py
        │   ├── metadata.json
        │   ├── Justfile
        │   └── LICENSE.pdf     # CC-BY-4.0
        └── ...
```

## Setup

```sh
git clone --recursive git@github.com:<you>/update-arcticdem.git
# or, if already cloned without --recursive:
git submodule update --init
```

The symlinks and the source pipeline need the `mapterhorn` submodule checked out.
`create_file_list.py` itself only needs `requests` and works without it.

## Workflow

### 1. Build / refresh the file lists (all bands at once)

```sh
uv run --no-project --with requests python create_file_list.py
```

Lists the bucket directly (the bucket is the source of truth), keeps only
`*_dem.tif`, **excludes tiles whose footprint is entirely outside Web Mercator**
(~85 deg N/S, from the STAC footprints - they can't appear on a web map), and
**routes each tile to its band by mosaic grid row** (fixed thresholds in
`pgc_config.BAND_START_ROWS`). Writes
`mapterhorn/source-catalog/<band>/file_list.txt` for every band, **preserving
existing line order and appending only genuinely-new tiles** (dropping removed
ones) so re-runs yield minimal diffs. Each band's delta is written to
`new_file_list_<band>.txt` for the download step.

### 2. Visualize coverage (optional)

```sh
uv run --no-project --with requests --with matplotlib --with pyproj \
    python coverage_map.py --which all
```

Renders `coverage_current.png` / `coverage_committed.png` - **each tile colored by
its split (band)** with a per-band legend, like the us1 map - and
`coverage_diff.png` (new = green, removed = red, unchanged = gray). Footprints come
from the PGC STAC API (cached under `.stac_cache/`), drawn in EPSG:3413 for an
undistorted polar layout. `coverage_geojson.py` exports the footprints as GeoJSON
(`--new-only` for just the deltas; each feature tagged with its `band`).

### 3a. Initial build - per band, from scratch (the Justfile)

Each band is an independent mapterhorn source. Build them **one at a time** so the
SSD only holds one band's data. For band `<b>` (e.g. `arcticdema`):

```sh
cd mapterhorn/pipelines
just --justfile ../source-catalog/<b>/Justfile     # download -> to_cog -> bounds -> polygonize -> tarball
```

Repeat for each band. Set the polygonize thread count in each Justfile to
`min(cores, RAM_GiB / 2)` (pipeline uses ~2 GiB/thread).

> PGC tiles are already cloud-optimized GeoTIFFs. The `source_to_cog` step is there
> for LERC re-compression (it roughly halves size); validate/trim the exact steps
> on the first real run.

### 3b. Incremental update - per band, process only the delta

Once a band is published you don't rebuild it; reprocess **only its new tiles** and
merge with the prior tarball. The root-level pipeline symlinks (and `merge.py`) make
these steps runnable from the repo root. For band `<b>`:

```sh
# (after step 1 refreshed file lists + wrote new_file_list_<b>.txt)
mkdir -p source-store/update<b>
( cd source-store/update<b> && cat ../../new_file_list_<b>.txt | parallel -j 16 wget -c -q {} )
uv run python source_to_cog.py update<b>

wget https://download.mapterhorn.com/sources/<b>.tar -O <b>.tar
mkdir -p source-store/old<b> && tar xf <b>.tar -C source-store/old<b>

uv run python merge.py <b>                 # union old + new -> source-store/<b>/
uv run python source_bounds.py <b>
uv run python source_polygonize.py <b> 32
uv run python source_create_tarball.py <b>
```

`merge.py` unions by filename (PGC filenames are immutable, so a name in both is
identical) and keeps upstream removals - matching Mapterhorn's backfill precedent.

### 4. Contribute / host

Add the changed `source-catalog/<band>/` folders to a branch in the `mapterhorn`
submodule, push to your mapterhorn fork, and open a PR - linking the per-band
tarballs and the PMTiles you host. Per
[CONTRIBUTING](https://github.com/mapterhorn/mapterhorn/blob/main/CONTRIBUTING.md)
you build both the tarball **and** PMTiles and host them yourself; maintainers then
publish to Cloudflare R2 (`download.mapterhorn.com`) and re-aggregate the planet.

**Hosting:** like [`varjas/mapterhorn`](https://huggingface.co/datasets/varjas/mapterhorn),
upload each `<band>.tar` plus a single grouped `arcticdem-pmtiles.tar` (one PMTiles
tar covers all bands, as `au5-pmtiles.tar` does for the au5 splits) to a HuggingFace
dataset (Pro: 10 TB, free egress) or Cloudflare R2 (free egress); a symmetric-gigabit
self-host works too (~1.5 h per band).

## Splitting / size

ArcticDEM is a single CRS (EPSG:3413), so unlike the us1 catalog (split by UTM zone)
there's no CRS reason to split - but the **size** forces it:

- **mapterhorn limit** ([PR #183](https://github.com/mapterhorn/mapterhorn/pull/183)):
  <= 1-2 TB per source *after* `source_to_cog` (5 TB hard cap).
- **build-machine SSD** (the binding constraint): `source-store/` must be on an SSD
  (pipelines README - random multi-thread access), and a band's **raw** download must
  fit it before `to_cog` halves it.

So we split **north-south by mosaic grid row** into **7 fixed bands**
(`BAND_START_ROWS = [7, 26, 34, 44, 54, 62, 68]`), each ~ 0.94-1.22 TiB raw -> ~
0.47-0.61 TiB tarball. Thresholds are **fixed** (computed once from a size
inventory) so periodic re-runs stay clean-diff: a new tile maps to its band purely
by row. Individual GeoTIFFs are well under the 10 GB `source_slice.py` threshold.

## Credits

- Repository layout and the incremental-update workflow are modeled on
  [`wipfli/swissalti3d-update`](https://github.com/wipfli/swissalti3d-update) by Oliver
  Wipfli (Apache-2.0); `merge.py` is adapted from it.
- `create_file_list.py` and `coverage_map.py` are derived from the `us1` (USGS 3DEP)
  source tooling by Christopher Varjas in the Mapterhorn source catalog.
- The per-band build steps reuse [Mapterhorn](https://github.com/mapterhorn/mapterhorn)'s
  pipeline scripts (BSD-3-Clause) via the `mapterhorn` submodule.

See [`NOTICE`](NOTICE) for full attribution details.

## Attribution

ArcticDEM is licensed **CC-BY-4.0** (`LICENSE.pdf` in each band). Required citation:

> Porter, Claire, et al., 2023, "ArcticDEM, Version 4.1",
> https://doi.org/10.7910/DVN/3VDC4W, Harvard Dataverse, V1, [Date Accessed].

Also follow the PGC acknowledgement policy: https://www.pgc.umn.edu/guides/.
