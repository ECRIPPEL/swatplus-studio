"""The hierarchical calibration: Morris, sampling, runs, scores, acceptance and narrowing per iteration.

:func:`run_calibration` follows the user's HMSCal sequence on the batch
runner. For each iteration of a :class:`~.config.CalibrationConfig`:

1. its parameters are the previous iteration's narrowed ranges, minus
   ``drop``, plus ``add_parameters``;
2. Morris (LH-OAT) screens them, and the aggregate error ``e_agg`` ranks
   them into classes; ``morris: null`` reuses the previous classes, and
   ``auto_drop_threshold`` leaves out parameters Morris found inert;
3. ``runs`` parameter sets are drawn (LHS or uniform), run and scored;
4. the accepted runs narrow the ranges by Morris class.

With ``validation``, the last iteration's accepted sets then run over
other years (split-sample test): the observed targets are taken over the
validation's printed years and each run is judged with the last
iteration's criteria.

``stop_after`` ends the calibration once one step has finished (the
Calibration screen runs it one block at a time); ``cancel`` stops the
step going on, and a later call resumes it.

Every step draws from a seed derived from the base seed and the step's
name (``<iteration>/morris``, ``<iteration>/sample``). Each step is a
batch in ``<root>/<iteration>/morris``, ``<root>/<iteration>/runs`` or
``<root>/validation/runs``; the worker folders are shared by its steps
(:func:`workers_dir`: the project's ``app/cache/workers``) and removed
when the last step ends, and each step writes its tables as CSV next to
its ``runs.sqlite``. ``<root>`` is
``<TxtInOut>/swatplus_studio_v1/runs/calibration/<name>_v<N>`` (``runs_dir``
replaces ``<TxtInOut>/swatplus_studio_v1/runs/calibration``): a calibration
resumes in the newest version whose ``calibration.json`` matches the
configuration. A step that finished keeps its failed runs as they are,
so resuming never changes what it found.

BFI_sim uses the average annual aquifer discharge of the printed years,
so ``print.prt`` should print the evaluation window (``nyskip``).
"""

from __future__ import annotations

import json
import shutil
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from swatplus_studio.calibration.config import CalibrationConfig, IterationConfig, Window
from swatplus_studio.calibration.criteria import Criteria, score_run
from swatplus_studio.calibration.morris import (
    auto_drop,
    classify,
    elementary_effects,
    lhoat_trajectories,
    morris_indices,
    narrow_ranges,
    narrowed,
    scale,
)
from swatplus_studio.calibration.outputs import (
    RunOutputs,
    check_outputs,
    configure_worker,
    flows_by_channel,
    make_extractor,
    observed_flows,
    simulated_bfi,
)
from swatplus_studio.metrics.signatures import observed_bfi
from swatplus_studio.observed.et import read_et_lsu
from swatplus_studio.observed.long import read_flow_long
from swatplus_studio.parser.basin_graph import BasinGraph
from swatplus_studio.runner.engine import Configure, RunResult, next_batch_dir, run_batch
from swatplus_studio.runner.prints import set_period
from swatplus_studio.runner.sampling import DECIMALS, ParameterRange, sample, step_rng
from swatplus_studio.runner.store import BatchMismatchError, RunStore

CONFIG_NAME = "calibration.json"
SCORES = "scores.csv"
METRICS = ("e_rc", "e_bfi", "e_et", "nse", "kge", "e_agg")
Progress = Callable[[str, RunResult, int, int], None]


@dataclass(frozen=True)
class IterationResult:
    name: str
    folder: Path
    ranges: tuple[ParameterRange, ...]
    classes: dict[str, str]
    runs: int
    ok: int
    accepted: int
    next_ranges: tuple[ParameterRange, ...]


@dataclass(frozen=True)
class ValidationResult:
    folder: Path
    window: Window
    runs: int
    ok: int
    accepted: int  # still accepted over the validation years


@dataclass(frozen=True)
class CalibrationResult:
    root: Path
    iterations: tuple[IterationResult, ...]
    validation: ValidationResult | None


@dataclass(frozen=True)
class _Observed:
    flow: dict[int, pd.Series]
    bfi: dict[int, float]
    et: pd.DataFrame | None


