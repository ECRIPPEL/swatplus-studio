"""``basin_wb_aa.txt`` row shapes as SWAT+ really writes them.

``basin_output.f90`` writes the annual-average basin water balance with
format 103 (``4i6,2x,2a,2x,a16,42f12.3,a,f17.3``): 7 identifiers, the 42
``bwb_a`` fields, then ``cal_sim`` (a 29-character label) and
``cal_adj``. The header is the HRU ``wb_hdr``: 49 names plus
``plant_cov`` / ``mgt_ops`` for rev.61.0.2+ binaries, 49 names for
rev.61.0.1. Measured on real runs:

* URU (Rev 2026.61.0.2.61): 51-column header, 52-token row ending
  ``... 0.290 Original Simulation 0.000``;
* IBICUI / IJUI (Rev 2024.61.0.1): 49-column header, 52-token row.

The rows below copy those shapes; ``plant_cov`` / ``mgt_ops`` carry no
basin value and must come through as ``None``.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from swatplus_studio.parser.outputs._base import OutputParseError
from swatplus_studio.parser.outputs.basin_wb_aa import parse_basin_wb_aa

_CORE_HEADER = (
    "jday mon day yr unit gis_id name "
    "precip snofall snomlt surq_gen latq wateryld perc "
    "et ecanopy eplant esoil surq_cont cn "
    "sw_init sw_final sw_ave sw_300 sno_init sno_final snopack "
    "pet qtile irr surq_runon latq_runon overbank "
    "surq_cha surq_res surq_ls latq_cha latq_res latq_ls "
    "gwsoilq satex satex_chan sw_change "
    "lagsurf laglatq lagsatex "
    "wet_evap wet_oflo wet_stor"
)
_HEADER_REV_61_0_2 = f"{_CORE_HEADER} plant_cov mgt_ops"
_UNIT_LINE = " ".join(["mm"] * 42)

# 42 physical values; wet_stor (the last one) is 0.290 as in URU.
_PHYSICALS = " ".join([f"{i}.000" for i in range(1, 42)] + ["0.290"])
_IDS = "  365    12    31  1989         1         1  com_barragens_ou"


def _write(tmp_path: Path, header: str, row: str) -> Path:
    p = tmp_path / "basin_wb_aa.txt"
    p.write_text(
        " com_barragens_outlet_em_i SWAT+ 2026-01-16 MODULAR Rev 2026.61.0.2.61\n"
        f"{header}\n{_UNIT_LINE}\n{row}\n"
    )
    return p


def test_rev_61_0_2_shape_strips_block_and_leaves_labels_empty(tmp_path: Path) -> None:
    """51-column header + 52-token row (URU)."""
    row = f"{_IDS} {_PHYSICALS} Original Simulation              0.000"
    df = parse_basin_wb_aa(_write(tmp_path, _HEADER_REV_61_0_2, row))

    assert len(df) == 1
    assert len(df.columns) == 51
    first = df.iloc[0]
    assert first["name"] == "com_barragens_ou"
    assert first["precip"] == pytest.approx(1.0)
    assert first["wet_stor"] == pytest.approx(0.290)
    assert first["plant_cov"] is None
    assert first["mgt_ops"] is None


def test_rev_61_0_1_shape_has_no_label_columns(tmp_path: Path) -> None:
    """49-column header + 52-token row (IBICUI / IJUI, Rev 2024.61.0.1)."""
    row = f"{_IDS} {_PHYSICALS} Original Simulation              0.000"
    df = parse_basin_wb_aa(_write(tmp_path, _CORE_HEADER, row))

    assert len(df.columns) == 49
    assert "plant_cov" not in df.columns
    assert df.iloc[0]["wet_stor"] == pytest.approx(0.290)


def test_soft_calibration_label_does_not_shift_values(tmp_path: Path) -> None:
    """``calsoft_hyd.f90`` sets ``cal_sim = " first esco adj "``: three words."""
    row = f"{_IDS} {_PHYSICALS} first esco adj              -0.125"
    df = parse_basin_wb_aa(_write(tmp_path, _HEADER_REV_61_0_2, row))

    first = df.iloc[0]
    assert first["wet_stor"] == pytest.approx(0.290)
    assert first["plant_cov"] is None
    assert first["mgt_ops"] is None


def test_row_without_block_still_parses(tmp_path: Path) -> None:
    """No block detected: the row is read as-is against the header."""
    row = f"{_IDS} {_PHYSICALS}"
    df = parse_basin_wb_aa(_write(tmp_path, _HEADER_REV_61_0_2, row))
    assert df.iloc[0]["wet_stor"] == pytest.approx(0.290)
    assert df.iloc[0]["plant_cov"] is None


def test_unreconcilable_row_raises_with_path_and_line(tmp_path: Path) -> None:
    """An extra physical value before the block cannot be placed: raise."""
    row = f"{_IDS} {_PHYSICALS} 9.999 Original Simulation 0.000"
    path = _write(tmp_path, _HEADER_REV_61_0_2, row)
    with pytest.raises(OutputParseError, match=r"row has 53 token\(s\); expected 51 or 49") as info:
        parse_basin_wb_aa(path)
    assert info.value.path == path
    assert info.value.line_no == 4


def test_real_uru_file(uru_project: Path) -> None:
    """The real URU row: wet_stor keeps its value, labels stay empty."""
    df = parse_basin_wb_aa(uru_project / "basin_wb_aa.txt")
    assert isinstance(df, pd.DataFrame)
    first = df.iloc[0]
    assert first["precip"] == pytest.approx(1770.560)
    assert first["wet_stor"] == pytest.approx(0.290)
    assert first["plant_cov"] is None
    assert first["mgt_ops"] is None
