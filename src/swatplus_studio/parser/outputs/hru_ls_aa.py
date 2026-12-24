"""Parser for ``hru_ls_aa.txt`` — per-HRU annual-average land-surface.

Per-HRU version of :mod:`basin_ls_aa`: sediment yield, sediment-associated
N / P, surface-runoff nitrate / labile-P, USLE soil-loss summary,
lateral / tile nitrate, leached and tile labile-P, saturated-excess N.
The trailing ``plant_cov`` / ``mgt_ops`` / ``percn`` columns are the HRU
plant-cover, management schedule and leached nitrate (``percn_aa``)
that ``hru_output.f90`` writes after the physical fields. rev.61.0.1
headers lack them, and the DataFrame then lacks those columns.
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


def parse_hru_ls_aa(path: Path) -> pd.DataFrame:
    """Parse ``hru_ls_aa.txt`` into a DataFrame."""
    return read_aa_output(
        path,
        columns=_CORE_HEADER,
        optional_columns=("plant_cov", "mgt_ops", "percn"),
    )
