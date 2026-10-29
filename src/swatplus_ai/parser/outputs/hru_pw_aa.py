"""Parser for ``hru_pw_aa.txt`` — per-HRU annual-average plant / weather.

Per-HRU version of :mod:`basin_pw_aa`: one row per HRU with LAI, biomass,
yield, residue, soil temperature, stress factors, plant population,
percolating nitrate, weather averages and plant-growth summary. The
trailing ``plant_cov`` / ``mgt_ops`` values are written for every HRU
by rev.61.0.2+ binaries; rev.61.0.1 headers lack them, and the
DataFrame then lacks those two columns.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from swatplus_ai.parser.outputs._base import read_aa_output

_CORE_HEADER: tuple[str, ...] = (
    "jday", "mon", "day", "yr", "unit", "gis_id", "name",
    "lai", "bioms", "yield", "residue", "sol_tmp",
    "strsw", "strsa", "strstmp", "strsn", "strsp", "strss",
    "nplt", "percn", "pplnt",
    "tmx", "tmn", "tmpav", "solarad", "wndspd", "rhum",
    "phubas0", "lai_max", "bm_max", "bm_grow", "c_gro",
)  # fmt: skip


def parse_hru_pw_aa(path: Path) -> pd.DataFrame:
    """Parse ``hru_pw_aa.txt`` into a DataFrame."""
    return read_aa_output(path, columns=_CORE_HEADER, optional_columns=("plant_cov", "mgt_ops"))
