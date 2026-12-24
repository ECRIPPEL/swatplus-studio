"""Parser for ``hru_wb_aa.txt`` — per-HRU annual-average water balance.

Same core schema as :mod:`basin_wb_aa` but one data row per HRU; URU
ships ~12,500 rows. ``hru_output.f90`` writes each HRU's
``lum%plant_cov`` and ``lum%mgt_ops`` (single tokens read list-directed
from ``landuse.lum``) after the physical fields, so every row is as
wide as the header. rev.61.0.1 binaries write neither the labels nor
the values; the DataFrame then simply lacks those two columns.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from swatplus_studio.parser.outputs._base import read_aa_output

_CORE_HEADER: tuple[str, ...] = (
    "jday", "mon", "day", "yr", "unit", "gis_id", "name",
    "precip", "snofall", "snomlt", "surq_gen", "latq", "wateryld", "perc",
    "et", "ecanopy", "eplant", "esoil", "surq_cont", "cn",
    "sw_init", "sw_final", "sw_ave", "sw_300", "sno_init", "sno_final", "snopack",
    "pet", "qtile", "irr", "surq_runon", "latq_runon", "overbank",
    "surq_cha", "surq_res", "surq_ls", "latq_cha", "latq_res", "latq_ls",
    "gwsoilq", "satex", "satex_chan", "sw_change",
    "lagsurf", "laglatq", "lagsatex",
    "wet_evap", "wet_oflo", "wet_stor",
)  # fmt: skip

# The columns of the daily / monthly / yearly files of this kind too
# (``SeriesAccessor``).
COLUMNS: tuple[str, ...] = _CORE_HEADER


def parse_hru_wb_aa(path: Path) -> pd.DataFrame:
    """Parse ``hru_wb_aa.txt`` into a DataFrame."""
    return read_aa_output(path, columns=_CORE_HEADER, optional_columns=("plant_cov", "mgt_ops"))
