"""The Calibration screen's view of a calibration folder (``GET /api/calibration``).

:func:`calibration_view` maps what
:func:`~swatplus_studio.calibration.results.read_calibration` reads from a
calibration folder to the screen's blocks: per iteration a sensitivity
block (its Morris step) and a calibration block (its runs), or only the
calibration block when the iteration reuses the previous Morris classes
(``morris: null``). For a configuration whose folder does not exist yet it
gives the plan: every block waiting, with the configured ranges.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pandas as pd

from swatplus_studio.api.models import (
    BlockParameterVM,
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
from swatplus_studio.calibration.config import CalibrationConfig
from swatplus_studio.calibration.results import (
    Origin,
    StepRecord,
    find_calibration,
    read_calibration,
    read_stored_config,
)
from swatplus_studio.runner.engine import default_workers
from swatplus_studio.runner.sampling import ParameterRange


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
    record = read_calibration(config, root, now=now)
    names = channel_names or {}
    blocks: list[SensitivityBlockVM | CalibrationBlockVM] = []
    for it in record.iterations:
        settings = it.config
        if it.morris is not None and settings.morris is not None:
            blocks.append(
                SensitivityBlockVM(
                    id=it.morris.name,
                    kind="sensitivity",
                    scale=settings.step,
                    status=it.morris.status,
                    progress=_progress(it.morris),
                    parameters=tuple(
                        _parameter(r, active, it.origins[r.key], ranking=it.classes)
                        for r, active in it.listed
                    ),
                    settings=SensitivitySettingsVM(
                        trajectories=settings.morris.trajectories, delta=settings.morris.delta
                    ),
                )
            )
        scores = it.runs.scores
        accepted = None if scores is None else scores[scores["accepted"].astype(bool)]
        blocks.append(
            CalibrationBlockVM(
                id=it.runs.name,
                kind="calibration",
                scale=settings.step,
                status=it.runs.status,
                progress=_progress(it.runs),
                parameters=tuple(
                    _parameter(r, True, it.origins[r.key], ranges=it.ranges) for r in it.tested
                ),
                settings=CalibrationSettingsVM(
                    runs=settings.runs,
                    rc_pct=settings.rc_tolerance_pct,
                    bfi_pct=settings.bfi_tolerance_pct,
                    et_pct=settings.et_tolerance_pct,
                    nse_min=settings.nse_min,
                    kge_min=settings.kge_min,
                ),
                accepted=None if accepted is None else len(accepted),
                best=None if accepted is None else _best(accepted),
            )
        )

    validation = None
    if config.validation is not None and record.validation is not None:
        period, scores = config.validation, record.validation.scores
        validation = CalibrationValidationVM(
            first_year=period.first_year,
            last_year=period.last_year,
            warmup_years=period.warmup_years,
            status=record.validation.status,
            runs=None if scores is None else len(scores),
            ok=None if scores is None else int((scores["status"] == "ok").sum()),
            accepted=None if scores is None else int(scores["accepted"].astype(bool).sum()),
        )

    def gauge_names(channels: Sequence[int]) -> tuple[str, ...]:
        return tuple(names.get(c, str(c)) for c in channels)

    window = config.window
    return CalibrationViewVM(
        name=config.name,
        folder=record.root.name,
        root=record.root.as_posix(),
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


def block_summary(config: CalibrationConfig, root: Path, block: str | None) -> dict[str, Any]:
    """What one block of the calibration gave, for the project's record (empty when unknown).

    A sensitivity block: its parameters from the most to the least
    influential, with mu*, sigma, the Morris class and whether the block
    dropped the parameter. A calibration block: its runs, the sets
    accepted, the best accepted set's scores, and each parameter's tested
    range and the range the accepted sets narrowed it to.
    """
    view = calibration_view(config, root)
    found = next((b for b in view.blocks if b.id == block), None)
    if found is None:
        return {}
    done = found.progress
    runs = (
        {}
        if done is None
        else {
            "runs": done.total,
            "runs_ok": done.ok,
            "runs_failed": done.failed + done.timeout,
        }
    )
    if isinstance(found, SensitivityBlockVM):
        ranked = sorted(
            found.parameters, key=lambda p: -(p.mu_star if p.mu_star is not None else -1)
        )
        return {
            "kind": "sensitivity",
            "scale": found.scale,
            "trajectories": found.settings.trajectories,
            **runs,
            "ranking": [
                {
                    "parameter": p.key,
                    "mu_star": _round(p.mu_star),
                    "sigma": _round(p.sigma),
                    "class": p.group,
                    "dropped": not p.active,
                }
                for p in ranked
            ],
        }
    return {
        "kind": "calibration",
        "scale": found.scale,
        **runs,
        "accepted_sets": found.accepted,
        "best_accepted": None if found.best is None else found.best.model_dump(),
        "ranges": [
            {
                "parameter": p.key,
                "change": p.change,
                "tested": [p.min, p.max],
                "narrowed_to": None if p.new_min is None else [p.new_min, p.new_max],
            }
            for p in found.parameters
        ],
    }


def _round(value: float | None) -> float | None:
    return None if value is None else float(f"{value:.3g}")


def _progress(step: StepRecord) -> CalibrationStepVM | None:
    counts = step.counts
    if counts is None:
        return None
    return CalibrationStepVM(
        step=step.name,
        total=counts.total,
        ok=counts.ok,
        failed=counts.failed,
        timeout=counts.timeout,
        pending=counts.pending,
        mean_seconds=counts.mean_seconds,
        finished=counts.finished,
    )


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


__all__ = ["block_summary", "calibration_view", "find_calibration", "read_stored_config"]
