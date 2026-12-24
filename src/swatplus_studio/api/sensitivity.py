"""The Sensitivity analysis of the Run screen (``/api/sensitivity``).

* :func:`sensitivity_view`: what the screen shows: the parameters and the
  Morris design (the ones saved when the last analysis started,
  ``swatplus_studio_v1/app/settings/sensitivity_setup.json``, else :data:`STANDARD`), the
  gauges whose flow is read, where the analysis stands and the newest
  finished analysis of the project;
* :func:`plan`: the :class:`~swatplus_studio.calibration.sensitivity.SensitivityConfig`
  ``POST /api/sensitivity/start`` runs, from the screen's parameters and
  design, the executable chosen on the Run screen and the observed
  stations paired on Home (their daily flow, written to
  ``swatplus_studio_v1/app/cache/sensitivity_observed_flow.csv`` and copied into the
  analysis folder);
* :class:`SensitivityJob`: one analysis at a time, in a thread, counting
  its runs.

The analysis runs with the project's own period (Run screen), on as many
workers as a calibration (the runs at once of the Settings screen, 4 by default).
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Final, Literal

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from swatplus_studio.api.calibration_setup import parameter_catalog, standard_range, write_flow_file
from swatplus_studio.calibration.sensitivity import (
    MORRIS_FILE,
    SensitivityConfig,
    finished,
    responses,
    run_sensitivity,
    sensitivity_root,
    versions,
)
from swatplus_studio.observed.gauges import GaugeIndex
from swatplus_studio.parser.basin_graph import BasinGraph
from swatplus_studio.parser.txtinout import TxtInOutProject
from swatplus_studio.project_state import project_cache_dir, project_settings_dir
from swatplus_studio.runner.calibration_cal import ChangeType
from swatplus_studio.runner.engine import BatchCancelledError, RunResult, default_workers
from swatplus_studio.runner.keep import KeptOutput
from swatplus_studio.runner.sampling import ParameterRange

__all__ = [
    "STANDARD",
    "ScreeningRequest",
    "ScreeningView",
    "SensitivityJob",
    "plan",
    "sensitivity_view",
]

_log = logging.getLogger(__name__)

SETUP_FILE: Final = "sensitivity_setup.json"
FLOW_FILE: Final = "sensitivity_observed_flow.csv"  # copied into each analysis folder
# The parameters the screen starts with: ten that move the water balance and
# the hydrograph, with the starting ranges of the calibration's standard set.
STANDARD: Final = (
    "cn2",
    "awc",
    "esco",
    "epco",
    "perco",
    "latq_co",
    "alpha",
    "flo_min",
    "revap_co",
    "surlag",
)
JobState = Literal["idle", "running", "done", "stopped", "failed"]


class _Model(BaseModel):
    model_config = ConfigDict(
        frozen=True, extra="ignore", alias_generator=to_camel, populate_by_name=True
    )


class ScreeningParameter(_Model):
    """One parameter of the analysis and the range it is screened over."""

    key: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=64)
    obj_type: str = Field(default="", max_length=32)
    change: ChangeType
    min: float
    max: float
    abs_min: float | None = None
    abs_max: float | None = None
    units: str | None = None


class ScreeningSetup(_Model):
    parameters: tuple[ScreeningParameter, ...] = Field(min_length=1, max_length=200)
    trajectories: int = Field(default=15, ge=2, le=1_000)
    delta: float = Field(default=0.2, gt=0, lt=1)


class ScreeningRequest(ScreeningSetup):
    """Body of ``POST /api/sensitivity/start``."""


class ScreeningGauge(_Model):
    channel_id: int
    code: str
    observed: bool  # observed daily flow: the fit responses


class ScreeningJob(_Model):
    state: JobState
    done: int = 0
    ok: int = 0
    total: int = 0
    folder: str | None = None
    started_at: str | None = None
    finished_at: str | None = None
    error: str | None = None


class ScreeningResponse(_Model):
    id: str
    label: str
    group: str
    group_label: str
    unit: str | None


class ScreeningIndex(_Model):
    parameter: str
    response: str
    mu_star: float | None
    sigma: float | None
    n_ee: int
    group: str | None  # the Morris class


class ScreeningResult(_Model):
    folder: str
    finished_at: str
    runs: int
    ok: int
    trajectories: int
    delta: float
    parameters: tuple[str, ...]
    responses: tuple[ScreeningResponse, ...]
    indices: tuple[ScreeningIndex, ...]


class ScreeningView(_Model):
    setup: ScreeningSetup
    standard: tuple[ScreeningParameter, ...]
    executable: str | None
    workers: int
    gauges: tuple[ScreeningGauge, ...]
    job: ScreeningJob
    result: ScreeningResult | None


# --- the setup -------------------------------------------------------------------------------


def standard_parameters(project: TxtInOutProject) -> list[ScreeningParameter]:
    """:data:`STANDARD`, with the legal ranges of the project's ``cal_parms.cal``."""
    rows = {r["name"]: r for r in parameter_catalog(project)}
    found = []
    for name in STANDARD:
        known = standard_range(name)
        row = rows.get(name)
        if known is None or (rows and row is None):
            continue  # the project's cal_parms.cal does not have it
        change, low, high, label = known
        found.append(
            ScreeningParameter(
                key=label or name,
                name=name,
                obj_type=str(row["objType"]) if row else "hru",
                change=change,
                min=low,
                max=high,
                abs_min=_number(row["absMin"]) if row else None,
                abs_max=_number(row["absMax"]) if row else None,
                units=str(row["units"]) if row and row["units"] is not None else None,
            )
        )
    return found


