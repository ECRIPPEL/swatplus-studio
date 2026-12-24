"""Parser for ``aquifer_aa.txt`` — per-aquifer annual-average state / fluxes.

One row per aquifer (``aqu###``). Columns include baseflow, depth to
water table, storage, recharge, seepage, revap, nitrate storage and
loads (lateral, percolated, seeped), mineral P, organic N and P, and
the split of outflow to channels / reservoirs / landscape.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from swatplus_studio.parser.outputs._base import read_aa_output

COLUMNS: tuple[str, ...] = (
    "jday", "mon", "day", "yr", "unit", "gis_id", "name",
    "flo", "dep_wt", "stor", "rchrg", "seep", "revap",
    "no3_st", "minp", "orgn", "orgp",
    "no3_rchg", "no3_loss", "no3_lat", "no3_seep",
    "flo_cha", "flo_res", "flo_ls",
)  # fmt: skip
"""``aqu_hdr`` (``aquifer_module.f90``), written at every time step.

``aquifer_day`` / ``aquifer_mon`` use the same header and row layout
(``header_aquifer.f90``, ``aquifer_output.f90``), so the series reader
shares this table. Upstream labels components 9 and 10 of
``aquifer_dynamic`` (``cbn``, ``orgn``) as ``orgn`` / ``orgp``
(``aquifer_module.f90`` M L46-47 vs L122-123, same at 61.0.1 and
61.0.2.61): the column named ``orgn`` holds organic carbon and ``orgp``
organic N. The names are kept as SWAT+ writes them.
"""


def parse_aquifer_aa(path: Path) -> pd.DataFrame:
    """Parse ``aquifer_aa.txt`` into a DataFrame."""
    return read_aa_output(path, columns=COLUMNS)
