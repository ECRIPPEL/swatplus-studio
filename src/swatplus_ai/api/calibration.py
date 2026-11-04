"""The Calibration screen's view of a calibration folder (``GET /api/calibration``).

:func:`calibration_view` reads what ``swatplus-ai calibrate`` writes under
a calibration folder (``calibration.json``, each step's ``runs.sqlite`` and
CSV tables) and changes nothing, so it can be called while the
calibration runs. For a configuration whose folder does not exist yet it
gives the plan: every block waiting, with the configured ranges.

The blocks follow the driver's steps. Each iteration is a sensitivity
block (``<iteration>/morris``) and a calibration block
(``<iteration>/runs``), or only the calibration block when the iteration
reuses the previous Morris classes (``morris: null``). An iteration tests
the ranges the iteration before narrowed (``runs/ranges.csv``); until that
one finishes, its own ranges stand in for them. A step whose
``scores.csv`` is written is finished; a step started but not finished is
running while its ``runs.sqlite`` keeps changing, and stopped once no run
has been saved for a while (an interrupted calibration, which
``calibrate`` resumes).
"""

from __future__ import annotations

import math
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Literal

import pandas as pd

from swatplus_ai.api.models import (
    BlockParameterVM,
    BlockStatus,
    CalibrationBlockVM,
    CalibrationGaugesVM,
    CalibrationScoresVM,
    CalibrationSettingsVM,
    CalibrationStepVM,
    CalibrationValidationVM,
    CalibrationViewVM,
    CalibrationWindowVM,
    SensitivityBlockVM,
    SensitivitySettingsVM,
)
from swatplus_ai.calibration.config import CalibrationConfig, load_config
from swatplus_ai.calibration.driver import CONFIG_NAME, calibration_root
from swatplus_ai.calibration.morris import auto_drop, narrowed
from swatplus_ai.project_state import project_state_dir
from swatplus_ai.runner.engine import default_workers
from swatplus_ai.runner.report import batch_status
from swatplus_ai.runner.sampling import ParameterRange
from swatplus_ai.runner.store import STORE_NAME

# A started step counts as running while a run was saved within this time:
# three mean run times (or twice the timeout), at least 15 minutes; two hours
# before any run of the calibration has finished.
_MIN_QUIET_S = 15 * 60.0
_FIRST_RUN_QUIET_S = 2 * 3600.0

Origin = Literal["initial", "previous"]


