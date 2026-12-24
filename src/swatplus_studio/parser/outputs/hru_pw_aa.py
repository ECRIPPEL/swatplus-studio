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

from swatplus_studio.parser.outputs._base import read_aa_output

COLUMNS: tuple[str, ...] = (
    "jday", "mon", "day", "yr", "unit", "gis_id", "name",
    "lai", "bioms", "yield", "residue", "sol_tmp",
    "strsw", "strsa", "strstmp", "strsn", "strsp", "strss",
    "nplt", "percn", "pplnt",
    "tmx", "tmn", "tmpav", "solarad", "wndspd", "rhum",
    "phubas0", "lai_max", "bm_max", "bm_grow", "c_gro",
)  # fmt: skip
"""The header ``hru_output.f90`` writes for HRU plant / weather outputs, without the trailing
``plant_cov`` / ``mgt_ops`` labels.

``hru_pw_day`` / ``hru_pw_mon`` use the same header and write format, so the series reader
shares this table. At a monthly step ``lai`` and ``bioms`` are the means of the daily values
over the month (``hruout_plantweather_ave`` in ``output_landscape_module.f90``); ``bm_max``
is the largest daily biomass; ``lai_max`` is never assigned at rev 61.0.2.61, so it is 0.
"""


def parse_hru_pw_aa(path: Path) -> pd.DataFrame:
    """Parse ``hru_pw_aa.txt`` into a DataFrame."""
    return read_aa_output(path, columns=COLUMNS, optional_columns=("plant_cov", "mgt_ops"))
