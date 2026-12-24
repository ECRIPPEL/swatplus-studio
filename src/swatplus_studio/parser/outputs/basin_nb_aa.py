"""Parser for ``basin_nb_aa.txt`` — basin-scale annual-average nutrient balance.

Grazing / fertilizer / fixation / denitrification / mineralization fluxes
across the nitrogen and phosphorus cycles, atmospheric deposition,
plant uptake, and groundwater-to-soil contributions. ``_CORE_HEADER``
mirrors the Fortran physical fields in ``output_landscape_module.f90``.
The header reuses the HRU ``nb_hdr``, so rev.61.0.2+ binaries end it
with ``plant_cov`` / ``mgt_ops``, but basin rows stop at ``gwsoilp``:
those two columns come through as ``None``.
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


def parse_basin_nb_aa(path: Path) -> pd.DataFrame:
    """Parse ``basin_nb_aa.txt`` into a DataFrame."""
    return read_aa_output(
        path,
        columns=_CORE_HEADER,
        optional_columns=("plant_cov", "mgt_ops"),
        basin_scope=True,
    )
