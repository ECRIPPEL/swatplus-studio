"""Tests for the worker output settings in :mod:`swatplus_ai.runner.prints`."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from swatplus_ai.parser.inputs.print_prt import parse_print_prt
from swatplus_ai.runner import (
    first_printed_year,
    read_object_flows,
    trim_print_prt,
    write_object_prt,
)

FIXTURE = Path(__file__).parents[1] / "fixtures" / "txtinout_minimal"


@pytest.fixture
def worker(tmp_path: Path) -> Path:
    return Path(shutil.copytree(FIXTURE, tmp_path / "w01"))


def test_trim_print_prt_keeps_only_what_is_asked(worker: Path) -> None:
    before = parse_print_prt(worker / "print.prt")
    trim_print_prt(worker, {"basin_wb": ["avann"], "channel": ["daily", "monthly"]})
    after = parse_print_prt(worker / "print.prt")
    flags = {o.name: (o.daily, o.monthly, o.yearly, o.avann) for o in after.objects}
    assert flags["basin_wb"] == (False, False, False, True)
    assert flags["channel"] == (True, True, False, False)
    assert flags["basin_nb"] == (False, False, False, False)
    assert [o.name for o in after.objects] == [o.name for o in before.objects]
    assert (after.nyskip, after.yrc_start, after.interval) == (
        before.nyskip,
        before.yrc_start,
        before.interval,
    )
    assert not after.csvout
    assert not after.mgtout
    assert after.dbout is False


def test_trim_print_prt_refuses_unknown_names(worker: Path) -> None:
    with pytest.raises(ValueError, match=r"no print.prt objects"):
        trim_print_prt(worker, {"basin_nope": ["avann"]})
    with pytest.raises(ValueError, match="unknown time steps"):
        trim_print_prt(worker, {"basin_wb": ["hourly"]})  # type: ignore[list-item]


def test_write_object_prt_and_file_cio(worker: Path) -> None:
    write_object_prt(worker, [33, 194])
    rows = (worker / "object.prt").read_text().splitlines()[2:]
    assert [r.split() for r in rows] == [
        ["1", "sdc", "33", "tot", "cha033_obj.txt"],
        ["2", "sdc", "194", "tot", "cha194_obj.txt"],
    ]
    simulation = next(
        line.split()
        for line in (worker / "file.cio").read_text().splitlines()
        if line.startswith("simulation")
    )
    assert simulation[3] == "object.prt"
    with pytest.raises(ValueError, match="distinct"):
        write_object_prt(worker, [33, 33])


def test_read_object_flows_in_m3_per_second(worker: Path) -> None:
    header = "        jday         mon         day          yr   name        type              flo            sed\n"
    rows = [
        (366, 12, 31, 2000, 8640.0),
        (1, 1, 1, 2001, 86400.0),
        (2, 1, 2, 2001, 172800.0),
    ]
    (worker / "cha033_obj.txt").write_text(
        header
        + "".join(
            f"{j:>12}{m:>12}{d:>12}{y:>12} chandeg cha033 {q:>20.4f}  4694.777\n"
            for j, m, d, y, q in rows
        )
    )
    assert first_printed_year(worker) == 2001  # time.sim 2000, nyskip 1
    flows = read_object_flows(worker, [33])
    assert list(flows.columns) == ["date", "cha033"]
    assert list(flows["date"]) == ["2001-01-01", "2001-01-02"]
    assert list(flows["cha033"]) == [1.0, 2.0]
    assert len(read_object_flows(worker, [33], first_year=2000)) == 3