def run_calibration(
    config: CalibrationConfig,
    *,
    root: Path | None = None,
    progress: Progress | None = None,
    stop_after: str | None = None,
    cancel: threading.Event | None = None,
) -> CalibrationResult:
    """Run (or resume) every iteration of ``config``, then its validation; return what they found.

    ``stop_after`` names the step to end with (``<iteration>/morris``,
    ``<iteration>/runs`` or ``validation/runs``); ``cancel`` stops the
    step going on with :class:`~swatplus_studio.runner.engine.BatchCancelledError`.
    """
    from swatplus_studio.parser.txtinout import TxtInOutProject
    from swatplus_studio.project_state import resolve_txtinout_dir

    if stop_after is not None and stop_after not in step_names(config):
        raise ValueError(f"unknown step {stop_after!r}; the steps are {list(step_names(config))}")

    txtinout = resolve_txtinout_dir(Path(config.project))
    graph = TxtInOutProject.read(txtinout).topology.graph()
    check_outputs(  # gauges and LSUs the project lacks, before the observed files
        graph,
        RunOutputs(
            gauges=config.gauges.all,
            bfi_gauges=config.gauges.bfi,
            et_lsus=config.et_lsus or (),
            positions=config.gauges.positions,
        ),
    )
    observed = _read_observed(config, config.window)
    et_lsus = config.et_lsus
    if observed.et is not None and et_lsus is None:
        et_lsus = tuple(sorted(int(u) for u in observed.et["lsu"].unique()))
    outputs = RunOutputs(
        gauges=config.gauges.all,
        bfi_gauges=config.gauges.bfi,
        et_lsus=et_lsus or (),
        positions=config.gauges.positions,
        kept=config.keep,
    )
    check_outputs(graph, outputs)
    observed = _restricted(observed, outputs)

    root = Path(root) if root is not None else calibration_root(config)
    root.mkdir(parents=True, exist_ok=True)
    (root / CONFIG_NAME).write_text(config.model_dump_json(indent=2), encoding="utf-8")
    pool = workers_dir(config, root)
    last_step = step_names(config)[-1]

    def ended(step: str) -> None:
        """The calibration ran its last step: its worker copies go (they are only a cache)."""
        if step == last_step:
            _remove_workers(pool)

    extract = make_extractor(graph, outputs)
    configure = configure_worker(outputs)
    # The calibration's own years and warm-up, set in every run's worker;
    # without them the runs keep the project's period.
    run_hook: Configure = configure
    run_settings: dict[str, Any] | None = None
    if config.simulation is not None:
        years = config.simulation

        def run_hook(worker: Path) -> None:
            configure(worker)
            set_period(
                worker,
                first_year=years.first_year,
                last_year=years.last_year,
                warmup_years=years.warmup_years,
            )

        run_settings = outputs.settings() | {"period": years.model_dump()}

    def batch(
        folder: Path,
        ranges: Sequence[ParameterRange],
        sets: list[dict[str, float]],
        step: str,
        *,
        hook: Configure = configure,
        settings: dict[str, Any] | None = None,
    ) -> RunStore:
        try:
            return run_batch(
                txtinout,
                folder,
                [r.parameter() for r in ranges],
                sets,
                executable=config.executable,
                extract=extract,
                configure=hook,
                settings=settings or outputs.settings(),
                workers=config.workers,
                timeout=config.timeout_s,
                workers_dir=pool,
                retry_failed=not (folder / SCORES).is_file(),  # a finished step stays as it was
                progress=None
                if progress is None
                else lambda r, ok, total: progress(step, r, ok, total),
                cancel=cancel,
            )
        except BatchMismatchError as exc:
            raise ValueError(
                f"{step}: {exc}. The project's input files or this step's parameter sets changed "
                f"since {root} was started; start a new calibration (another name, or --root)."
            ) from exc

    def scored(
        store: RunStore, criteria: Criteria, window: Window, data: _Observed
    ) -> pd.DataFrame:
        return _scores(
            store,
            graph,
            outputs,
            data,
            config.gauges.rc,
            config.gauges.fit_gauges,
            criteria,
            window,
        )

    results: list[IterationResult] = []
    ranges: tuple[ParameterRange, ...] = config.parameters
    classes: dict[str, str] | None = None
    accepted = pd.DataFrame()
    for iteration in config.iterations:
        ranges = _iteration_ranges(ranges, iteration)
        keys = [r.key for r in ranges]
        folder = root / iteration.name
        criteria = iteration.criteria()
        if iteration.morris is not None:
            step = f"{iteration.name}/morris"
            design = lhoat_trajectories(
                keys,
                iteration.morris.trajectories,
                delta=iteration.morris.delta,
                rng=step_rng(config.seed, step),
            )
            store = batch(
                folder / "morris",
                ranges,
                scale(design, ranges),
                step,
                hook=run_hook,
                settings=run_settings,
            )
            scores = scored(store, criteria, config.window, observed)
            effects = elementary_effects(design, scores[list(METRICS)].reset_index(drop=True), keys)
            indices = morris_indices(effects)
            ranking = classify(indices[indices["metric"] == "e_agg"].reset_index(drop=True))
            classes = dict(zip(ranking["parameter"], ranking["group"], strict=True))
            _write(
                folder / "morris",
                design=design,
                effects=effects,
                indices=indices,
                classes=ranking,
                scores=scores,
            )
            dropped = auto_drop(ranking, iteration.auto_drop_threshold, iteration.auto_drop_protect)
            ranges = tuple(r for r in ranges if r.key not in dropped)
            keys = [r.key for r in ranges]
            if stop_after == step:
                ended(step)
                return CalibrationResult(root=root, iterations=tuple(results), validation=None)
        elif classes is None:
            raise ValueError(f"{iteration.name}: morris is null but no earlier iteration screened")
        assert classes is not None
        step = f"{iteration.name}/sample"
        sets = sample(ranges, iteration.runs, method=config.sampling, seed=config.seed, step=step)
        store = batch(folder / "runs", ranges, sets, step, hook=run_hook, settings=run_settings)
        scores = scored(store, criteria, config.window, observed)
        accepted = scores[scores["accepted"]]
        if len(accepted) < 2:
            _write(folder / "runs", scores=scores)  # the step ran; its scores say why it stops here
            raise ValueError(
                f"{iteration.name}: {len(accepted)} of {len(scores)} runs accepted, too few to narrow the "
                "ranges; relax the tolerances or draw more runs"
            )
        table = narrow_ranges(accepted, classes, keys, quantiles=config.narrowing)
        next_ranges = tuple(narrowed(ranges, table))
        _write(folder / "runs", ranges=table, scores=scores)
        results.append(
            IterationResult(
                name=iteration.name,
                folder=folder,
                ranges=ranges,
                classes=classes,
                runs=len(scores),
                ok=int((scores["status"] == "ok").sum()),
                accepted=len(accepted),
                next_ranges=next_ranges,
            )
        )
        ranges = next_ranges
        if stop_after == f"{iteration.name}/runs" or (
            config.validation is None and f"{iteration.name}/runs" == last_step
        ):
            ended(f"{iteration.name}/runs")
            if stop_after == f"{iteration.name}/runs":
                return CalibrationResult(root=root, iterations=tuple(results), validation=None)

    validation = None
    if config.validation is not None:
        period = config.validation
        window = period.window
        last = results[-1]
        data = _restricted(_read_observed(config, window), outputs)

        def validation_hook(worker: Path) -> None:
            configure(worker)
            set_period(
                worker,
                first_year=period.first_year,
                last_year=period.last_year,
                warmup_years=period.warmup_years,
            )

        sets = [{r.key: float(row[r.key]) for r in last.ranges} for _, row in accepted.iterrows()]
        folder = root / "validation" / "runs"
        store = batch(
            folder,
            last.ranges,
            sets,
            "validation",
            hook=validation_hook,
            settings=outputs.settings() | {"period": period.model_dump()},
        )
        scores = scored(store, config.iterations[-1].criteria(), window, data)
        _write(folder, scores=scores)
        validation = ValidationResult(
            folder=folder.parent,
            window=window,
            runs=len(scores),
            ok=int((scores["status"] == "ok").sum()),
            accepted=int(scores["accepted"].sum()),
        )
        ended("validation/runs")
    return CalibrationResult(root=root, iterations=tuple(results), validation=validation)