def _number(value: object) -> float | None:
    return float(value) if isinstance(value, int | float) else None


def _setup_file(txtinout: Path) -> Path:
    return project_settings_dir(txtinout) / SETUP_FILE


def read_setup(project: TxtInOutProject, txtinout: Path) -> ScreeningSetup:
    """The setup saved when the last analysis started, else the standard parameters."""
    try:
        text = _setup_file(txtinout).read_text(encoding="utf-8")
        return ScreeningSetup.model_validate(json.loads(text))
    except (OSError, ValueError):  # a pydantic ValidationError is a ValueError
        return ScreeningSetup(parameters=tuple(standard_parameters(project)))


def write_setup(txtinout: Path, setup: ScreeningSetup) -> None:
    path = _setup_file(txtinout)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(setup.model_dump_json(by_alias=True, indent=2) + "\n", encoding="utf-8")


def gauges(project: TxtInOutProject, graph: BasinGraph | None) -> list[ScreeningGauge]:
    """The observed stations paired with a channel of the project (not left out on Home)."""
    index: GaugeIndex | None = project.observed
    if index is None:
        return []
    found: dict[int, ScreeningGauge] = {}
    for gauge in index.gauges:
        if gauge.extra.get("match") == "excluded" or gauge.channel_id in found:
            continue
        if graph is not None and gauge.channel_id not in graph.channels:
            continue
        found[gauge.channel_id] = ScreeningGauge(
            channel_id=gauge.channel_id, code=gauge.code, observed=gauge.daily_file is not None
        )
    return list(found.values())


# --- the plan --------------------------------------------------------------------------------


