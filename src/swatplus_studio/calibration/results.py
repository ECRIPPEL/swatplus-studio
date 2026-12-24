"""Reading a calibration folder back: every step's status, tables and ranges.

:func:`read_calibration` reads what :func:`~.driver.run_calibration`
writes under a calibration folder (``calibration.json``, each step's
``runs.sqlite`` counts and CSV tables) and changes nothing, so it can be
called while the calibration runs. For a configuration whose folder does
not exist yet it gives the plan: every step waiting, with the configured
ranges. The Calibration screen (``/api/calibration``) and the
calibration-stage rules both read a calibration through it.

The steps follow the driver: each iteration has a Morris step
(``<iteration>/morris``, absent when the iteration reuses the previous
classes) and its sampled runs (``<iteration>/runs``). An iteration tests
the ranges the iteration before narrowed (``runs/ranges.csv``); until that
one finishes, its own ranges stand in for them. A step whose
``scores.csv`` is written is finished; a step started but not finished is
running while its ``runs.sqlite`` keeps changing, and stopped once no run
has been saved for a while (an interrupted calibration, which
``calibrate`` resumes).
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import pandas as pd

from swatplus_studio.calibration.config import CalibrationConfig, IterationConfig, load_config
from swatplus_studio.calibration.driver import CONFIG_NAME, calibration_root
from swatplus_studio.calibration.morris import auto_drop, narrowed
from swatplus_studio.project_state import project_calibration_runs_dir
from swatplus_studio.runner.report import BatchStatus, batch_status
from swatplus_studio.runner.sampling import ParameterRange
from swatplus_studio.runner.store import STORE_NAME

StepStatus = Literal["finished", "running", "stopped", "waiting"]
Origin = Literal["initial", "previous"]

# A started step counts as running while a run was saved within this time:
# three mean run times (or twice the timeout), at least 15 minutes; two hours
# before any run of the calibration has finished.
_MIN_QUIET_S = 15 * 60.0
_FIRST_RUN_QUIET_S = 2 * 3600.0


@dataclass(frozen=True, eq=False)
class StepRecord:
    """One step (a batch of runs) of a calibration folder."""

    name: str  # "iteration1/morris", "iteration1/runs", "validation/runs"
    folder: Path
    status: StepStatus
    counts: BatchStatus | None  # None while the step has no runs.sqlite
    saved_at: float | None  # when runs.sqlite last changed (seconds since the epoch)
    scores: pd.DataFrame | None  # scores.csv, once the step finished


@dataclass(frozen=True, eq=False)
class IterationRecord:
    """One iteration: its parameters, its Morris step and its runs."""

    config: IterationConfig
    listed: tuple[
        tuple[ParameterRange, bool], ...
    ]  # entering ranges and added ones; False: dropped
    origins: dict[str, Origin]
    morris: StepRecord | None  # None when the iteration reuses the previous classes
    classes: pd.DataFrame | None  # morris/classes.csv, once the screening finished
    auto_dropped: tuple[str, ...]
    tested: tuple[ParameterRange, ...]  # the ranges the runs are drawn from
    runs: StepRecord
    ranges: pd.DataFrame | None  # runs/ranges.csv, once the runs finished
    screened_by: str  # the iteration whose Morris classes narrow this one's ranges


@dataclass(frozen=True, eq=False)
class CalibrationRecord:
    config: CalibrationConfig
    root: Path
    iterations: tuple[IterationRecord, ...]
    validation: StepRecord | None


def find_calibration(
    project: Path, calibration: Path | None = None
) -> tuple[CalibrationConfig, Path] | None:
    """The calibration to read and its folder; ``None`` when the project has none.

    ``calibration`` is a calibration folder (holding ``calibration.json``)
    or a calibration YAML, whose folder is the newest one started with that
    configuration (or the one it would start). Without it, the project's
    calibration started or resumed last, in ``<TxtInOut>/swatplus_studio_v1/runs/calibration``.
    """
    if calibration is not None:
        path = Path(calibration)
        if path.is_dir():
            return read_stored_config(path), path
        config = load_config(path)
        return config, calibration_root(config)
    stored = sorted(
        project_calibration_runs_dir(Path(project)).glob(f"*/{CONFIG_NAME}"),
        key=lambda p: p.stat().st_mtime_ns,
    )
    if not stored:
        return None
    folder = stored[-1].parent
    return read_stored_config(folder), folder


def read_stored_config(folder: Path) -> CalibrationConfig:
    """The configuration a calibration folder was started with (its ``calibration.json``)."""
    path = Path(folder) / CONFIG_NAME
    if not path.is_file():
        raise FileNotFoundError(f"{folder} is not a calibration folder: no {CONFIG_NAME}")
    return CalibrationConfig.model_validate_json(path.read_text(encoding="utf-8"))


def read_calibration(
    config: CalibrationConfig, root: Path, *, now: float | None = None
) -> CalibrationRecord:
    """Every step of ``config`` in its folder ``root`` (``now``, seconds since the epoch, for tests)."""
    root = Path(root)
    clock = time.time() if now is None else now
    mean: float | None = None  # the last mean run time seen, for steps with no finished run

    def step(folder: Path) -> StepRecord:
        nonlocal mean
        record = _step(folder, root, config.timeout_s, mean, clock)
        if record.counts is not None and record.counts.mean_seconds is not None:
            mean = record.counts.mean_seconds
        return record

    iterations: list[IterationRecord] = []
    entering: list[ParameterRange] = list(config.parameters)
    origins: dict[str, Origin] = {r.key: "initial" for r in entering}
    screened_by = ""
    for iteration in config.iterations:
        folder = root / iteration.name
        added = list(iteration.add_parameters)
        origins = origins | {r.key: "initial" for r in added}
        listed = [(r, r.key not in iteration.drop) for r in entering] + [(r, True) for r in added]
        tested = [r for r, active in listed if active]
        morris = classes = None
        dropped: list[str] = []
        if iteration.morris is not None:
            screened_by = iteration.name
            morris = step(folder / "morris")
            classes = _table(morris, "classes")
            if classes is not None:
                dropped = auto_drop(
                    classes, iteration.auto_drop_threshold, iteration.auto_drop_protect
                )
                tested = [r for r in tested if r.key not in dropped]
        runs = step(folder / "runs")
        ranges = _table(runs, "ranges")
        iterations.append(
            IterationRecord(
                config=iteration,
                listed=tuple(listed),
                origins=dict(origins),
                morris=morris,
                classes=classes,
                auto_dropped=tuple(dropped),
                tested=tuple(tested),
                runs=runs,
                ranges=ranges,
                screened_by=screened_by,
            )
        )
        entering = _next_ranges(tested, ranges)
        origins = {r.key: "previous" for r in entering}

    validation = step(root / "validation" / "runs") if config.validation is not None else None
    return CalibrationRecord(
        config=config, root=root, iterations=tuple(iterations), validation=validation
    )


def _step(
    folder: Path, root: Path, timeout_s: float | None, mean: float | None, now: float
) -> StepRecord:
    name = folder.relative_to(root).as_posix()
    if not (folder / STORE_NAME).is_file():
        return StepRecord(name, folder, "waiting", None, None, None)
    counts = batch_status(folder)
    saved = max(p.stat().st_mtime for p in folder.glob(f"{STORE_NAME}*"))
    if counts.finished:
        scores = pd.read_csv(folder / "scores.csv")
        return StepRecord(name, folder, "finished", counts, saved, scores)
    run_time = counts.mean_seconds if counts.mean_seconds is not None else mean
    quiet = max(
        _MIN_QUIET_S,
        3 * run_time if run_time is not None else _FIRST_RUN_QUIET_S,
        2 * timeout_s if timeout_s is not None else 0.0,
    )
    status: StepStatus = "running" if now - saved <= quiet else "stopped"
    return StepRecord(name, folder, status, counts, saved, None)


def _table(step: StepRecord, name: str) -> pd.DataFrame | None:
    path = step.folder / f"{name}.csv"
    return pd.read_csv(path) if step.status == "finished" and path.is_file() else None


def _next_ranges(
    tested: Sequence[ParameterRange], ranges: pd.DataFrame | None
) -> list[ParameterRange]:
    """The ranges the next iteration enters with: narrowed, or ``tested`` until they are."""
    if ranges is None:
        return list(tested)
    try:
        return narrowed(tested, ranges)
    except (KeyError, ValueError):  # a ranges.csv the driver would not have written
        return list(tested)


__all__ = [
    "CalibrationRecord",
    "IterationRecord",
    "Origin",
    "StepRecord",
    "StepStatus",
    "find_calibration",
    "read_calibration",
    "read_stored_config",
]
