"""The calibration job runs a chain of blocks, one after another, with one configuration."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

import pytest

import swatplus_studio.api.calibration_job as calibration_job
from swatplus_studio.api.calibration_job import CalibrationJob, JobStatus
from swatplus_studio.runner.engine import BatchCancelledError

CHAIN = ("iteration1/morris", "iteration1/runs", "iteration2/morris")


def _wait(job: CalibrationJob) -> JobStatus:
    for _ in range(500):
        if not job.running():
            return job.status()
        time.sleep(0.01)
    raise AssertionError("the job did not end")


def _fake(
    monkeypatch: pytest.MonkeyPatch, fail: str | None = None, stop: str | None = None
) -> list[tuple[str, Any]]:
    ran: list[tuple[str, Any]] = []

    def run(config: Any, *, root: Path, stop_after: str, cancel: threading.Event) -> None:
        ran.append((stop_after, config))
        if stop_after == fail:
            raise ValueError("iteration1: 1 of 50 runs accepted, too few to narrow the ranges")
        if stop_after == stop:
            raise BatchCancelledError("stopped")

    monkeypatch.setattr(calibration_job, "run_calibration", run)
    return ran


def test_the_blocks_run_in_order_with_one_config(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    ran = _fake(monkeypatch)
    ended: list[JobStatus] = []
    afters: list[str] = []
    config = object()
    job = CalibrationJob()
    assert job.start(config, tmp_path, CHAIN, on_end=ended.append, after=lambda: afters.append("x"))  # type: ignore[arg-type]
    status = _wait(job)
    assert [block for block, _ in ran] == list(CHAIN)
    assert all(used is config for _, used in ran)
    # Each block is kept as it ends; the post-processing runs once, after the last.
    assert [(s.block, s.state) for s in ended] == [(b, "done") for b in CHAIN]
    assert afters == ["x"]
    assert (status.state, status.block) == ("done", CHAIN[-1])


def test_a_failed_block_ends_the_chain(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    ran = _fake(monkeypatch, fail="iteration1/runs")
    ended: list[JobStatus] = []
    afters: list[str] = []
    job = CalibrationJob()
    job.start(object(), tmp_path, CHAIN, on_end=ended.append, after=lambda: afters.append("x"))  # type: ignore[arg-type]
    status = _wait(job)
    assert [block for block, _ in ran] == list(CHAIN[:2])
    assert (status.state, status.block) == ("failed", "iteration1/runs")
    assert status.error is not None and "too few to narrow" in status.error
    assert [(s.block, s.state) for s in ended] == [
        ("iteration1/morris", "done"),
        ("iteration1/runs", "failed"),
    ]
    assert afters == []


def test_a_stop_ends_the_chain(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    ran = _fake(monkeypatch, stop="iteration1/runs")
    job = CalibrationJob()
    job.start(object(), tmp_path, CHAIN)  # type: ignore[arg-type]
    status = _wait(job)
    assert [block for block, _ in ran] == list(CHAIN[:2])
    assert (status.state, status.block) == ("stopped", "iteration1/runs")


def test_a_stop_between_two_blocks_leaves_the_next_one_waiting(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    ran: list[str] = []
    job = CalibrationJob()

    def run(config: Any, *, root: Path, stop_after: str, cancel: threading.Event) -> None:
        ran.append(stop_after)
        job.stop()  # asked for while the block ends well

    monkeypatch.setattr(calibration_job, "run_calibration", run)
    ended: list[JobStatus] = []
    job.start(object(), tmp_path, CHAIN, on_end=ended.append)  # type: ignore[arg-type]
    status = _wait(job)
    assert ran == ["iteration1/morris"]
    assert (status.state, status.block) == ("done", "iteration1/morris")
    assert [(s.block, s.state) for s in ended] == [("iteration1/morris", "done")]


def test_one_block_still_runs_alone(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    ran = _fake(monkeypatch)
    job = CalibrationJob()
    assert job.start(object(), tmp_path, "iteration1/morris")  # type: ignore[arg-type]
    assert _wait(job).state == "done"
    assert [block for block, _ in ran] == ["iteration1/morris"]
