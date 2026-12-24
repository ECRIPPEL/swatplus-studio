"""Parser for ``hru_nb_aa.txt`` — per-HRU annual-average nutrient balance.

Per-HRU version of :mod:`basin_nb_aa`: grazing / fertilizer /
fixation / denitrification / mineralization fluxes, atmospheric
deposition, plant uptake, groundwater-to-soil contributions. The
trailing ``plant_cov`` / ``mgt_ops`` values are written for every HRU
by rev.61.0.2+ binaries; rev.61.0.1 headers lack them, and the
DataFrame then lacks those two columns.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from swatplus_studio.parser.outputs._base import read_aa_output

_CORE_HEADER: tuple[str, ...] = (
    "jday", "mon", "day", "yr", "unit", "gis_id", "name",
    "grzn", "grzp", "lab_min_p", "act_sta_p",
    "fertn", "fertp", "fixn", "denit",
    "act_nit_n", "act_sta_n", "org_lab_p",
    "rsd_nitorg_n", "rsd_laborg_p",
    "no3atmo", "nh4atmo", "nuptake", "puptake",
    "gwsoiln", "gwsoilp",
)  # fmt: skip

# The columns of the daily / monthly / yearly files of this kind too
# (``SeriesAccessor``).
COLUMNS: tuple[str, ...] = _CORE_HEADER


def parse_hru_nb_aa(path: Path) -> pd.DataFrame:
    """Parse ``hru_nb_aa.txt`` into a DataFrame."""
    return read_aa_output(path, columns=_CORE_HEADER, optional_columns=("plant_cov", "mgt_ops"))
