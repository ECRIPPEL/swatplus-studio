"""A Morris screening on its own: the Sensitivity analysis of the Run screen.

:func:`run_sensitivity` screens some parameters by LH-OAT, as the first
block of a calibration does (:mod:`.morris`): ``r`` trajectories of
``p + 1`` runs, one parameter moved at a time by ``delta`` (a fraction of
its range). Each run is read for several responses, and the Morris
indices (``mu_star``, the mean absolute elementary effect, and ``sigma``,
their standard deviation) and classes are computed for each response:

* the basin's average annual water balance (``basin_wb_aa``): water
  yield, evapotranspiration, surface runoff, lateral flow and
  percolation, in mm;
* at each gauge channel: the mean daily flow (m3/s) of the printed years
  and, with observed flow, the NSE and KGE of the daily flows and of their
  monthly means (on the days with observations), and the PBIAS.

The runs keep the project's own period and warm-up (``time.sim``,
``print.prt``); their prints are trimmed to what is read. ``<root>``
(``<TxtInOut>/swatplus_studio_v1/runs/sensitivity/v<N>``) holds
``sensitivity.json`` (the analysis and the input files it ran on), the
batch's ``runs.sqlite`` and, once every run ended, these tables:

* ``parameters.csv``: the parameters, how they change and their ranges;
* ``design.csv``: the trajectories in the unit hypercube (0 to 1);
* ``runs.csv``: per run, its trajectory and step, status, parameter
  values and responses;
* ``effects.csv``: the elementary effect of each step on each response;
* ``morris.csv``: ``mu_star``, ``sigma``, the number of effects and the
  Morris class of each parameter for each response;
* ``observed_flow.csv``: the observed flow the fit was computed with.

``morris.csv`` is written last, so it marks a finished analysis. An
analysis resumes in the newest version made with the same settings on
the same input files and observed flow; its worker folders are in the
project's ``app/cache/workers/sensitivity-v<N>`` and removed when the
analysis ends.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, Self

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, model_validator

from swatplus_studio.calibration.criteria import efficiencies, paired
from swatplus_studio.calibration.morris import (
    STEP,
    TRAJECTORY,
    classify,
    elementary_effects,
    lhoat_trajectories,
    morris_indices,
    scale,
)
from swatplus_studio.calibration.outputs import (
    RunOutputs,
    configure_worker,
    flows_by_channel,
    make_extractor,
    observed_flows,
)
from swatplus_studio.metrics import pbias
from swatplus_studio.observed.gauges import ChannelPosition
from swatplus_studio.observed.long import read_flow_long
from swatplus_studio.project_state import project_sensitivity_runs_dir, project_workers_dir
from swatplus_studio.runner.engine import (
    RunResult,
    inputs_fingerprint,
    next_batch_dir,
    run_batch,
)
from swatplus_studio.runner.keep import KeptOutput, check_kept, read_kept
from swatplus_studio.runner.prints import trim_print_prt
from swatplus_studio.runner.sampling import ParameterRange, step_rng
from swatplus_studio.runner.store import RunStore

__all__ = [
    "BASIN_TERMS",
    "CONFIG_NAME",
    "GAUGE_TERMS",
    "MORRIS_FILE",
    "NAME",
    "OBSERVED_FILE",
    "Response",
    "SensitivityConfig",
    "SensitivityResult",
    "finished",
    "responses",
    "run_sensitivity",
    "sensitivity_root",
    "versions",
]

NAME: Final = "sensitivity"
CONFIG_NAME: Final = "sensitivity.json"
MORRIS_FILE: Final = "morris.csv"
OBSERVED_FILE: Final = "observed_flow.csv"
# The basin_wb_aa columns read, and how the screen names them (all in mm).
BASIN_TERMS: Final = (
    ("wateryld", "Water yield"),
    ("et", "Evapotranspiration"),
    ("surq_gen", "Surface runoff"),
    ("latq", "Lateral flow"),
    ("perc", "Percolation"),
)
# The responses of each gauge channel: name, label, unit, needs observed flow.
GAUGE_TERMS: Final = (
    ("q_mean", "Mean flow", "m³/s", False),
    ("nse_daily", "NSE, daily", None, True),
    ("nse_monthly", "NSE, monthly", None, True),
    ("kge_daily", "KGE, daily", None, True),
    ("kge_monthly", "KGE, monthly", None, True),
    ("pbias", "PBIAS", "%", True),
)
Progress = Callable[[RunResult, int, int], None]


class SensitivityConfig(BaseModel):
    """One Morris screening: the parameters, the design and what each run is read for."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    project: Path
    executable: Path | tuple[str, ...]  # the SWAT+ executable, or a program and its arguments
    parameters: tuple[ParameterRange, ...] = Field(min_length=1)
    trajectories: int = Field(default=15, ge=2, le=1_000)
    delta: float = Field(default=0.2, gt=0, lt=1)
    seed: int = 123
    gauges: tuple[int, ...] = ()  # channels whose flow is read
    positions: dict[int, ChannelPosition] = Field(default_factory=dict)  # default outlet
    observed_flow: Path | None = None  # channel,date,flow of (some of) the gauges
    workers: int | None = Field(default=None, ge=1)
    timeout_s: float | None = Field(default=None, gt=0)
    keep: tuple[KeptOutput, ...] = ()  # what every run keeps (the Run screen's Keep column)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        check_kept(self.keep)
        keys = [p.key for p in self.parameters]
        if len(set(keys)) != len(keys):
            raise ValueError(f"parameter keys must be distinct: {keys}")
        if len(set(self.gauges)) != len(self.gauges):
            raise ValueError(f"gauges must be distinct: {list(self.gauges)}")
        placed = sorted(set(self.positions) - set(self.gauges))
        if placed:
            raise ValueError(f"positions of channels that are not gauges: {placed}")
        return self

    @property
    def runs(self) -> int:
        """``r (p + 1)``: the runs of the screening."""
        return self.trajectories * (len(self.parameters) + 1)

    def record(self) -> dict[str, Any]:
        """What makes two analyses the same (``sensitivity.json``), without the input files."""
        record: dict[str, Any] = json.loads(self.model_dump_json(exclude={"workers", "timeout_s"}))
        return record