def _remove_workers(folder: Path) -> None:
    shutil.rmtree(folder, ignore_errors=True)


def reset_steps(config: CalibrationConfig, root: Path, step: str) -> tuple[str, ...]:
    """Delete ``step`` and every step after it in the calibration at ``root``.

    Their runs and tables go, and so do the worker copies; the steps before
    stay as they are. A step after another depends on its results (the
    ranges it narrowed, the classes it found), so it cannot stay when that
    one runs again. The next run of ``step`` starts it from nothing, with
    the configuration it is given then. Returns the steps that had a folder.
    """
    steps = step_names(config)
    if step not in steps:
        raise ValueError(f"unknown step {step!r}; the steps are {list(steps)}")
    root = Path(root)
    removed: list[str] = []
    for name in steps[steps.index(step) :]:
        folder = root / name
        if not folder.exists():
            continue
        shutil.rmtree(folder)
        removed.append(name)
        parent = folder.parent
        if parent != root and parent.is_dir() and not any(parent.iterdir()):
            parent.rmdir()
    _remove_workers(workers_dir(config, root))
    return tuple(removed)


def step_names(config: CalibrationConfig) -> tuple[str, ...]:
    """The steps of ``config`` in the order they run."""
    names: list[str] = []
    for iteration in config.iterations:
        if iteration.morris is not None:
            names.append(f"{iteration.name}/morris")
        names.append(f"{iteration.name}/runs")
    if config.validation is not None:
        names.append("validation/runs")
    return tuple(names)


