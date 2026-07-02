"""Dataset constants for the PGC ArcticDEM mapterhorn source.

ArcticDEM v4.1, 2 m mosaic.
This is the only file that differs between arcticdem-update and rema-update; the
other scripts import these constants so they stay identical across the two repos.
"""

# mapterhorn source directory name (source-catalog/<SOURCE_NAME>/)
SOURCE_NAME = 'arcticdem'
DATASET_TITLE = 'ArcticDEM'

# Public, anonymous AWS Open Data bucket (us-west-2).
S3_BASE = 'https://pgc-opendata-dems.s3.us-west-2.amazonaws.com/'
# 2 m mosaic product prefix. Each tile dir holds dem/mad/count/browse/json/...
S3_PREFIX = 'arcticdem/mosaics/v4.1/2m/'
DEM_SUFFIX = '_dem.tif'  # keep only the DEM rasters

# Native CRS - NSIDC Sea Ice Polar Stereographic North. Used by the coverage map only.
EPSG = 3413

# PGC STAC API - authoritative tile footprints for the coverage map.
STAC_BASE = 'https://stac.pgc.umn.edu/api/v1/'
STAC_COLLECTION = 'arcticdem-mosaics-v4.1-2m'

# --- Size-driven splitting (see README) ---------------------------------------
# The dataset is too large for one mapterhorn source (PR #183: <=1-2 TB per source,
# compressed) and for the build machine's SSD (a split's raw download must fit
# source-store before source_to_cog ~halves it). We split north-south by the mosaic
# grid ROW index into fixed bands, each ~<=1.2 TiB raw (~0.5 TiB tarball). Boundaries
# are FIXED (computed once from the 2026-06-30 size inventory) so a periodic re-run
# keeps clean diffs: a new tile maps to its band purely by its row. BAND_START_ROWS
# holds the first grid row of each band, ascending. ArcticDEM: 7.82 TiB -> 7 bands.
import bisect
import re

BAND_START_ROWS = [7, 26, 34, 44, 54, 62, 68]


def tile_row(url):
    """Grid row index of a PGC mosaic tile, from the leading int of its filename.

    Filenames look like ``{row}_{col}_{sx}_{sy}_2m_v{ver}_dem.tif`` (REMA rows may
    carry a hemisphere letter, e.g. ``06s_...`` -> 6). Returns None if unparseable.
    """
    name = url.rstrip('/').split('/')[-1]
    m = re.match(r'(\d+)', name)
    return int(m.group(1)) if m else None


def band_index(row):
    """0-based band index for a grid row, via BAND_START_ROWS (clamped in range)."""
    i = bisect.bisect_right(BAND_START_ROWS, row) - 1
    return min(max(i, 0), len(BAND_START_ROWS) - 1)


def band_name(i):
    """mapterhorn source name for band i (lettered, e.g. arcticdema .. arcticdemg).

    Matches the source-catalog split convention (au5a.., us1aa..).
    """
    return f'{SOURCE_NAME}{chr(ord("a") + i)}'


def band_names():
    """All band source names, ascending."""
    return [band_name(i) for i in range(len(BAND_START_ROWS))]


def band_for_url(url):
    """Band source name a tile URL belongs to (band 0 if the row is unparseable)."""
    r = tile_row(url)
    return band_name(band_index(r) if r is not None else 0)
