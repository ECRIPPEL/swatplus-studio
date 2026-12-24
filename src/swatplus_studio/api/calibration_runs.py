"""A finished calibration block's runs (dotty plots) and its accepted runs' hydrograph.

``GET /api/calibration/runs?block=`` and ``GET /api/calibration/hydrograph?block=&gauge=``.
A block is a step of :func:`~swatplus_studio.calibration.results.read_calibration`
(``iteration1/morris``, ``iteration1/runs``, ``validation/runs``); both
need the step finished, since a run's criteria are scored when the step
ends (its ``scores.csv``).

The dotty plot data is every run of the step: its parameter values, the
ranges the step drew them from, status, acceptance and criteria. The
hydrograph takes the daily flow each accepted run kept in ``runs.sqlite``
(``out_flow``, m3/s) at one gauge, as daily means for a daily block and
monthly means otherwise, and gives per date the lowest and highest of the
accepted runs, the best accepted run (lowest ``e_agg``) and the observed
flow of the calibration's observed file, over the calibration window.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pandas as pd

from swatplus_studio.api.models import (
    CalibrationHydrographVM,
    CalibrationHydroPointVM,
    CalibrationRangeVM,
    CalibrationRunsVM,
    CalibrationRunVM,
)
from swatplus_studio.calibration.config import CalibrationConfig
from swatplus_studio.calibration.outputs import flows_by_channel, observed_flows
from swatplus_studio.calibration.results import CalibrationRecord, read_calibration
from swatplus_studio.observed.long import read_flow_long
from swatplus_studio.runner.sampling import ParameterRange
from swatplus_studio.runner.store import STORE_NAME, RunStore

_CRITERIA = ("e_rc", "e_bfi", "e_et", "nse", "kge", "e_agg")


class BlockNotReady(LookupError):
    """The block does not exist, or has not finished (no scores yet)."""


def _number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(number) else number


def _step(record: CalibrationRecord, block: str) -> tuple[Any, tuple[ParameterRange, ...], str]:
    """The step record, the ranges its runs were drawn from and the iteration's time step."""
    for it in record.iterations:
        if it.morris is not None and it.morris.name == block:
            return it.morris, tuple(r for r, active in it.listed if active), it.config.step
        if it.runs.name == block:
            return it.runs, it.tested, it.config.step
    if record.validation is not None and record.validation.name == block:
        last = record.iterations[-1]
        return record.validation, last.tested, last.config.step
    raise BlockNotReady(f"no block {block!r} in {record.root}")


def calibration_runs(config: CalibrationConfig, root: Path, block: str) -> CalibrationRunsVM:
    """Every run of a finished block with its parameter values and criteria."""
    step, ranges, _ = _step(read_calibration(config, root), block)
    scores = step.scores
    if scores is None:
        raise BlockNotReady(f"block {block!r} has not finished; its runs are scored when it does")
    keys = [r.key for r in ranges if r.key in scores.columns]
    runs = []
    for row in scores.itertuples(index=False):
        record = row._asdict()
        runs.append(
            CalibrationRunVM(
                run_id=int(record["run_id"]),
                status=str(record.get("status", "")),
                accepted=bool(record.get("accepted", False)),
                values={k: v for k in keys if (v := _number(record[k])) is not None},
                **{c: _number(record.get(c)) for c in _CRITERIA},
            )
        )
    return CalibrationRunsVM(
        block=block,
        parameters=tuple(CalibrationRangeVM(key=r.key, min=r.min, max=r.max) for r in ranges),
        runs=tuple(runs),
    )


def calibration_hydrograph(
    config: CalibrationConfig,
    root: Path,
    block: str,
    gauge: int | None = None,
    *,
    channel_names: dict[int, str] | None = None,
) -> CalibrationHydrographVM:
    """The accepted runs' flow at ``gauge`` (default: the first NSE / KGE gauge) as a band."""
    step, _ranges, time_step = _step(read_calibration(config, root), block)
    scores = step.scores
    if scores is None:
        raise BlockNotReady(f"block {block!r} has not finished; its runs are scored when it does")
    channel = gauge if gauge is not None else config.gauges.fit_gauges[0]
    if channel not in config.gauges.all:
        raise BlockNotReady(f"channel {channel} is not a gauge of this calibration")
    accepted = scores[scores["accepted"].astype(bool) & (scores["status"] == "ok")]
    daily = time_step == "daily"
    best_run = (
        int(accepted.loc[accepted["e_agg"].idxmin(), "run_id"]) if not accepted.empty else None
    )

    simulated: dict[int, pd.Series] = {}
    if not accepted.empty:
        table = RunStore(step.folder / STORE_NAME).load(
            "flow", [int(r) for r in accepted["run_id"]]
        )
        for run_id, group in table.groupby("run_id"):
            series = flows_by_channel(group.drop(columns="run_id")).get(channel)
            if series is not None:
                simulated[int(run_id)] = _window(series, config)
    observed = observed_flows(read_flow_long(config.observed.flow)).get(channel)
    frame = pd.DataFrame(simulated)
    obs = None if observed is None else _window(observed.sort_index(), config)
    if not daily:
        frame = frame.resample("ME").mean() if not frame.empty else frame
        obs = None if obs is None else obs.resample("ME").mean()
    dates = (
        frame.index if not frame.empty else (obs.index if obs is not None else pd.DatetimeIndex([]))
    )
    low = frame.min(axis=1) if not frame.empty else None
    high = frame.max(axis=1) if not frame.empty else None
    best = frame[best_run] if best_run is not None and best_run in frame else None
    points = [
        CalibrationHydroPointVM(
            date=pd.Timestamp(d).date().isoformat(),
            observed=None if obs is None else _rounded(obs.get(d)),
            low=None if low is None else _rounded(low.get(d)),
            high=None if high is None else _rounded(high.get(d)),
            best=None if best is None else _rounded(best.get(d)),
        )
        for d in dates
    ]
    names = channel_names or {}
    return CalibrationHydrographVM(
        block=block,
        gauge=channel,
        gauge_name=names.get(channel, f"cha{channel:03d}"),
        step="daily" if daily else "monthly",
        accepted=len(accepted),
        best_run=best_run,
        points=tuple(points),
    )


def _window(series: pd.Series, config: CalibrationConfig) -> pd.Series:
    start, end = config.window.start, config.window.end
    return series.loc[pd.Timestamp(start) if start else None : pd.Timestamp(end) if end else None]


def _rounded(value: Any) -> float | None:
    number = _number(value)
    return None if number is None else round(number, 4)


__all__ = ["BlockNotReady", "calibration_hydrograph", "calibration_runs"]