def runs_root(config: CalibrationConfig) -> Path:
    """The folder holding the ``<name>_v<N>`` calibration folders.

    ``runs_dir``, else the project's ``swatplus_studio_v1/runs/calibration``.
    """
    from swatplus_studio.project_state import project_calibration_runs_dir

    if config.runs_dir:
        return Path(config.runs_dir)
    return project_calibration_runs_dir(Path(config.project))


def workers_dir(config: CalibrationConfig, root: Path) -> Path:
    """Where the calibration at ``root`` keeps its worker copies while it runs.

    The project's ``app/cache/workers/calibration-<folder>`` for a
    calibration in the project's folder; ``<root>/workers`` for one in a
    ``runs_dir`` of the user's.
    """
    from swatplus_studio.project_state import project_calibration_runs_dir, project_workers_dir

    project = Path(config.project)
    if Path(root).resolve().parent == project_calibration_runs_dir(project).resolve():
        return project_workers_dir(project) / f"calibration-{Path(root).name}"
    return Path(root) / "workers"


def calibration_root(config: CalibrationConfig) -> Path:
    """Where ``config`` runs: the newest ``<name>_v<N>`` with this configuration, else a new version.

    Nothing is created; :func:`run_calibration` creates the folder when it starts.
    """
    return _root(config, runs_root(config))


def _root(config: CalibrationConfig, parent: Path) -> Path:
    """The newest ``<name>_v<N>`` whose ``calibration.json`` matches ``config``, else a new version.

    A stored configuration is read back through the model first, so one
    written before a field was added still matches when it holds the
    field's default.
    """
    wanted = json.loads(config.model_dump_json())
    versions = []
    for folder in parent.glob(f"{config.name}_v*"):
        suffix = folder.name.rsplit("_v", 1)[1]
        if suffix.isdigit() and (folder / CONFIG_NAME).is_file():
            versions.append((int(suffix), folder))
    for _, folder in sorted(versions, reverse=True):
        try:
            stored = CalibrationConfig.model_validate_json(
                (folder / CONFIG_NAME).read_text(encoding="utf-8")
            )
        except ValueError:
            continue
        if json.loads(stored.model_dump_json()) == wanted:
            return folder
    return next_batch_dir(parent, config.name)


def _iteration_ranges(
    ranges: Sequence[ParameterRange], iteration: IterationConfig
) -> tuple[ParameterRange, ...]:
    keys = {r.key for r in ranges}
    unknown = sorted(set(iteration.drop) - keys)
    if unknown:
        raise ValueError(f"{iteration.name}: drop names unknown parameters {unknown}")
    kept = [r for r in ranges if r.key not in iteration.drop]
    again = sorted({r.key for r in iteration.add_parameters} & {r.key for r in kept})
    if again:
        raise ValueError(f"{iteration.name}: add_parameters repeats {again}")
    return (*kept, *iteration.add_parameters)


def _in_window(series: pd.Series, window: Window) -> pd.Series:
    start, end = window.start, window.end
    return series.loc[pd.Timestamp(start) if start else None : pd.Timestamp(end) if end else None]