def find_calibration(
    project: Path, calibration: Path | None = None
) -> tuple[CalibrationConfig, Path] | None:
    """The calibration to show and its folder; ``None`` when the project has none.

    ``calibration`` is a calibration folder (holding ``calibration.json``)
    or a calibration YAML, whose folder is the newest one started with that
    configuration (or the one it would start). Without it, the project's
    calibration started or resumed last, in ``<project>/.swatplus-ai/runs``.
    """
    if calibration is not None:
        path = Path(calibration)
        if path.is_dir():
            return read_stored_config(path), path
        config = load_config(path)
        return config, calibration_root(config)
    stored = sorted(
        (project_state_dir(Path(project)) / "runs").glob(f"*/{CONFIG_NAME}"),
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


def calibration_view(
    config: CalibrationConfig,
    root: Path,
    *,
    channel_names: Mapping[int, str] | None = None,
    now: float | None = None,
) -> CalibrationViewVM:
    """The blocks, progress and results of ``config`` in its folder ``root``.

    ``channel_names`` names the gauge channels (else their numbers);
    ``now`` (seconds since the epoch) is for tests.
    """
    root = Path(root)
    clock = time.time() if now is None else now
    names = channel_names or {}
    blocks: list[SensitivityBlockVM | CalibrationBlockVM] = []
    entering: list[ParameterRange] = list(config.parameters)
    origins: dict[str, Origin] = {r.key: "initial" for r in entering}
    mean: float | None = None  # the last mean run time seen, for steps with no finished run

    def step(folder: Path) -> tuple[BlockStatus, CalibrationStepVM | None]:
        nonlocal mean
        status, progress = _step(folder, root, config.timeout_s, mean, clock)
        if progress is not None and progress.mean_seconds is not None:
            mean = progress.mean_seconds
        return status, progress

    for iteration in config.iterations:
        folder = root / iteration.name
        listed = [(r, r.key not in iteration.drop) for r in entering]
        added = list(iteration.add_parameters)
        for r in added:
            origins[r.key] = "initial"
        listed += [(r, True) for r in added]
        tested = [r for r, active in listed if active]

        if iteration.morris is not None:
            status, progress = step(folder / "morris")
            ranking = _table(folder / "morris", "classes") if status == "finished" else None
            blocks.append(
                SensitivityBlockVM(
                    id=f"{iteration.name}/morris",
                    kind="sensitivity",
                    scale=iteration.step,
                    status=status,
                    progress=progress,
                    parameters=tuple(
                        _parameter(r, active, origins[r.key], ranking=ranking)
                        for r, active in listed
                    ),
                    settings=SensitivitySettingsVM(
                        trajectories=iteration.morris.trajectories, delta=iteration.morris.delta
                    ),
                )
            )
            if ranking is not None:
                dropped = set(
                    auto_drop(ranking, iteration.auto_drop_threshold, iteration.auto_drop_protect)
                )
                tested = [r for r in tested if r.key not in dropped]

        status, progress = step(folder / "runs")
        finished = status == "finished"
        ranges = _table(folder / "runs", "ranges") if finished else None
        scores = _table(folder / "runs", "scores") if finished else None
        accepted = None if scores is None else scores[scores["accepted"].astype(bool)]
        blocks.append(
            CalibrationBlockVM(
                id=f"{iteration.name}/runs",
                kind="calibration",
                scale=iteration.step,
                status=status,
                progress=progress,
                parameters=tuple(
                    _parameter(r, True, origins[r.key], ranges=ranges) for r in tested
                ),
                settings=CalibrationSettingsVM(
                    runs=iteration.runs,
                    rc_pct=iteration.rc_tolerance_pct,
                    bfi_pct=iteration.bfi_tolerance_pct,
                    et_pct=iteration.et_tolerance_pct,
                    nse_min=iteration.nse_min,
                    kge_min=iteration.kge_min,
                ),
                accepted=None if accepted is None else len(accepted),
                best=None if accepted is None else _best(accepted),
            )
        )
        entering = _next_ranges(tested, ranges)
        origins = {r.key: "previous" for r in entering}

    validation = None
    if config.validation is not None:
        period = config.validation
        status, _ = step(root / "validation" / "runs")
        scores = _table(root / "validation" / "runs", "scores") if status == "finished" else None
        validation = CalibrationValidationVM(
            first_year=period.first_year,
            last_year=period.last_year,
            warmup_years=period.warmup_years,
            status=status,
            runs=None if scores is None else len(scores),
            ok=None if scores is None else int((scores["status"] == "ok").sum()),
            accepted=None if scores is None else int(scores["accepted"].astype(bool).sum()),
        )

    def gauge_names(channels: Sequence[int]) -> tuple[str, ...]:
        return tuple(names.get(c, str(c)) for c in channels)

    window = config.window
    return CalibrationViewVM(
        name=config.name,
        folder=root.name,
        root=root.as_posix(),
        seed=config.seed,
        sampling=config.sampling,
        workers=config.workers or default_workers(),
        window=CalibrationWindowVM(
            start=None if window.start is None else window.start.isoformat(),
            end=None if window.end is None else window.end.isoformat(),
        ),
        gauges=CalibrationGaugesVM(
            rc=gauge_names(config.gauges.rc),
            fit=gauge_names(config.gauges.fit_gauges),
            bfi=gauge_names(config.gauges.bfi),
        ),
        blocks=tuple(blocks),
        validation=validation,
    )


def _step(
    folder: Path, root: Path, timeout_s: float | None, mean: float | None, now: float
) -> tuple[BlockStatus, CalibrationStepVM | None]:
    store = folder / STORE_NAME
    if not store.is_file():
        return "waiting", None
    counts = batch_status(folder)
    progress = CalibrationStepVM(
        step=folder.relative_to(root).as_posix(),
        total=counts.total,
        ok=counts.ok,
        failed=counts.failed,
        timeout=counts.timeout,
        pending=counts.pending,
        mean_seconds=counts.mean_seconds,
        finished=counts.finished,
    )
    if counts.finished:
        return "finished", progress
    run_time = counts.mean_seconds if counts.mean_seconds is not None else mean
    quiet = max(
        _MIN_QUIET_S,
        3 * run_time if run_time is not None else _FIRST_RUN_QUIET_S,
        2 * timeout_s if timeout_s is not None else 0.0,
    )
    saved = max(p.stat().st_mtime for p in folder.glob(f"{STORE_NAME}*"))
    return ("running" if now - saved <= quiet else "stopped"), progress


def _table(folder: Path, name: str) -> pd.DataFrame | None:
    path = folder / f"{name}.csv"
    return pd.read_csv(path) if path.is_file() else None


def _parameter(
    r: ParameterRange,
    active: bool,
    origin: Origin,
    *,
    ranking: pd.DataFrame | None = None,
    ranges: pd.DataFrame | None = None,
) -> BlockParameterVM:
    rank = _row(ranking, r.key)
    new = _row(ranges, r.key)
    return BlockParameterVM(
        key=r.key,
        name=r.name,
        change=r.change,
        active=active,
        min=r.min,
        max=r.max,
        range_from=origin,
        mu_star=None if rank is None else _number(rank["mu_star"]),
        sigma=None if rank is None else _number(rank["sigma"]),
        group=None if rank is None else rank["group"],
        new_min=None if new is None else _number(new["new_min"]),
        new_max=None if new is None else _number(new["new_max"]),
    )


def _row(table: pd.DataFrame | None, key: str) -> pd.Series | None:
    if table is None:
        return None
    rows = table[table["parameter"] == key]
    return None if rows.empty else rows.iloc[0]


def _number(value: object) -> float | None:
    number = float(value)  # type: ignore[arg-type]
    return None if math.isnan(number) else number


def _best(accepted: pd.DataFrame) -> CalibrationScoresVM | None:
    if accepted.empty:
        return None
    row = accepted.loc[accepted["e_agg"].idxmin()]
    return CalibrationScoresVM(
        e_rc=_number(row["e_rc"]),
        e_bfi=_number(row["e_bfi"]),
        e_et=_number(row["e_et"]),
        nse=_number(row["nse"]),
        kge=_number(row["kge"]),
        e_agg=_number(row["e_agg"]),
    )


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


__all__ = ["calibration_view", "find_calibration", "read_stored_config"]
