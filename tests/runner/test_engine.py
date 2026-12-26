"""Tests for :func:`swatplus_studio.runner.run_batch`, with a fake SWAT+ in Python."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from swatplus_studio.runner import (
    BatchAbortedError,
    BatchMismatchError,
    Parameter,
    RunResult,
    RunStore,
    next_batch_dir,
    read_object_flows,
    run_batch,
    trim_print_prt,
    write_object_prt,
)
from swatplus_studio.runner.engine import STDOUT_NAME, WORKERS_DIR

FIXTURE = Path(__file__).parents[1] / "fixtures" / "txtinout_minimal"
FAKE = [sys.executable, str(Path(__file__).with_name("fake_swatplus.py"))]
PARAMETERS = [Parameter(name="cn2", change="pctchg"), Parameter(name="esco", change="absval")]


def _configure(worker: Path) -> None:
    trim_print_prt(worker, {"basin_wb": ["avann"]})
    write_object_prt(worker, [1, 2])


def _extract(worker: Path) -> dict[str, pd.DataFrame]:
    return {"flow": read_object_flows(worker, [1, 2])}


@pytest.fixture
def project(tmp_path: Path) -> Path:
    return Path(shutil.copytree(FIXTURE, tmp_path / "TxtInOut"))


def _run(
    project: Path, batch: Path, cn2: list[float], *, workers: int = 2, **kwargs: Any
) -> RunStore:
    sets = [{"cn2": v, "esco": 0.9} for v in cn2]
    return run_batch(
        project,
        batch,
        PARAMETERS,
        sets,
        executable=kwargs.pop("executable", FAKE),
        configure=_configure,
        extract=_extract,
        workers=workers,
        **kwargs,
    )


def test_runs_every_set_and_keeps_the_gauge_flows(project: Path, tmp_path: Path) -> None:
    store = _run(project, tmp_path / "batch", [-10.0, 0.0, 5.0])
    runs = store.runs()
    assert list(runs["status"]) == ["ok", "ok", "ok"]
    assert list(runs["cn2"]) == [-10.0, 0.0, 5.0]
    flow = store.load("flow")
    assert flow["date"].min() == "2001-01-01"  # time.sim starts in 2000, print.prt skips 1 year
    assert len(flow) == 3 * 365
    by_run = flow.groupby("run_id")[["cha001", "cha002"]].mean()
    assert by_run.loc[1, "cha001"] == pytest.approx(0.0)
    assert by_run.loc[3, "cha002"] == pytest.approx(15.0)  # m3/day turned into m3/s
    workers = sorted(p.name for p in (tmp_path / "batch" / WORKERS_DIR).iterdir())
    assert workers == ["w01", "w02"]
    assert not (project / "swatplus_studio_v1").exists()


def test_the_worker_copies_skip_outputs_and_the_source_is_untouched(
    project: Path, tmp_path: Path
) -> None:
    before = {p.name: p.read_bytes() for p in project.iterdir()}
    _run(project, tmp_path / "batch", [0.0], workers=1)
    worker = tmp_path / "batch" / WORKERS_DIR / "w01"
    assert not (worker / "basin_wb_aa.txt").exists()
    assert (worker / STDOUT_NAME).read_text().strip().endswith("completed")
    assert {p.name: p.read_bytes() for p in project.iterdir()} == before


def test_failed_runs_are_recorded_and_run_again_on_resume(project: Path, tmp_path: Path) -> None:
    batch = tmp_path / "batch"
    store = _run(project, batch, [0.0, -50.0, 1.0])
    runs = store.runs().set_index("run_id")
    assert runs.loc[2, "status"] == "failed"
    assert "exit code 3" in runs.loc[2, "message"]
    assert "the simulation stopped" in runs.loc[2, "message"]
    assert store.pending() == [2]
    seen: list[RunResult] = []
    _run(project, batch, [0.0, -50.0, 1.0], progress=lambda r, ok, total: seen.append(r))
    assert [r.run_id for r in seen] == [2]


def test_a_hanging_run_times_out(project: Path, tmp_path: Path) -> None:
    store = _run(project, tmp_path / "batch", [-40.0, 0.0], timeout=5)
    runs = store.runs().set_index("run_id")
    assert runs.loc[1, "status"] == "timeout"
    assert runs.loc[2, "status"] == "ok"


def test_stops_after_failures_in_a_row(project: Path, tmp_path: Path) -> None:
    batch = tmp_path / "batch"
    with pytest.raises(BatchAbortedError, match="2 runs in a row"):
        _run(project, batch, [-50.0, -50.0, -50.0, 0.0], workers=1, stop_after_failures=2)
    statuses = RunStore(batch / "runs.sqlite").runs()["status"].tolist()
    assert statuses[:2] == ["failed", "failed"]
    assert statuses[3] == "pending"  # never started, or killed when the batch stopped


def test_a_resumed_batch_must_keep_its_definition(project: Path, tmp_path: Path) -> None:
    batch = tmp_path / "batch"
    _run(project, batch, [0.0])
    with pytest.raises(BatchMismatchError):
        _run(project, batch, [1.0])
    with pytest.raises(BatchMismatchError, match="settings"):
        _run(project, batch, [0.0], settings={"gauges": [1, 2]})
    (project / "hydrology.hyd").write_text("changed\n")
    with pytest.raises(BatchMismatchError, match="inputs"):
        _run(project, batch, [0.0])


def test_values_run_with_five_decimals(project: Path, tmp_path: Path) -> None:
    store = _run(project, tmp_path / "batch", [1.234567891], workers=1)
    assert store.runs()["cn2"].tolist() == [1.23457]
    assert store.definition()["decimals"] == 5
    cal = (tmp_path / "batch" / WORKERS_DIR / "w01" / "calibration.cal").read_text()
    assert "1.23457 " in cal and "1.2345679" not in cal


def test_a_batch_started_before_the_rounding_resumes_as_it_was(
    project: Path, tmp_path: Path
) -> None:
    batch = tmp_path / "batch"
    _run(project, batch, [1.234567891, 2.0], decimals=None)  # as a batch stored before
    store = _run(project, batch, [1.234567891, 2.0])  # resumes: no mismatch
    assert store.runs()["cn2"].tolist() == [1.234567891, 2.0]
    assert "decimals" not in store.definition()


def test_parameter_sets_are_checked_before_anything_runs(project: Path, tmp_path: Path) -> None:
    batch = tmp_path / "batch"
    with pytest.raises(ValueError, match=r"parameter set 2: esco = 5 is outside"):
        run_batch(
            project,
            batch,
            PARAMETERS,
            [{"cn2": 0.0, "esco": 0.5}, {"cn2": 0.0, "esco": 5.0}],
            executable=FAKE,
            extract=_extract,
        )
    with pytest.raises(ValueError, match=r"not in cal_parms.cal"):
        run_batch(
            project,
            batch,
            [Parameter(name="nope", change="absval")],
            [{"nope": 1.0}],
            executable=FAKE,
            extract=_extract,
        )
    assert not batch.exists()


def test_a_program_name_is_looked_up_on_path(project: Path, tmp_path: Path) -> None:
    python = Path(sys.executable)
    store = _run(project, tmp_path / "batch", [0.0], executable=[python.stem, *FAKE[1:]], workers=1)
    assert list(store.runs()["status"]) == ["ok"]
    with pytest.raises(FileNotFoundError, match="nor no-such-program on PATH"):
        _run(project, tmp_path / "other", [0.0], executable=["no-such-program"])


def test_next_batch_dir_counts_versions(tmp_path: Path) -> None:
    assert next_batch_dir(tmp_path, "ITER1") == tmp_path / "ITER1_v1"
    (tmp_path / "ITER1_v1").mkdir()
    (tmp_path / "ITER1_v3").mkdir()
    (tmp_path / "ITER10_v7").mkdir()
    assert next_batch_dir(tmp_path, "ITER1") == tmp_path / "ITER1_v4"
    with pytest.raises(ValueError):
        next_batch_dir(tmp_path, "../x")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows creation flags")
def test_batch_runs_open_no_window_on_windows() -> None:
    """SWAT+ is a console program: each run of a batch starts hidden, at low priority."""
    import subprocess

    from swatplus_studio.runner import engine

    flags = engine._creation_flags()
    assert flags & subprocess.CREATE_NO_WINDOW
    assert flags & subprocess.BELOW_NORMAL_PRIORITY_CLASS