def _read_observed(config: CalibrationConfig, window: Window) -> _Observed:
    flow = {
        g: _in_window(s.sort_index(), window)
        for g, s in observed_flows(read_flow_long(config.observed.flow)).items()
    }
    missing = [g for g in config.gauges.all if g not in flow or flow[g].dropna().empty]
    if missing:
        raise ValueError(
            f"no observed flow for gauges {missing} in {config.observed.flow} over {_span(window)}"
        )
    bfi = {gauge: observed_bfi(flow[gauge].to_numpy()).bfi for gauge in config.gauges.bfi}
    et = None
    if config.observed.et is not None:
        et = read_et_lsu(
            config.observed.et, value=config.observed.et_value, coverage=config.observed.et_coverage
        )
        if window.start is not None:
            et = et[et["month"] >= pd.Timestamp(window.start.year, window.start.month, 1)]
        if window.end is not None:
            et = et[et["month"] <= pd.Timestamp(window.end)]
    return _Observed(flow=flow, bfi=bfi, et=et)


def _restricted(observed: _Observed, outputs: RunOutputs) -> _Observed:
    if observed.et is None:
        return observed
    et = observed.et[observed.et["lsu"].isin(outputs.et_lsus)]
    return _Observed(observed.flow, observed.bfi, et)


def _span(window: Window) -> str:
    def text(day: date | None) -> str:
        return "..." if day is None else day.isoformat()

    return f"{text(window.start)} to {text(window.end)}"


def _scores(
    store: RunStore,
    graph: BasinGraph,
    outputs: RunOutputs,
    observed: _Observed,
    rc_gauges: Sequence[int],
    fit_gauges: Sequence[int],
    criteria: Criteria,
    window: Window,
) -> pd.DataFrame:
    """One row per run: status, parameter values, the criteria and acceptance."""
    runs = store.runs()
    ok = runs.loc[runs["status"] == "ok", "run_id"].tolist()
    tables = {name: _by_run(store, name, ok) for name in ("flow", "aquifer", "et")}
    rows: list[dict[str, Any]] = []
    for run_id in runs["run_id"]:
        row: dict[str, Any] = dict.fromkeys(METRICS, np.nan) | {"accepted": False, "failed": ""}
        if run_id in ok:
            try:
                flow = tables["flow"][run_id]
                sim = {g: _in_window(s, window) for g, s in flows_by_channel(flow).items()}
                bfi_sim = None
                if outputs.bfi_gauges:
                    labels = pd.Series(
                        flow.index, index=pd.DatetimeIndex(pd.to_datetime(flow["date"]))
                    )
                    window_flow = flow.loc[_in_window(labels, window).to_numpy()]
                    bfi_sim = simulated_bfi(graph, outputs, window_flow, tables["aquifer"][run_id])
                score = score_run(
                    criteria,
                    flow_obs=observed.flow,
                    flow_sim=sim,
                    rc_gauges=rc_gauges,
                    fit_gauges=fit_gauges,
                    bfi_obs=observed.bfi or None,
                    bfi_sim=bfi_sim,
                    et_obs=observed.et,
                    et_sim=tables["et"].get(run_id),
                )
                row |= score.as_row()
            except (ValueError, KeyError) as exc:
                row["failed"] = f"score: {exc}"
        rows.append(row)
    frame = pd.DataFrame(rows, index=runs.index)
    return pd.concat([runs, frame], axis=1)


def _by_run(store: RunStore, name: str, runs: list[int]) -> dict[int, pd.DataFrame]:
    try:
        table = store.load(name, runs)
    except KeyError:
        return {}
    return {int(run_id): group.drop(columns="run_id") for run_id, group in table.groupby("run_id")}


def _write(folder: Path, **tables: pd.DataFrame) -> None:
    """Write the tables as CSV; ``scores`` last, since its presence marks the step as finished.

    The criteria of ``scores`` are written with :data:`DECIMALS` decimal
    places, like the parameter values; acceptance was decided before, on
    the values in full.
    """
    for name, table in tables.items():
        if name == "scores":
            table = table.round({m: DECIMALS for m in METRICS if m in table.columns})
        table.to_csv(folder / f"{name}.csv", index=False)


__all__ = [
    "CONFIG_NAME",
    "METRICS",
    "CalibrationResult",
    "IterationResult",
    "Progress",
    "ValidationResult",
    "calibration_root",
    "reset_steps",
    "run_calibration",
    "runs_root",
    "step_names",
]
