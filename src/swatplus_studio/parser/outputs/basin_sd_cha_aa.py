"""Parser for ``basin_sd_cha_aa.txt``: the basin's channels, average annual.

One row: the degrading channels of the basin added up, with the storage,
inflow and outflow blocks of ``channel_sd_aa`` (water, sediment,
nutrients). Its header is the ``channel_sd`` header without the trailing
``water_temp`` column, so the reader shares that table and takes
``water_temp`` as optional.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from swatplus_studio.parser.outputs._base import read_aa_output
from swatplus_studio.parser.outputs.channel_sd_aa import COLUMNS as CHANNEL_SD_COLUMNS

COLUMNS: tuple[str, ...] = tuple(c for c in CHANNEL_SD_COLUMNS if c != "water_temp")


def parse_basin_sd_cha_aa(path: Path) -> pd.DataFrame:
    """Parse ``basin_sd_cha_aa.txt`` into a DataFrame."""
    return read_aa_output(path, columns=COLUMNS, optional_columns=("water_temp",))
