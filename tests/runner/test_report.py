"""Tests for :mod:`swatplus_studio.runner.report`."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pandas as pd
import pytest

from swatplus_studio.runner import (
    Parameter,
    RunStore,
    read_object_flows,
    run_batch,
    write_object_prt,
)
from swatplus_studio.runner.report import (
    batch_status,
    calibration_status,
    export_tables,
    failures,
    output_names,
)

FIXTURE = Path(__file__).parents[1] / "fixtures" / "txtinout_minimal"
FAKE = [sys.executable, str(Path(__file__).with_name("fake_swatplus.py"))]


def _batch(project: Path, folder: Path, cn2: list[float]) -> None:
    run_batch(
        project,
        folder,
        [Parameter(name="cn2", change="pctchg")],
        [{"cn2": v} for v in cn2],
        executable=FAKE,
        configure=lambda w: write_object_prt(w, [1]),
        extract=lambda w: {"flow": read_object_flows(w, [1])},
        workers=2,
        workers_dir=folder.parent.parent / "workers",
    )


@pytest.fixture
def root(tmp_path: Path) -> Path:
    project = Path(shutil.copytree(FIXTURE, tmp_path / "TxtInOut"))
    root = tmp_path / "calib_v1"
    _batch(project, root / "iteration1" / "morris", [0.0, 1.0, -50.0])
    _batch(project, root / "iteration1" / "runs", [0.0, 2.0])
    (root / "iteration1" / "morris" / "scores.csv").write_text("run_id\n")
    return root


def test_batch_status_and_failures(root: Path) -> None:
    status = batch_status(root / "iteration1" / "morris")
    assert (status.total, status.ok, status.failed, status.pending) == (3, 2, 1, 0)
    assert status.finished
    assert status.mean_seconds is not None
    assert status.hours_left(4) == 0
    bad = failures(root / "iteration1" / "morris")
    assert list(bad["run_id"]) == [3]
    assert "exit code 3" in bad.loc[0, "message"]
    with pytest.raises(FileNotFoundError):
        batch_status(root)


def test_calibration_status_lists_the_steps_in_order(root: Path) -> None:
    table = calibration_status(root)
    assert list(table["step"]) == ["iteration1/morris", "iteration1/runs"]
    assert list(table["finished"]) == [True, False]
    assert list(table["ok"]) == [2, 2]


def test_pending_runs_give_a_time_left(root: Path) -> None:
    folder = root / "iteration1" / "runs"
    RunStore(folder / "runs.sqlite")  # the batch exists; mark one run pending again
    import sqlite3

    with sqlite3.connect(folder / "runs.sqlite") as con:
        con.execute("UPDATE runs SET status = 'pending', seconds = NULL WHERE run_id = 2")
    status = batch_status(folder)
    assert status.pending == 1
    assert status.hours_left(1) == pytest.approx(status.mean_seconds / 3600)  # type: ignore[operator]


def test_export_tables(root: Path, tmp_path: Path) -> None:
    folder = root / "iteration1" / "runs"
    assert output_names(folder) == ["flow"]
    paths = export_tables(folder, tmp_path / "csv")
    assert [p.name for p in paths] == ["runs.csv", "flow.csv"]
    assert list(pd.read_csv(paths[0])["cn2"]) == [0.0, 2.0]
    assert len(pd.read_csv(paths[1])) == 2 * 365


def test_the_runs_command(root: Path, tmp_path: Path) -> None:
    from typer.testing import CliRunner

    from swatplus_studio.cli import app

    result = CliRunner().invoke(app, ["runs", str(root), "--workers", "2", "--failures"])
    assert result.exit_code == 0, result.output
    assert "iteration1/morris run 3 failed: exit code 3" in result.output
    out = tmp_path / "export"
    result = CliRunner().invoke(
        app, ["runs", str(root / "iteration1" / "runs"), "--export", str(out)]
    )
    assert result.exit_code == 0, result.output
    assert (out / "flow.csv").is_file()
    result = CliRunner().invoke(app, ["runs", str(tmp_path)])
    assert result.exit_code == 1
