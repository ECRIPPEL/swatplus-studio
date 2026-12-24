"""Parser for ``basin_wb_aa.txt`` — basin-scale annual-average water balance.

One data row per basin (usually one). ``_CORE_HEADER`` mirrors the 42
fields of the Fortran ``output_waterbal`` type (see
https://github.com/swat-model/swatplus/blob/main/src/output_landscape_module.f90)
plus the 7 metadata columns every SWAT+ output file leads with. The
header reuses the HRU ``wb_hdr``, so rev.61.0.2+ binaries end it with
``plant_cov`` / ``mgt_ops`` (rev.61.0.1 stops at ``wet_stor``), but the
basin row carries no values for them: they come through as ``None``.
After the physical fields ``basin_output.f90`` writes ``cal_sim`` (a
free-text label, ``"Original Simulation"`` unless soft calibration is
running) and ``cal_adj`` (one number); the shared reader strips that
block when it detects it.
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


def parse_basin_wb_aa(path: Path) -> pd.DataFrame:
    """Parse ``basin_wb_aa.txt`` into a DataFrame."""
    return read_aa_output(
        path,
        columns=_CORE_HEADER,
        optional_columns=("plant_cov", "mgt_ops"),
        basin_scope=True,
        scenario_tail=True,
    )
