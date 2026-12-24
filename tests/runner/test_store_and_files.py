"""Tests for the batch store, the ``calibration.cal`` writer and the worker copies."""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pandas as pd
import pytest

from swatplus_studio.parser.inputs.cal_parms_cal import parse_cal_parms_cal
from swatplus_studio.runner import (
    BatchMismatchError,
    Parameter,
    ParameterChange,
    RunStore,
    calibration_cal_text,
    changes_for,
    check_changes,
    is_input_file,
    is_output_file,
    prepare_worker,
)
from swatplus_studio.runner.sampling import rounded

FIXTURE = Path(__file__).parents[1] / "fixtures" / "txtinout_minimal"


def _record(
    store: RunStore, status: str, message: str | None, outputs: dict[str, pd.DataFrame]
) -> None:
    store.record(
        1,
        status=status,
        worker="w01",
        started="2026-11-03T10:00:00",
        seconds=1.5,
        message=message,
        outputs=outputs,
    )


def test_store_records_runs_and_checks_a_resumed_batch(tmp_path: Path) -> None:
    store = RunStore(tmp_path / "runs.sqlite")
    sets = [{"cn2": -5.0}, {"cn2": 5.0}]
    store.initialize({"project": "x"}, sets)
    store.initialize({"project": "x"}, sets)  # same batch: no change
    assert store.pending() == [1, 2]
    frame = pd.DataFrame({"date": ["2001-01-01", "2001-01-02"], "cha033": [1.0, 2.0]})
    _record(store, "failed", "exit code 3", {})
    _record(store, "ok", None, {"flow": frame})
    _record(store, "ok", None, {"flow": frame})
    assert store.pending() == [2]
    assert len(store.load("flow")) == 2  # a rerun replaces the run's rows
    assert store.load("flow", runs=[2]).empty
    runs = store.runs()
    assert list(runs["cn2"]) == [-5.0, 5.0]
    assert list(runs["status"]) == ["ok", "pending"]
    with pytest.raises(BatchMismatchError, match="project"):
        store.initialize({"project": "y"}, sets)
    with pytest.raises(BatchMismatchError, match="other parameter sets"):
        store.initialize({"project": "x"}, [{"cn2": 0.0}])
    with pytest.raises(KeyError):
        store.load("nothing")
    with pytest.raises(ValueError):
        store.load("bad name")


def test_store_keeps_one_column_per_parameter(tmp_path: Path) -> None:
    path = tmp_path / "runs.sqlite"
    store = RunStore(path)
    store.initialize(
        {"project": "x"}, [{"cn2": -5.0, "alpha_bf": 0.1}, {"cn2": 5.0, "alpha_bf": 0.2}]
    )
    with sqlite3.connect(path) as con:
        columns = [row[1] for row in con.execute("PRAGMA table_info(runs)")]
        values = con.execute("SELECT alpha_bf, cn2 FROM runs ORDER BY run_id").fetchall()
    assert columns == [
        "run_id",
        "status",
        "worker",
        "started",
        "seconds",
        "message",
        "alpha_bf",
        "cn2",
    ]
    assert values == [(0.1, -5.0), (0.2, 5.0)]
    assert list(store.runs().columns[-2:]) == ["alpha_bf", "cn2"]
    assert store.definition() == {"project": "x"}
    with pytest.raises(ValueError, match="cannot be columns"):
        RunStore(tmp_path / "other.sqlite").initialize({}, [{"Status": 1.0}])


def test_a_store_with_the_parameters_as_json_still_resumes(tmp_path: Path) -> None:
    path = tmp_path / "runs.sqlite"
    with sqlite3.connect(path) as con:  # the layout of the stores written before
        con.execute("CREATE TABLE batch (key TEXT PRIMARY KEY, value TEXT)")
        con.execute(
            "CREATE TABLE runs (run_id INTEGER PRIMARY KEY, parameters TEXT,"
            " status TEXT, worker TEXT, started TEXT, seconds REAL, message TEXT)"
        )
        con.execute("INSERT INTO batch VALUES ('project', '\"x\"')")
        con.execute(
            """INSERT INTO runs (run_id, parameters, status) VALUES (1, '{"cn2": -5.123456789}', 'ok')"""
        )
    store = RunStore(path)
    store.initialize({"project": "x"}, [{"cn2": -5.123456789}])  # no error: the same batch
    runs = store.runs()
    assert list(runs.columns) == [
        "run_id",
        "status",
        "worker",
        "started",
        "seconds",
        "message",
        "cn2",
    ]
    assert runs["cn2"].tolist() == [-5.123456789]
    with pytest.raises(BatchMismatchError, match="other parameter sets"):
        store.initialize({"project": "x"}, [{"cn2": -5.12346}])


def test_parameter_values_are_rounded_to_five_decimals() -> None:
    sets = rounded([{"cn2": -11.661959543748068, "alpha": -0.0000012, "esco": 0.98219189948}])
    assert sets == [{"cn2": -11.66196, "alpha": 0.0, "esco": 0.98219}]
    assert str(sets[0]["alpha"]) == "0.0"  # not -0.0
    assert rounded([{"cn2": 1.23456789}], None) == [{"cn2": 1.23456789}]


def test_calibration_cal_layout() -> None:
    text = calibration_cal_text(
        [ParameterChange(name="cn2", change="pctchg", value=-12.5)], title="calibration.cal: test"
    )
    lines = text.splitlines()
    assert lines[:2] == ["calibration.cal: test", "1"]
    assert lines[2].split()[:3] == ["NAME", "CHG_TYP", "VAL"]
    assert lines[3].split() == ["cn2", "pctchg", "-12.5", "0", "0", "0", "0", "0", "0", "0", "0"]


def test_changes_are_checked_against_cal_parms() -> None:
    cal_parms = parse_cal_parms_cal(FIXTURE / "cal_parms.cal")
    parameters = [Parameter(name="cn2", change="absval"), Parameter(name="esco", change="absval")]
    check_changes(changes_for(parameters, {"cn2": 70.0, "esco": 0.5}), cal_parms)
    with pytest.raises(ValueError, match=r"cn2 = 20 is outside"):
        check_changes(changes_for(parameters, {"cn2": 20.0, "esco": 0.5}), cal_parms)
    with pytest.raises(ValueError, match="more than once"):
        check_changes(changes_for(parameters * 2, {"cn2": 70.0, "esco": 0.5}), None)
    with pytest.raises(ValueError, match=r"missing \['esco'\], extra \['epco'\]"):
        changes_for(parameters, {"cn2": 70.0, "epco": 0.5})


def test_prepare_worker_copies_inputs_only(tmp_path: Path) -> None:
    source = Path(shutil.copytree(FIXTURE, tmp_path / "TxtInOut"))
    (source / "sub").mkdir()
    (source / "backup.rar").write_bytes(b"x")
    (source / "fort.7777").write_text("x")
    setup = prepare_worker(source, tmp_path / "w01")
    names = {p.name for p in setup.path.iterdir()}
    assert "hru-data.hru" in names
    assert "basin_wb_aa.txt" not in names
    assert "sub" not in names
    assert "backup.rar" not in names
    assert "fort.7777" not in names
    assert setup.linked == 0
    assert (
        setup.copied
        == len([p for p in source.iterdir() if p.is_file() and is_input_file(p.name)]) - 1
    )
    chg = next(
        line.split()
        for line in (setup.path / "file.cio").read_text().splitlines()
        if line.startswith("chg")
    )
    assert chg[2] == "calibration.cal"
    assert is_output_file("channel_sd_day.txt")
    assert is_output_file("mgt_out.txt")
    assert not is_output_file("plants.plt")