@dataclass(frozen=True)
class Response:
    """One column of ``runs.csv`` the indices are computed for."""

    id: str  # "basin.wateryld", "cha033.nse_daily"
    label: str
    group: str  # "basin" or "cha033"
    unit: str | None


@dataclass(frozen=True)
class SensitivityResult:
    root: Path
    runs: int
    ok: int


def responses(config: SensitivityConfig, observed: Sequence[int] = ()) -> list[Response]:
    """The responses of ``config``: the basin terms, then each gauge's (fit only where ``observed``)."""
    found = [Response(f"basin.{term}", label, "basin", "mm") for term, label in BASIN_TERMS]
    for gauge in config.gauges:
        group = f"cha{gauge:03d}"
        for term, label, unit, needs in GAUGE_TERMS:
            if needs and gauge not in observed:
                continue
            found.append(Response(f"{group}.{term}", label, group, unit))
    return found


def versions(txtinout: Path) -> list[Path]:
    """The analyses of a project (``sensitivity/v<N>`` with a ``sensitivity.json``), newest first."""
    parent = project_sensitivity_runs_dir(Path(txtinout))
    found = []
    for folder in parent.glob("v*"):
        suffix = folder.name[1:]
        if suffix.isdigit() and (folder / CONFIG_NAME).is_file():
            found.append((int(suffix), folder))
    return [folder for _, folder in sorted(found, reverse=True)]


def finished(root: Path) -> bool:
    return (Path(root) / MORRIS_FILE).is_file()


