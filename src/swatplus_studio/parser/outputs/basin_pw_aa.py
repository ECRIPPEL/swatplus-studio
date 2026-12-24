"""Parser for ``basin_pw_aa.txt`` — basin-scale annual-average plant / weather.

One data row per basin. ``_CORE_HEADER`` covers LAI, biomass, yield,
residue, soil temperature, plant stress factors (water / aeration /
temperature / nitrogen / phosphorus / salinity), nplt, percn, pplnt,
weather averages (tmx / tmn / tmpav / solarad / wndspd / rhum), PHU, and
plant-growth summary. The header reuses the HRU ``pw_hdr``, so
rev.61.0.2+ binaries end it with ``plant_cov`` / ``mgt_ops``, but
``basin_output.f90`` writes only the physical fields: those two
columns come through as ``None``.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from swatplus_studio.parser.outputs._base import read_aa_output

_CORE_HEADER: tuple[str, ...] = (
    "jday", "mon", "day", "yr", "unit", "gis_id", "name",
    "lai", "bioms", "yield", "residue", "sol_tmp",
    "strsw", "strsa", "strstmp", "strsn", "strsp", "strss",
    "nplt", "percn", "pplnt",
    "tmx", "tmn", "tmpav", "solarad", "wndspd", "rhum",
    "phubas0", "lai_max", "bm_max", "bm_grow", "c_gro",
)  # fmt: skip

# The columns of the daily / monthly / yearly files of this kind too
# (``SeriesAccessor``).
COLUMNS: tuple[str, ...] = _CORE_HEADER


def parse_basin_pw_aa(path: Path) -> pd.DataFrame:
    """Parse ``basin_pw_aa.txt`` into a DataFrame."""
    return read_aa_output(
        path,
        columns=_CORE_HEADER,
        optional_columns=("plant_cov", "mgt_ops"),
        basin_scope=True,
    )
