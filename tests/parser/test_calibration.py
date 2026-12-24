"""Tests for the calibration / change parsers.

Covers the master calibratable-parameter registry (``cal_parms.cal``)
and the five soft-calibration control files (``codes.sft``,
``wb_parms.sft``, ``water_balance.sft``, ``plant_gro.sft``,
``plant_parms.sft``).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from swatplus_studio.diagnostics.drift import DriftRegistry
from swatplus_studio.parser._base import ParseError
from swatplus_studio.parser.inputs.cal_parms_cal import parse_cal_parms_cal
from swatplus_studio.parser.inputs.codes_sft import parse_codes_sft
from swatplus_studio.parser.inputs.plant_gro_sft import parse_plant_gro_sft
from swatplus_studio.parser.inputs.plant_parms_sft import parse_plant_parms_sft
from swatplus_studio.parser.inputs.water_balance_sft import parse_water_balance_sft
from swatplus_studio.parser.inputs.wb_parms_sft import parse_wb_parms_sft

# --- cal_parms.cal -------------------------------------------------------


def test_parse_cal_parms_cal(minimal_project: Path) -> None:
    c = parse_cal_parms_cal(minimal_project / "cal_parms.cal")
    assert len(c.rows) == 3
    cn2 = c.by_name("cn2")
    assert cn2 is not None
    assert cn2.obj_typ == "hru"
    assert cn2.abs_min == pytest.approx(35.0)
    assert cn2.abs_max == pytest.approx(95.0)
    assert cn2.units is None
    alpha = c.by_name("alpha")
    assert alpha is not None
    assert alpha.units == "days"


def test_parse_cal_parms_cal_uru(uru_project: Path) -> None:
    c = parse_cal_parms_cal(uru_project / "cal_parms.cal")
    # URU ships 221 registry entries.
    assert len(c.rows) > 100
    # cn2 is the canonical runoff curve number parameter; must be present.
    assert c.by_name("cn2") is not None


def test_cal_parms_cal_count_mismatch_raises(tmp_path: Path) -> None:
    p = tmp_path / "cal_parms.cal"
    p.write_text(
        "cal_parms.cal: synthetic\n5\nname obj_typ abs_min abs_max units\ncn2 hru 35.0 95.0 null\n"
    )
    with pytest.raises(ParseError, match="declared 5 rows"):
        parse_cal_parms_cal(p)


def test_cal_parms_cal_token_count_mismatch_raises(tmp_path: Path) -> None:
    p = tmp_path / "cal_parms.cal"
    p.write_text("cal_parms.cal: synthetic\n1\nname obj_typ abs_min abs_max units\ncn2 hru 35.0\n")
    with pytest.raises(ParseError, match="expected 5 tokens"):
        parse_cal_parms_cal(p)


def test_cal_parms_cal_splits_limits_written_without_a_blank(tmp_path: Path) -> None:
    # abs_max fills its whole field, so no blank is left before it.
    p = tmp_path / "cal_parms.cal"
    p.write_text(
        "cal_parms.cal: synthetic\n2\nname obj_typ abs_min abs_max units\n"
        "pst_solub   pst       0.0000011000000.00000   mg/L\n"
        "shift       hru    -10.00000-5.00000          null\n"
    )
    with DriftRegistry() as registry:
        c = parse_cal_parms_cal(p)
    solub, shift = c.rows
    assert (solub.abs_min, solub.abs_max, solub.units) == (0.0, 11000000.0, "mg/L")
    assert (shift.abs_min, shift.abs_max, shift.units) == (-10.0, -5.0, None)
    drifts = registry.all()
    assert [d.observed for d in drifts] == [
        "pst_solub (line 4): 0.0000011000000.00000",
        "shift (line 5): -10.00000-5.00000",
    ]
    assert {(d.file, d.column, d.category) for d in drifts} == {
        ("cal_parms.cal", "abs_min abs_max", "tool_bug")
    }


@pytest.mark.parametrize("token", ["35.0", "0.0000011000000", "1.2.3.4", "1.00000x.00000"])
def test_cal_parms_cal_a_short_row_that_is_no_pair_still_raises(tmp_path: Path, token: str) -> None:
    p = tmp_path / "cal_parms.cal"
    p.write_text(
        f"cal_parms.cal: synthetic\n1\nname obj_typ abs_min abs_max units\ncn2 hru {token} null\n"
    )
    with pytest.raises(ParseError, match="expected 5 tokens"):
        parse_cal_parms_cal(p)


# --- codes.sft -----------------------------------------------------------


def test_parse_codes_sft(minimal_project: Path) -> None:
    c = parse_codes_sft(minimal_project / "codes.sft")
    assert c.hyd is True
    assert c.landscape is False
    assert c.plnt is False
    assert c.sed is False
    assert c.nut is True
    assert c.ch_sed is False
    assert c.ch_nut is False
    assert c.res is False


def test_parse_codes_sft_uru(uru_project: Path) -> None:
    c = parse_codes_sft(uru_project / "codes.sft")
    # URU is forward-sim only; all switches off.
    assert not any([c.hyd, c.landscape, c.plnt, c.sed, c.nut, c.ch_sed, c.ch_nut, c.res])


def test_codes_sft_bad_flag_raises(tmp_path: Path) -> None:
    p = tmp_path / "codes.sft"
    p.write_text(
        "codes.sft: synthetic\nhyd landscape plnt sed nut ch_sed ch_nut res\ny n n n y n n MAYBE\n"
    )
    with pytest.raises(ParseError, match="expected 'y' or 'n'"):
        parse_codes_sft(p)


# --- wb_parms.sft --------------------------------------------------------


def test_parse_wb_parms_sft(minimal_project: Path) -> None:
    w = parse_wb_parms_sft(minimal_project / "wb_parms.sft")
    assert len(w.rows) == 2
    cn2 = w.by_name("cn2")
    assert cn2 is not None
    assert cn2.chg_typ == "pctchg"
    assert cn2.neg == pytest.approx(-10.0)
    assert cn2.up == pytest.approx(95.0)


def test_parse_wb_parms_sft_uru(uru_project: Path) -> None:
    w = parse_wb_parms_sft(uru_project / "wb_parms.sft")
    assert len(w.rows) >= 1
    assert w.by_name("cn2") is not None


def test_wb_parms_sft_count_mismatch_raises(tmp_path: Path) -> None:
    p = tmp_path / "wb_parms.sft"
    p.write_text(
        "wb_parms.sft: synthetic\n3\nname chg_typ neg pos lo up\ncn2 pctchg -10.0 5.0 35.0 95.0\n"
    )
    with pytest.raises(ParseError, match="declared 3 rows"):
        parse_wb_parms_sft(p)


# --- water_balance.sft ---------------------------------------------------


def test_parse_water_balance_sft(minimal_project: Path) -> None:
    w = parse_water_balance_sft(minimal_project / "water_balance.sft")
    assert len(w.groups) == 1
    g = w.groups[0]
    assert g.name == "basin"
    assert len(g.targets) == 1
    t = g.targets[0]
    assert t.name == "basin"
    assert t.surq_rto == pytest.approx(18.1)
    assert t.perc_rto == pytest.approx(33.8)
    assert t.et_rto == pytest.approx(48.1)
    assert t.pet == pytest.approx(60.0)


def test_parse_water_balance_sft_uru(uru_project: Path) -> None:
    w = parse_water_balance_sft(uru_project / "water_balance.sft")
    assert len(w.groups) >= 1
    # URU ships one basin target row.
    assert any(len(g.targets) > 0 for g in w.groups)


# --- plant_gro.sft -------------------------------------------------------


def test_parse_plant_gro_sft(minimal_project: Path) -> None:
    p = parse_plant_gro_sft(minimal_project / "plant_gro.sft")
    assert len(p.groups) == 1
    g = p.groups[0]
    assert g.name == "basin"
    assert g.targets == ()


def test_parse_plant_gro_sft_uru(uru_project: Path) -> None:
    p = parse_plant_gro_sft(uru_project / "plant_gro.sft")
    assert len(p.groups) >= 1


# --- plant_parms.sft -----------------------------------------------------


def test_parse_plant_parms_sft(minimal_project: Path) -> None:
    p = parse_plant_parms_sft(minimal_project / "plant_parms.sft")
    assert len(p.groups) == 1
    g = p.groups[0]
    assert g.name == "basin"
    assert g.plants == 0
    assert g.parms == 0
    assert g.nspu == 0
    assert g.rows == ()


def test_parse_plant_parms_sft_uru(uru_project: Path) -> None:
    p = parse_plant_parms_sft(uru_project / "plant_parms.sft")
    assert len(p.groups) >= 1


# --- plant soft-calibration group layouts (pl_read_*_cal.f90) -------------

_PARMS_SUB = "  var  name  init  chg_typ  neg  pos  lo  up\n"
_GRO_SUB = "  name  yld  npp  lai_mx  wstress  astress  tstress\n"


def _write(tmp_path: Path, name: str, header: str, body: str, groups: int) -> Path:
    p = tmp_path / name
    p.write_text(f"{name}: synthetic\n{groups}\n{header}\n{body}", encoding="utf-8")
    return p


def test_plant_parms_sft_reads_plants_times_parms_rows(tmp_path: Path) -> None:
    rows = "".join(
        f"  {var}  {plant}  1.0  pctchg  -10  10  0  2\n"
        for plant in ("corn", "soyb")
        for var in ("lai_pot", "harv_idx")
    )
    p = _write(
        tmp_path,
        "plant_parms.sft",
        "name plants parms nspu",
        f"basin 0 0 0\n{_PARMS_SUB}crops 2 2 3 5 6 -9\n{_PARMS_SUB}{rows}",
        groups=2,
    )
    with DriftRegistry() as registry:
        f = parse_plant_parms_sft(p)
    empty, crops = f.groups
    assert empty.rows == ()
    assert (crops.plants, crops.parms, crops.nspu, crops.elements) == (2, 2, 3, (5, 6, -9))
    assert [(r.var, r.name) for r in crops.rows] == [
        ("lai_pot", "corn"),
        ("harv_idx", "corn"),
        ("lai_pot", "soyb"),
        ("harv_idx", "soyb"),
    ]
    # SWAT+ reads the sub-header after the empty basin group as the next group's line.
    (drift,) = registry.all()
    assert (drift.file, drift.column, drift.category) == (
        "plant_parms.sft",
        "<group layout>",
        "tool_bug",
    )
    assert drift.observed.startswith("group basin (line 4) has no plants")


def test_plant_parms_sft_short_of_plants_times_parms_rows_raises(tmp_path: Path) -> None:
    p = _write(
        tmp_path,
        "plant_parms.sft",
        "name plants parms nspu",
        f"crops 2 2 0\n{_PARMS_SUB}  lai_pot  corn  1.0  pctchg  -10  10  0  2\nbasin 0 0 0\n",
        groups=2,
    )
    with pytest.raises(
        ParseError, match=r"plants \* parms = 4 rows .* line 7 is not a row after 1"
    ):
        parse_plant_parms_sft(p)


def test_plant_gro_sft_reads_both_group_line_layouts(tmp_path: Path) -> None:
    target = "  corn  8.0  12.0  4.5  0.1  0.0  0.2\n"
    p = _write(
        tmp_path,
        "plant_gro.sft",
        "name num",
        f"two 1\n{_GRO_SUB}{target}three 1 0\n{_GRO_SUB}{target}empty 0\n{_GRO_SUB}",
        groups=3,
    )
    with DriftRegistry() as registry:
        f = parse_plant_gro_sft(p)
    two, three, empty = f.groups
    assert (two.nspu, len(two.targets)) == (None, 1)
    assert (three.nspu, three.targets[0].lai_mx) == (0, 4.5)
    assert (empty.nspu, empty.targets) == (None, ())
    # Only the two-value line with targets is read differently by SWAT+.
    (drift,) = registry.all()
    assert drift.observed == "group two (line 4) gives name and num only, with 1 targets"


def test_plant_sft_editor_defaults_record_no_drift(minimal_project: Path) -> None:
    with DriftRegistry() as registry:
        parse_plant_parms_sft(minimal_project / "plant_parms.sft")
        parse_plant_gro_sft(minimal_project / "plant_gro.sft")
    assert registry.all() == ()
