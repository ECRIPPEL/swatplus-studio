"""Parser for ``basin_ls_aa.txt`` — basin-scale annual-average land-surface.

Covers sediment yield, sediment-associated N / P, surface-runoff nitrate
and labile-P, USLE soil-loss summary, lateral / tile-drain nitrate loads,
leached labile-P, saturated-excess nitrogen. ``_CORE_HEADER`` mirrors
the Fortran ``output_nutcarb_ls`` physical fields (see
https://github.com/swat-model/swatplus/blob/main/src/output_landscape_module.f90).
The header reuses the HRU ``ls_hdr``, so rev.61.0.2+ binaries end it
with ``plant_cov`` / ``mgt_ops`` / ``percn``, but ``basin_output.f90``
writes only the physical fields: those columns come through as ``None``.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from swatplus_studio.parser.outputs._base import read_aa_output

_CORE_HEADER: tuple[str, ...] = (
    "jday", "mon", "day", "yr", "unit", "gis_id", "name",
    "sedyld", "sedorgn", "sedorgp", "surqno3", "lat3no3", "surqsolp",
    "usle", "sedminp", "tileno3", "lchlabp", "tilelabp", "satexn",
)  # fmt: skip

# The columns of the daily / monthly / yearly files of this kind too
# (``SeriesAccessor``).
COLUMNS: tuple[str, ...] = _CORE_HEADER


def parse_basin_ls_aa(path: Path) -> pd.DataFrame:
    """Parse ``basin_ls_aa.txt`` into a DataFrame."""
    return read_aa_output(
        path,
        columns=_CORE_HEADER,
        optional_columns=("plant_cov", "mgt_ops", "percn"),
        basin_scope=True,
    )