def plan(
    project: TxtInOutProject,
    txtinout: Path,
    ask: ScreeningRequest,
    *,
    executable: Path | tuple[str, ...] | None,
    graph: BasinGraph | None,
    keep: tuple[KeptOutput, ...] = (),
) -> SensitivityConfig:
    """The analysis ``ask`` describes, with its folder ready; else ``ValueError``."""
    if executable is None:
        raise ValueError("choose the SWAT+ program on the Run SWAT+ screen first")
    known = {r["name"] for r in parameter_catalog(project)}
    unknown = sorted({p.name for p in ask.parameters} - known) if known else []
    if unknown:
        raise ValueError(f"not in the project's cal_parms.cal: {', '.join(unknown)}")
    ranges = tuple(
        ParameterRange(
            name=p.name,
            change=p.change,
            min=p.min,
            max=p.max,
            label=None if p.key == p.name else p.key,
        )
        for p in ask.parameters
    )
    stations = gauges(project, graph)
    index = project.observed
    positions = {}
    if index is not None:
        positions = {
            g.channel_id: g.position
            for g in index.gauges
            if g.channel_id in {s.channel_id for s in stations} and g.position != "outlet"
        }
    config = SensitivityConfig(
        project=txtinout,
        executable=executable,
        parameters=ranges,
        trajectories=ask.trajectories,
        delta=ask.delta,
        gauges=tuple(s.channel_id for s in stations),
        positions=positions,
        keep=keep,
    )
    observed = [s.channel_id for s in stations if s.observed]
    if index is not None and observed:
        path = project_cache_dir(txtinout) / FLOW_FILE
        try:
            write_flow_file(index, observed, path)
        except (OSError, ValueError):  # no readable daily flow: the mean flows only
            pass
        else:
            config = config.model_copy(update={"observed_flow": path})
    write_setup(txtinout, ScreeningSetup.model_validate(ask.model_dump()))
    return config


# --- the job ---------------------------------------------------------------------------------


def _now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


