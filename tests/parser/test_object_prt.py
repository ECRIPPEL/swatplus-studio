"""Tests for the ``object.prt`` parser and its ``file.cio`` registration."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from swatplus_studio.diagnostics.drift import DriftRecord, DriftRegistry
from swatplus_studio.parser._base import ParseError
from swatplus_studio.parser.inputs.object_prt import ObjectPrt, ObjectPrtRow, parse_object_prt
from swatplus_studio.parser.txtinout import TxtInOutProject

_HEAD = "object.prt: test\nNUMB  OBTYP  OBTYPNO  HYDTYP  FILENAME\n"


def _parse(tmp_path: Path, rows: str, head: str = _HEAD) -> tuple[ObjectPrt, list[DriftRecord]]:
    path = tmp_path / "object.prt"
    path.write_text(head + rows, encoding="utf-8")
    with DriftRegistry() as reg:
        parsed = parse_object_prt(path)
    return parsed, list(reg.all())


def test_reads_rows(tmp_path: Path) -> None:
    parsed, drifts = _parse(
        tmp_path,
        "   1  sdc      33  tot  cha033_obj.txt\n\n   2  hru       0  sol_water  hru_sw.txt\n",
    )
    assert parsed.title == "object.prt: test"
    assert parsed.rows == (
        ObjectPrtRow(numb=1, obtyp="sdc", obtypno=33, hydtyp="tot", filename="cha033_obj.txt"),
        ObjectPrtRow(numb=2, obtyp="hru", obtypno=0, hydtyp="sol_water", filename="hru_sw.txt"),
    )
    assert drifts == []


def test_header_is_a_label(tmp_path: Path) -> None:
    # SWAT+ skips the header, so the I/O-docs column names read the same.
    parsed, drifts = _parse(
        tmp_path,
        "1 cha 4 sur cha4.txt\n",
        head="title\nid obj_typ obj_typ_no hyd_typ filename\n",
    )
    assert parsed.rows[0].obtyp == "cha"
    assert drifts == []


def test_no_rows(tmp_path: Path) -> None:
    parsed, drifts = _parse(tmp_path, "")
    assert parsed.rows == ()
    assert drifts == []


def test_unknown_obtyp_and_hydtyp_are_drift(tmp_path: Path) -> None:
    # Fortran compares case-sensitively: ``TOT`` is not ``tot``.
    parsed, drifts = _parse(tmp_path, "1 chan 3 tot a.txt\n2 sdc 3 TOT b.txt\n")
    assert len(parsed.rows) == 2
    assert [(d.column, d.observed) for d in drifts] == [
        ("obtyp", "'chan' (line 3)"),
        ("hydtyp", "'TOT' (line 4)"),
    ]
    assert {d.category for d in drifts} == {"user_invalid"}
    assert "object_read_output.f90" in drifts[0].source_ref


def test_numb_out_of_sequence_is_drift(tmp_path: Path) -> None:
    parsed, drifts = _parse(tmp_path, "2 sdc 1 tot a.txt\n1 sdc 2 tot b.txt\n3 sdc 3 tot c.txt\n")
    assert [r.numb for r in parsed.rows] == [2, 1, 3]
    assert [(d.column, d.observed) for d in drifts] == [
        ("numb", "numb 2 on row 1 (line 3)"),
        ("numb", "numb 1 on row 2 (line 4)"),
    ]


def test_long_filename_is_drift(tmp_path: Path) -> None:
    name = "a_very_long_output_name_for_cha.txt"
    parsed, drifts = _parse(tmp_path, f"1 sdc 1 tot {name}\n")
    assert parsed.rows[0].filename == name
    assert [d.column for d in drifts] == ["filename"]
    assert repr(name[:26]) in drifts[0].expected_by_fortran


def test_extra_values_are_one_drift(tmp_path: Path) -> None:
    # A file name with a space: SWAT+ reads ``my`` and ignores ``flow.txt``.
    parsed, drifts = _parse(tmp_path, "1 sdc 1 tot my flow.txt\n2 sdc 2 tot b.txt x\n")
    assert parsed.rows[0].filename == "my"
    assert [(d.column, d.observed) for d in drifts] == [
        ("<extra values>", "2 line(s) with values after filename, from line 3"),
    ]


@pytest.mark.parametrize(
    ("row", "reason"),
    [
        ("1 sdc 33 tot\n", "expected 5 values"),
        ("1 sdc x tot a.txt\n", "'obtypno'"),
        ("one sdc 1 tot a.txt\n", "'numb'"),
    ],
)
def test_unreadable_row_raises(tmp_path: Path, row: str, reason: str) -> None:
    with pytest.raises(ParseError, match=reason) as excinfo:
        _parse(tmp_path, "1 sdc 1 tot ok.txt\n" + row)
    assert excinfo.value.line_no == 4


def _stage(tmp_path: Path, minimal_project: Path) -> Path:
    staging = tmp_path / "staging"
    shutil.copytree(minimal_project, staging)
    return staging


def _set_simulation_slot_3(folder: Path, value: str) -> None:
    cio = folder / "file.cio"
    lines = cio.read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(lines):
        tokens = line.split()
        if i > 0 and tokens and tokens[0] == "simulation":
            tokens[3] = value
            lines[i] = "  ".join(tokens)
            break
    cio.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_project_reads_object_prt_named_in_file_cio(tmp_path: Path, minimal_project: Path) -> None:
    folder = _stage(tmp_path, minimal_project)
    (folder / "gauges.prt").write_text(_HEAD + "1 sdc 1 tot cha001_obj.txt\n", encoding="utf-8")
    _set_simulation_slot_3(folder, "gauges.prt")
    project = TxtInOutProject.read(folder)
    assert project.object_prt is not None
    assert project.object_prt.rows[0].filename == "cha001_obj.txt"


def test_project_null_slot_leaves_object_prt_unread(tmp_path: Path, minimal_project: Path) -> None:
    folder = _stage(tmp_path, minimal_project)
    (folder / "object.prt").write_text(_HEAD + "1 sdc 1 tot cha001_obj.txt\n", encoding="utf-8")
    project = TxtInOutProject.read(folder)  # the fixture's file.cio has null in the slot
    assert project.object_prt is None
    assert project.ignored_files == ("object.prt",)