def sensitivity_root(config: SensitivityConfig) -> Path:
    """The newest version with this analysis on these input files, else a new one (not created)."""
    wanted = _stored(config)
    for folder in versions(config.project):
        try:
            stored = json.loads((folder / CONFIG_NAME).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if stored == wanted:
            return folder
    return next_batch_dir(project_sensitivity_runs_dir(Path(config.project)))


def run_sensitivity(
    config: SensitivityConfig,
    *,
    root: Path | None = None,
    progress: Progress | None = None,
    cancel: threading.Event | None = None,
) -> SensitivityResult:
    """Run (or resume) the screening of ``config`` and write its tables (see the module docstring).

    ``cancel`` stops the runs going on with
    :class:`~swatplus_studio.runner.engine.BatchCancelledError`; the finished
    ones are kept, and calling again resumes.
    """
    from swatplus_studio.parser.txtinout import TxtInOutProject

    txtinout = Path(config.project)
    root = Path(root) if root is not None else sensitivity_root(config)
    observed = _observed(config)
    keys = [p.key for p in config.parameters]
    design = lhoat_trajectories(
        keys, config.trajectories, delta=config.delta, rng=step_rng(config.seed, f"{NAME}/morris")
    )
    sets = scale(design, config.parameters)
    outputs = RunOutputs(gauges=config.gauges, positions=config.positions, kept=config.keep)
    if config.gauges:
        graph = TxtInOutProject.read(txtinout).topology.graph()
        flows = make_extractor(graph, outputs)
        configure = configure_worker(outputs)
    else:
        flows = None

        def configure(worker: Path) -> None:
            trim_print_prt(worker, outputs.prints())

    def extract(worker: Path) -> dict[str, pd.DataFrame]:
        tables = dict(flows(worker)) if flows is not None else {}
        if flows is None:  # make_extractor reads the kept outputs too
            tables |= read_kept(worker, outputs.kept)
        tables["basin"] = _basin_terms(Path(worker) / "basin_wb_aa.txt")
        return tables

    root.mkdir(parents=True, exist_ok=True)
    (root / CONFIG_NAME).write_text(json.dumps(_stored(config), indent=2), encoding="utf-8")
    if config.observed_flow is not None:  # kept with the tables, as it was when the runs started
        copy = root / OBSERVED_FILE
        if Path(config.observed_flow).resolve() != copy.resolve():
            shutil.copyfile(config.observed_flow, copy)
    store = run_batch(
        txtinout,
        root,
        [p.parameter() for p in config.parameters],
        sets,
        executable=config.executable,
        extract=extract,
        configure=configure,
        settings=outputs.settings(),
        workers=config.workers,
        timeout=config.timeout_s,
        workers_dir=project_workers_dir(txtinout) / f"{NAME}-{root.name}",
        retry_failed=not finished(root),
        progress=progress,
        cancel=cancel,
    )
    found = responses(config, sorted(observed))
    values = _responses(store, found, observed)
    runs = store.runs()
    effects = elementary_effects(design, values.reset_index(drop=True), keys)
    indices = morris_indices(effects)
    ranked = pd.concat(
        [
            classify(group.reset_index(drop=True))
            for _, group in indices.groupby("metric", sort=False)
            if group["mu_star"].notna().any()
        ]
        or [indices.assign(group=pd.Series(dtype=str))],
        ignore_index=True,
    ).rename(columns={"metric": "response"})
    _parameters_table(config).to_csv(root / "parameters.csv", index=False)
    design.to_csv(root / "design.csv", index=False)
    table = pd.concat(
        [
            design[[TRAJECTORY, STEP]].reset_index(drop=True),
            runs.reset_index(drop=True),
            values.reset_index(drop=True),
        ],
        axis=1,
    )
    table.insert(0, "run_id", table.pop("run_id"))
    table.to_csv(root / "runs.csv", index=False)
    effects.rename(columns={"metric": "response"}).to_csv(root / "effects.csv", index=False)
    ranked.to_csv(root / MORRIS_FILE, index=False)  # last: it marks the analysis finished
    shutil.rmtree(project_workers_dir(txtinout) / f"{NAME}-{root.name}", ignore_errors=True)
    return SensitivityResult(root=root, runs=len(runs), ok=int((runs["status"] == "ok").sum()))


def _stored(config: SensitivityConfig) -> dict[str, Any]:
    """The analysis, the input files and the observed flow's content it runs on."""
    observed = None
    if config.observed_flow is not None and Path(config.observed_flow).is_file():
        observed = hashlib.sha256(Path(config.observed_flow).read_bytes()).hexdigest()
    return {
        "analysis": config.record(),
        "inputs": inputs_fingerprint(Path(config.project)),
        "observed": observed,
    }


def _observed(config: SensitivityConfig) -> dict[int, pd.Series]:
    if config.observed_flow is None:
        return {}
    found = observed_flows(read_flow_long(config.observed_flow))
    return {g: s.sort_index() for g, s in found.items() if g in config.gauges}


def _basin_terms(path: Path) -> pd.DataFrame:
    from swatplus_studio.parser.outputs.basin_wb_aa import parse_basin_wb_aa

    table = parse_basin_wb_aa(path)
    if table.empty:
        raise ValueError(f"{path}: no basin row")
    row = table.iloc[0]
    return pd.DataFrame([{term: float(row[term]) for term, _ in BASIN_TERMS}])


def _parameters_table(config: SensitivityConfig) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"key": p.key, "name": p.name, "change": p.change, "min": p.min, "max": p.max}
            for p in config.parameters
        ]
    )


def _responses(
    store: RunStore, found: Sequence[Response], observed: dict[int, pd.Series]
) -> pd.DataFrame:
    """One row per run (in run order), one column per response; NaN where a run gives none."""
    runs = store.runs()
    ok = runs.loc[runs["status"] == "ok", "run_id"].astype(int).tolist()
    basin = _by_run(store, "basin", ok)
    flow = _by_run(store, "flow", ok)
    rows = []
    for run_id in runs["run_id"].astype(int):
        row = dict.fromkeys((r.id for r in found), np.nan)
        if run_id in basin:
            for term, _ in BASIN_TERMS:
                row[f"basin.{term}"] = float(basin[run_id][term].iloc[0])
        if run_id in flow:
            for gauge, sim in flows_by_channel(flow[run_id]).items():
                row |= _gauge_terms(f"cha{gauge:03d}", sim, observed.get(gauge))
        rows.append({k: v for k, v in row.items() if k in {r.id for r in found}})
    return pd.DataFrame(rows, columns=[r.id for r in found])


def _gauge_terms(group: str, sim: pd.Series, obs: pd.Series | None) -> dict[str, float]:
    terms = {f"{group}.q_mean": float(sim.mean())}
    if obs is None:
        return terms
    try:
        pairs = paired(obs, sim)
        terms[f"{group}.pbias"] = float(pbias(pairs["obs"], pairs["sim"]))
        for step in ("daily", "monthly"):
            nse, kge = efficiencies(obs, sim, step)
            terms[f"{group}.nse_{step}"] = float(nse)
            terms[f"{group}.kge_{step}"] = float(kge)
    except ValueError:  # no common days, or a constant series: the fit stays NaN
        pass
    return terms


def _by_run(store: RunStore, name: str, runs: list[int]) -> dict[int, pd.DataFrame]:
    try:
        table = store.load(name, runs)
    except KeyError:
        return {}
    return {int(run_id): group.drop(columns="run_id") for run_id, group in table.groupby("run_id")}
