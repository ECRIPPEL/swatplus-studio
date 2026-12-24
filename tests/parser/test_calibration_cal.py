"""Tests for the ``calibration.cal`` parser and its ``file.cio`` registration."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from swatplus_studio.diagnostics.drift import DriftRecord, DriftRegistry
from swatplus_studio.parser._base import DECLARED_COUNT_COLUMN, ParseError
from swatplus_studio.parser.inputs.calibration_cal import (
    CalibrationCal,
    CalibrationCondition,
    expand_elements,
    parse_calibration_cal,
)
from swatplus_studio.parser.txtinout import TxtInOutProject

# Header as the SWAT+ Toolbox writes it; SWAT+ skips it as a label.
_HEADER = "cal_parm  chg_typ  chg_val  conds  soil_lyr1  soil_lyr2  yr1  yr2  day1  day2  obj_tot\n"


def _text(count: int, body: str) -> str:
    return f"calibration.cal: test\n{count}\n{_HEADER}{body}"


def _parse(tmp_path: Path, text: str) -> tuple[CalibrationCal, list[DriftRecord]]:
    path = tmp_path / "calibration.cal"
    path.write_text(text, encoding="utf-8")
    with DriftRegistry() as reg:
        parsed = parse_calibration_cal(path)
    return parsed, list(reg.all())


def test_reads_changes(tmp_path: Path) -> None:
    parsed, drifts = _parse(
        tmp_path,
        _text(
            2,
            "cn2      pctchg  -10.96121  0  0  0  0  0  0  0  0\n"
            "esco     absval    0.19664  0  0  0  0  0  0  0  0\n",
        ),
    )
    assert parsed.title == "calibration.cal: test"
    assert [r.name for r in parsed.rows] == ["cn2", "esco"]
    esco = parsed.by_name("esco")
    assert esco is not None
    assert (esco.chg_typ, esco.val, esco.obj_tot) == ("absval", 0.19664, 0)
    assert esco.objects == () and esco.elements == () and esco.conditions == ()
    assert drifts == []


def test_zero_changes(tmp_path: Path) -> None:
    parsed, drifts = _parse(tmp_path, _text(0, ""))
    assert parsed.rows == ()
    assert drifts == []


def test_object_list_follows_obj_tot(tmp_path: Path) -> None:
    parsed, drifts = _parse(
        tmp_path,
        _text(2, "cn2 pctchg -5 0 0 0 0 0 0 0 3  1 -5 18\nawc relchg 0.1 0 1 2 0 0 0 0 1  7\n"),
    )
    cn2, awc = parsed.rows
    assert cn2.objects == (1, -5, 18)
    assert cn2.elements == (1, 2, 3, 4, 5, 18)  # the example in calibration_data_module.f90
    assert (awc.lyr1, awc.lyr2, awc.elements) == (1, 2, (7,))
    assert drifts == []


def test_conditions_follow_the_change(tmp_path: Path) -> None:
    parsed, drifts = _parse(
        tmp_path,
        _text(
            3,
            "cn2 pctchg -5 2 0 0 0 0 0 0 0\n"
            "hsg      =  0  B\n"
            "landuse  =  0  frsd\n"
            "k pctchg 10 1 0 0 0 0 0 0 2 4 9\n"
            "range  res_pvol  10.0  250.5\n"
            "esco absval 0.5 0 0 0 0 0 0 0 0\n",
        ),
    )
    cn2, k, esco = parsed.rows
    assert cn2.conditions == (
        CalibrationCondition(var="hsg", alt="=", targ=0.0, targc="B"),
        CalibrationCondition(var="landuse", alt="=", targ=0.0, targc="frsd"),
    )
    assert (cn2.val1, cn2.val2) == (0.0, 0.0)
    # A range line names the variable; its bounds are kept on the change.
    assert k.objects == (4, 9)
    assert k.conditions == (CalibrationCondition(var="res_pvol", is_range=True),)
    assert (k.val1, k.val2) == (10.0, 250.5)
    assert esco.conditions == ()
    assert drifts == []


def test_last_range_bounds_hold(tmp_path: Path) -> None:
    parsed, _ = _parse(
        tmp_path,
        _text(1, "k pctchg 10 2 0 0 0 0 0 0 0\nrange res_pvol 1 2\nrange res_pvol 3 4\n"),
    )
    assert (parsed.rows[0].val1, parsed.rows[0].val2) == (3.0, 4.0)


def test_negative_counts_read_nothing(tmp_path: Path) -> None:
    # SWAT+ reads objects and conditions only for counts above 0.
    parsed, drifts = _parse(tmp_path, _text(1, "cn2 pctchg -5 -1 0 0 0 0 0 0 -2\n"))
    assert parsed.rows[0].conditions == () and parsed.rows[0].objects == ()
    assert drifts == []


def test_unknown_chg_typ_is_drift(tmp_path: Path) -> None:
    parsed, drifts = _parse(tmp_path, _text(1, "cn2 PCTCHG -5 0 0 0 0 0 0 0 0\n"))
    assert parsed.rows[0].chg_typ == "PCTCHG"
    assert [(d.column, d.observed, d.category) for d in drifts] == [
        ("chg_typ", "'PCTCHG' for cn2 (line 4)", "user_invalid"),
    ]
    assert "chg_par.f90" in drifts[0].source_ref


def test_extra_values_are_one_drift(tmp_path: Path) -> None:
    # SWAT+'s own refdata (Osu_1hru) carries a twelfth value on every line.
    parsed, drifts = _parse(
        tmp_path,
        _text(
            2,
            "cn2 pctchg 7.714 0 0 0 0 0 0 0 0 0\n"
            "k pctchg 10 1 0 0 0 0 0 0 1 4 99\n"
            "hsg = 0 B extra\n",
        ),
    )
    assert parsed.rows[1].objects == (4,)
    assert [(d.column, d.observed) for d in drifts] == [
        ("<extra values>", "3 line(s) with values after the ones SWAT+ reads, from line 4"),
    ]


def test_lines_after_declared_changes_are_drift(tmp_path: Path) -> None:
    parsed, drifts = _parse(
        tmp_path,
        _text(1, "cn2 pctchg -5 0 0 0 0 0 0 0 0\nesco absval 0.5 0 0 0 0 0 0 0 0\n"),
    )
    assert [r.name for r in parsed.rows] == ["cn2"]
    assert [d.column for d in drifts] == [DECLARED_COUNT_COLUMN]


@pytest.mark.parametrize(
    ("body", "line_no", "reason"),
    [
        ("cn2 pctchg -5 0 0 0 0 0 0 0\n", 4, "expected 11 values"),
        ("cn2 pctchg x 0 0 0 0 0 0 0 0\n", 4, "'val'"),
        ("cn2 pctchg -5 0 0.5 0 0 0 0 0 0\n", 4, "'lyr1'"),
        ("cn2 pctchg -5 0 0 0 0 0 0 0 3 1 -5\n", 4, "obj_tot=3"),
        ("cn2 pctchg -5 0 0 0 0 0 0 0 2 1 a\n", 4, r"'objects\[1\]'"),
        ("cn2 pctchg -5 2 0 0 0 0 0 0 0\nhsg = 0 B\n", 4, "file ends after 1"),
        ("cn2 pctchg -5 1 0 0 0 0 0 0 0\nhsg = B\n", 5, "var alt targ targc"),
        ("cn2 pctchg -5 1 0 0 0 0 0 0 0\nhsg = x B\n", 5, "'targ'"),
        ("cn2 pctchg -5 1 0 0 0 0 0 0 0\nrange res_pvol 10\n", 5, "range var val1 val2"),
    ],
)
def test_unreadable_change_raises(tmp_path: Path, body: str, line_no: int, reason: str) -> None:
    with pytest.raises(ParseError, match=reason) as excinfo:
        _parse(tmp_path, _text(1, body))
    assert excinfo.value.line_no == line_no


def test_fewer_changes_than_declared_raises(tmp_path: Path) -> None:
    with pytest.raises(ParseError, match="declared 2 changes, but the file ends after 1"):
        _parse(tmp_path, _text(2, "cn2 pctchg -5 0 0 0 0 0 0 0 0\n"))


@pytest.mark.parametrize(
    ("numbers", "elements"),
    [
        ((), ()),
        ((4,), (4,)),
        ((3, 7, 9), (3, 7, 9)),
        ((2, -4), (2, 3, 4)),
        ((2, -4, 8, -9), (2, 3, 4, 8, 9)),
        # define_unit_elements.f90 quirks: a lone number is kept as written, a
        # last negative number that closes no pair ranges from the one before,
        # and a range that runs downwards is empty.
        ((-5,), (-5,)),
        ((1, -2, -4), (1, 2, -2, -1, 0, 1, 2, 3, 4)),
        ((1, 3, -2), (1,)),
        ((7, -6), ()),
    ],
)
def test_expand_elements_matches_fortran(
    numbers: tuple[int, ...], elements: tuple[int, ...]
) -> None:
    assert expand_elements(numbers) == elements


def _stage(tmp_path: Path, minimal_project: Path) -> Path:
    staging = tmp_path / "staging"
    shutil.copytree(minimal_project, staging)
    return staging


def _set_chg_slot_2(folder: Path, value: str) -> None:
    cio = folder / "file.cio"
    lines = cio.read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(lines):
        tokens = line.split()
        if i > 0 and tokens and tokens[0] == "chg":
            tokens[2] = value
            lines[i] = "  ".join(tokens)
            break
    cio.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_project_reads_calibration_cal(tmp_path: Path, minimal_project: Path) -> None:
    folder = _stage(tmp_path, minimal_project)
    (folder / "calibration.cal").write_text(
        _text(1, "cn2 pctchg -5 0 0 0 0 0 0 0 0\n"), encoding="utf-8"
    )
    _set_chg_slot_2(folder, "calibration.cal")
    project = TxtInOutProject.read(folder)
    assert project.calibration_cal is not None
    assert project.calibration_cal.by_name("cn2") is not None
    assert project.cal_parms_cal is not None


def test_project_null_slot_leaves_calibration_cal_unread(
    tmp_path: Path, minimal_project: Path
) -> None:
    folder = _stage(tmp_path, minimal_project)
    (folder / "calibration.cal").write_text(
        _text(1, "cn2 pctchg -5 0 0 0 0 0 0 0 0\n"), encoding="utf-8"
    )
    project = TxtInOutProject.read(folder)  # the fixture's file.cio has null in the slot
    assert project.calibration_cal is None
    assert project.ignored_files == ("calibration.cal",)


def test_project_absent_calibration_cal_is_none(tmp_path: Path, minimal_project: Path) -> None:
    folder = _stage(tmp_path, minimal_project)
    _set_chg_slot_2(folder, "calibration.cal")
    project = TxtInOutProject.read(folder)
    assert project.calibration_cal is None
    assert project.ignored_files == ()