class SensitivityJob:
    """Runs one analysis in a thread; one at a time."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._status = ScreeningJob(state="idle")
        self._cancel = threading.Event()

    def status(self) -> ScreeningJob:
        with self._lock:
            return self._status

    def running(self) -> bool:
        return self.status().state == "running"

    def start(
        self,
        config: SensitivityConfig,
        *,
        on_end: Callable[[ScreeningJob], None] | None = None,
    ) -> bool:
        """Run ``config``; False when an analysis runs already.

        ``on_end`` gets the analysis' last status, however it ended (the
        server keeps it in the project's record); an exception it raises is
        logged.
        """
        root = sensitivity_root(config)
        with self._lock:
            if self._status.state == "running":
                return False
            self._cancel = threading.Event()
            self._status = ScreeningJob(
                state="running", total=config.runs, folder=root.as_posix(), started_at=_now()
            )
            cancel = self._cancel
        thread = threading.Thread(
            target=self._run, args=(config, root, cancel, on_end), daemon=True
        )
        thread.start()
        return True

    def stop(self) -> ScreeningJob:
        """Ask the analysis to stop; its runs going on are killed within a second."""
        with self._lock:
            if self._status.state == "running":
                self._cancel.set()
            return self._status

    def _progress(self, result: RunResult, ok: int, total: int) -> None:
        del result
        with self._lock:
            done = min(total, self._status.done + 1)
            self._status = self._status.model_copy(update={"done": done, "ok": ok, "total": total})

    def _finish(self, state: JobState, error: str | None = None) -> None:
        with self._lock:
            update: dict[str, object] = {"state": state, "finished_at": _now(), "error": error}
            if state == "done":
                update["done"] = self._status.total
            self._status = self._status.model_copy(update=update)

    def _run(
        self,
        config: SensitivityConfig,
        root: Path,
        cancel: threading.Event,
        on_end: Callable[[ScreeningJob], None] | None = None,
    ) -> None:
        try:
            run_sensitivity(config, root=root, progress=self._progress, cancel=cancel)
        except BatchCancelledError:
            self._finish("stopped")
        except Exception as exc:  # the screen shows why the analysis ended
            _log.exception("sensitivity analysis in %s failed", root)
            self._finish("failed", str(exc))
        else:
            self._finish("done")
        if on_end is not None:
            try:
                on_end(self.status())
            except Exception:  # keeping the record must not change how the analysis ended
                _log.warning("could not keep the analysis in the project's record", exc_info=True)


# --- the view --------------------------------------------------------------------------------


def latest_result(txtinout: Path, stations: list[ScreeningGauge]) -> ScreeningResult | None:
    """The newest finished analysis of the project, read from its folder."""
    for root in versions(txtinout):
        if not finished(root):
            continue
        try:
            return _result(root, stations)
        except (OSError, ValueError, KeyError) as exc:
            _log.warning("cannot read the sensitivity analysis in %s: %s", root, exc)
    return None


def result_summary(root: Path, stations: list[ScreeningGauge]) -> dict[str, object]:
    """What a finished analysis gave, for the project's record.

    For each response (a variable at a station, named by ``stations``),
    the parameters from the most to the least influential, each with its mu* (rounded to three
    significant digits) and its Morris class. Empty when the analysis did
    not finish.
    """
    if not finished(root):
        return {}
    result = _result(root, stations)
    by_response: dict[str, list[ScreeningIndex]] = {}
    for index in result.indices:
        if index.mu_star is not None:
            by_response.setdefault(index.response, []).append(index)
    responses = []
    for response in result.responses:
        ranked = sorted(by_response.get(response.id, []), key=lambda i: -(i.mu_star or 0.0))
        if not ranked:
            continue
        label = (
            f"{response.group_label}: {response.label}" if response.group_label else response.label
        )
        responses.append(
            {
                "response": label,
                "ranking": [
                    {
                        "parameter": i.parameter,
                        "mu_star": float(f"{i.mu_star:.3g}"),
                        "class": i.group,
                    }
                    for i in ranked
                ],
            }
        )
    return {"runs": result.runs, "runs_ok": result.ok, "responses": responses}


def _result(root: Path, stations: list[ScreeningGauge]) -> ScreeningResult:
    stored = json.loads((root / "sensitivity.json").read_text(encoding="utf-8"))
    config = SensitivityConfig.model_validate(stored["analysis"])
    runs = pd.read_csv(root / "runs.csv")
    morris = pd.read_csv(root / MORRIS_FILE)
    observed = [
        g for g in config.gauges if config.observed_flow is not None and _has_fit(morris, g)
    ]
    codes = {s.channel_id: s.code for s in stations}
    found = [
        r
        for r in responses(config, observed)
        if morris.loc[morris["response"] == r.id, "mu_star"].notna().any()
    ]
    indices = [
        ScreeningIndex(
            parameter=str(row.parameter),
            response=str(row.response),
            mu_star=None if pd.isna(row.mu_star) else float(row.mu_star),
            sigma=None if pd.isna(row.sigma) else float(row.sigma),
            n_ee=int(row.n_ee),
            group=None if pd.isna(row.group) else str(row.group),
        )
        for row in morris.itertuples(index=False)
    ]
    when = dt.datetime.fromtimestamp((root / MORRIS_FILE).stat().st_mtime).astimezone()
    return ScreeningResult(
        folder=root.as_posix(),
        finished_at=when.isoformat(timespec="seconds"),
        runs=len(runs),
        ok=int((runs["status"] == "ok").sum()),
        trajectories=config.trajectories,
        delta=config.delta,
        parameters=tuple(p.key for p in config.parameters),
        responses=tuple(
            ScreeningResponse(
                id=r.id,
                label=r.label,
                group=r.group,
                group_label=_group_label(r.group, codes),
                unit=r.unit,
            )
            for r in found
        ),
        indices=tuple(indices),
    )


def _has_fit(morris: pd.DataFrame, gauge: int) -> bool:
    return bool((morris["response"] == f"cha{gauge:03d}.nse_daily").any())


def _group_label(group: str, codes: dict[int, str]) -> str:
    if group == "basin":
        return "Basin water balance (average annual)"
    channel = int(group[3:])
    code = codes.get(channel)
    return f"Gauge {code} ({group})" if code else f"Channel {group}"


def sensitivity_view(
    project: TxtInOutProject,
    txtinout: Path,
    job: SensitivityJob,
    *,
    executable: Path | tuple[str, ...] | None,
    graph: BasinGraph | None,
) -> ScreeningView:
    stations = gauges(project, graph)
    return ScreeningView(
        setup=read_setup(project, txtinout),
        standard=tuple(standard_parameters(project)),
        executable=None
        if executable is None
        else str(executable)
        if isinstance(executable, Path)
        else " ".join(executable),
        workers=default_workers(),
        gauges=tuple(stations),
        job=job.status(),
        result=latest_result(txtinout, stations),
    )
