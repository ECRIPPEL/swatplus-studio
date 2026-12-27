"""The Validation screen's routes: what can be validated, and the validation job.

* ``GET /api/validation``: the models (the last run and each calibrated
  model, by the Evaluation's source ids, with the years each was fitted
  on or printed and a period proposed for it), the years the weather
  record covers, the Run screen's time step, print.prt choices and Keep
  options (where the validation's own outputs start), the SWAT+
  executable and the job.
* ``POST /api/validation/start``: run a model over a period
  (:mod:`swatplus_studio.validation`), with the screen's outputs; its
  validation years may not overlap the model's. A stopped validation
  started again with the same choices resumes in its folder.
* ``GET /api/validation/job``, ``POST /api/validation/stop``.
"""

from __future__ import annotations

import datetime
import json
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from swatplus_studio.api.common import ProjectSource, json_only, no_project_open
from swatplus_studio.api.run_keep import keep_options, kept_outputs, read_run_keep
from swatplus_studio.api.run_routes import (
    _PrintObjectBody,
    _PrintOptionsBody,
    _read_run_draft,
    in_state,
)
from swatplus_studio.api.validation_job import ValidationJobStatus
from swatplus_studio.calibration.postprocess import read_models
from swatplus_studio.observed.gauges import check_channels
from swatplus_studio.parser.outputs.series import series_cache_dir
from swatplus_studio.parser.txtinout import TxtInOutProject
from swatplus_studio.project_record import note_analysis
from swatplus_studio.project_state import project_validation_runs_dir, project_workers_dir
from swatplus_studio.runner.project_run import (
    PrintObject,
    PrintOptions,
    read_run_setup,
    remembered_executable,
)
from swatplus_studio.runner.sampling import ParameterRange
from swatplus_studio.validation import (
    LAST_RUN,
    SPEC_NAME,
    VALIDATED_PREFIX,
    ValidationPeriod,
    ValidationSpec,
    calibrated_sets,
    merged_kept,
    new_validation_dir,
    postprocess_validation,
)

if TYPE_CHECKING:
    from swatplus_studio.api.server import _OpenProject

__all__ = ["register_validation_routes"]

_PATH = "/api/validation"
_WARMUP = 2  # the warm-up years proposed


class _PeriodBody(BaseModel):
    model_config = ConfigDict(extra="ignore", alias_generator=to_camel, populate_by_name=True)

    start: datetime.date
    end: datetime.date
    warmup_years: int = Field(ge=0, le=100)


class _StartRequest(BaseModel):
    """Body of ``POST /api/validation/start``."""

    model_config = ConfigDict(extra="ignore")

    model: str = Field(min_length=1, max_length=100)
    period: _PeriodBody
    outputs: list[_PrintObjectBody] = Field(max_length=500)
    options: _PrintOptionsBody


def weather_record(project: TxtInOutProject) -> tuple[datetime.date, datetime.date] | None:
    """The years of the first precipitation file (``pcp.cli``); None when it cannot be read.

    SWAT+ generates the weather of any day outside a file's record, so a
    validation there runs, on generated weather.
    """
    from swatplus_studio.parser.inputs.weather_series import read_weather_series

    cli = project.pcp_cli
    if cli is None or not cli.filenames:
        return None
    series = read_weather_series(Path(project.folder) / cli.filenames[0])
    if series is None or not len(series.years):
        return None
    return datetime.date(series.years[0], 1, 1), datetime.date(series.years[-1], 12, 31)


def propose(
    window: tuple[datetime.date, datetime.date],
    record: tuple[datetime.date, datetime.date] | None,
) -> dict[str, Any]:
    """A period for a model fitted on ``window``: the years after it, else the years before.

    The warm-up may fall on the model's years; the validation years never do.
    """
    first_after = window[1].year + 1
    if record is None or first_after <= record[1].year:
        last = record[1].year if record is not None else first_after + 4
        start, end = datetime.date(first_after - _WARMUP, 1, 1), datetime.date(last, 12, 31)
    else:
        last_before = window[0].year - 1
        first = record[0].year
        start, end = datetime.date(first, 1, 1), datetime.date(last_before, 12, 31)
        if last_before - first + 1 <= _WARMUP:  # no year before either: after, past the record
            start = datetime.date(first_after - _WARMUP, 1, 1)
            end = datetime.date(first_after + 4, 12, 31)
    return {"start": start.isoformat(), "end": end.isoformat(), "warmupYears": _WARMUP}


def _window(
    meta: Mapping[str, Any], fallback: tuple[datetime.date, datetime.date]
) -> tuple[datetime.date, datetime.date]:
    raw = meta.get("window") or {}
    try:
        start = datetime.date.fromisoformat(str(raw.get("start")))
        end = datetime.date.fromisoformat(str(raw.get("end")))
    except ValueError:
        return fallback
    return start, end


def overlap_text(model: Mapping[str, Any], period: ValidationPeriod) -> str | None:
    """Why a validation of ``model`` over ``period`` is refused, or None: its years overlap the model's."""
    start = datetime.date.fromisoformat(model["window"]["start"])
    end = datetime.date.fromisoformat(model["window"]["end"])
    if period.compared_start <= end and period.end >= start:
        what = "the last run's period" if model["id"] == LAST_RUN else "the calibration period"
        return (
            f"Validation can't overlap {what} ({start.year} to {end.year}). "
            "Choose years before or after it."
        )
    return None


def models(
    project: TxtInOutProject, txtinout: Path, record: tuple[datetime.date, datetime.date] | None
) -> list[dict[str, Any]]:
    """The last run and each calibrated model, with their windows and the period proposed."""
    setup = read_run_setup(txtinout)
    printed = (datetime.date(setup.start.year + setup.warmup_years, 1, 1), setup.end)
    found = [
        {
            "id": LAST_RUN,
            "label": "Last run (Run SWAT+)",
            "runs": 1,
            "window": {"start": printed[0].isoformat(), "end": printed[1].isoformat()},
            "proposed": propose(printed, record),
        }
    ]
    for meta in read_models(series_cache_dir(txtinout)):
        window = _window(meta, printed)
        found.append(
            {
                "id": str(meta["id"]),
                "label": str(meta.get("label", meta["id"])),
                "runs": int(meta.get("accepted") or 0),
                "window": {"start": window[0].isoformat(), "end": window[1].isoformat()},
                "proposed": propose(window, record),
            }
        )
    return found


def _run_outputs(txtinout: Path) -> tuple[list[dict[str, Any]], dict[str, Any], int]:
    """The Run screen's print.prt rows (with Keep), options and time step: its draft, else the files."""
    setup = read_run_setup(txtinout)
    draft = _read_run_draft(txtinout)
    kept = read_run_keep(txtinout)
    if draft is not None:
        rows = [dict(r) for r in draft.get("outputs", [])]
        options = dict(draft.get("options") or {})
        step = int(draft.get("step") or setup.step)
    else:
        rows = [o.model_dump() for o in setup.outputs]
        options = {
            "csvout": setup.options.csvout,
            "cropYld": setup.options.crop_yld,
            "mgtout": setup.options.mgtout,
            "hydcon": setup.options.hydcon,
            "fdcout": setup.options.fdcout,
        }
        step = setup.step
    for row in rows:
        row.setdefault(
            "keep", kept.get(row["name"], {"variables": "all", "objects": "all", "kept": True})
        )
    return rows, options, step


def paired_gauges(project: TxtInOutProject) -> tuple[tuple[int, ...], dict[int, str]]:
    """The channels of the stations paired on Home, and where along them (inlet, middle)."""
    index = project.observed
    if index is None:
        return (), {}
    try:
        names = check_channels(index.gauges, project).names
    except ValueError:
        return (), {}
    channels: set[int] = set()
    positions: dict[int, str] = {}
    for gauge in index.gauges:
        if gauge.code not in names:
            continue
        channels.add(gauge.channel_id)
        if gauge.channel_position in ("inlet", "middle"):
            positions[gauge.channel_id] = gauge.channel_position
    return tuple(sorted(channels)), positions


def _resumable(runs_dir: Path, spec: ValidationSpec, cache_dir: Path) -> Path | None:
    """The newest validation folder that ran ``spec`` and did not end: started again, it resumes."""
    wanted = json.loads(spec.model_dump_json())
    folders = sorted(
        (p for p in runs_dir.glob("v*") if p.name[1:].isdigit()),
        key=lambda p: int(p.name[1:]),
        reverse=True,
    )
    for folder in folders:
        try:
            stored = json.loads((folder / SPEC_NAME).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if stored == wanted and not (cache_dir / f"{VALIDATED_PREFIX}{folder.name}.json").is_file():
            return folder
        break  # only the newest can be resumed
    return None


def register_validation_routes(app: FastAPI, *, current: _OpenProject) -> None:
    """Add the Validation routes to the server's ``app``."""

    def busy() -> str | None:
        if current.validation.running():
            return "a validation is running already"
        if current.run.running():
            return "SWAT+ is running in this project (Run screen): wait for it to end"
        if current.calibration.running():
            return "a calibration block is running in this project: wait for it to end"
        if current.sensitivity.running():
            return "a sensitivity analysis is running in this project: wait for it to end"
        return None

    def job_view() -> dict[str, Any]:
        return current.validation.status().model_dump(by_alias=True)

    @app.get(_PATH)
    def _validation() -> JSONResponse:
        started = current.app
        if started is None:
            return no_project_open(_PATH)
        project: TxtInOutProject = started.state.project
        source: ProjectSource = started.state.source
        txtinout = source.path
        try:
            record = weather_record(project)
            rows, options, step = _run_outputs(txtinout)
            found = models(project, txtinout, record)
        except (OSError, ValueError) as exc:
            detail = f"cannot read time.sim and print.prt: {exc}"
            return JSONResponse(status_code=422, content={"detail": detail})
        try:
            graph = started.state.basin_graph()
        except Exception:  # names are a nicety: no graph, no object lists
            graph = None
        printed = {row["name"] for row in rows}
        keep = {name: c for name, c in keep_options(project, graph).items() if name in printed}
        executable = remembered_executable(txtinout)
        return JSONResponse(
            content={
                "setup": {
                    "models": found,
                    "simulated": None
                    if record is None
                    else {"start": record[0].isoformat(), "end": record[1].isoformat()},
                    "step": step,
                    "outputs": rows,
                    "options": options,
                    "keepOptions": keep,
                    "executable": None if executable is None else str(executable),
                },
                "job": job_view(),
            }
        )

    @app.get(f"{_PATH}/job")
    def _validation_job() -> JSONResponse:
        return JSONResponse(content=job_view())

    @app.post(f"{_PATH}/stop")
    async def _stop_validation(request: Request) -> JSONResponse:
        refused = json_only(request)
        if refused is not None:
            return refused
        return JSONResponse(content=current.validation.stop().model_dump(by_alias=True))

    @app.post(f"{_PATH}/start")
    async def _start_validation(request: Request) -> JSONResponse:
        refused = json_only(request)
        if refused is not None:
            return refused
        started = current.app
        if started is None:
            return no_project_open(f"{_PATH}/start")
        reason = busy()
        if reason is not None:
            return JSONResponse(status_code=409, content={"detail": reason})
        try:
            ask = _StartRequest.model_validate(await request.json())
            period = ValidationPeriod(
                start=ask.period.start, end=ask.period.end, warmup_years=ask.period.warmup_years
            )
        except ValueError as exc:
            return JSONResponse(status_code=422, content={"detail": str(exc)})
        project: TxtInOutProject = started.state.project
        source: ProjectSource = started.state.source
        txtinout = source.path
        executable = remembered_executable(txtinout)
        if executable is None:
            detail = "Choose the SWAT+ program on the Run screen first."
            return JSONResponse(status_code=422, content={"detail": detail})
        cache_dir = series_cache_dir(txtinout)
        try:
            found = {m["id"]: m for m in models(project, txtinout, weather_record(project))}
            model = found.get(ask.model)
            if model is None:
                raise ValueError(f"no model {ask.model!r} to validate")
            overlap = overlap_text(model, period)
            if overlap is not None:
                raise ValueError(overlap)
            parameters: tuple[ParameterRange, ...] = ()
            sets: tuple[dict[str, float], ...] = ({},)
            if ask.model != LAST_RUN:
                meta = next(m for m in read_models(cache_dir) if m["id"] == ask.model)
                parameters, sets = calibrated_sets(meta)
            rows = [o.model_dump() for o in ask.outputs]
            choices = {o.name: o.keep.model_dump() for o in ask.outputs if o.keep is not None}
            gauges, positions = paired_gauges(project)
            _, _, step = _run_outputs(txtinout)
            spec = ValidationSpec(
                model=ask.model,
                model_label=str(model["label"]),
                project=txtinout,
                executable=executable,
                period=period,
                step=step,
                parameters=parameters,
                sets=sets,
                gauges=gauges,
                positions=positions,
                outputs=tuple(PrintObject.model_validate(r) for r in rows),
                options=PrintOptions.model_validate(ask.options.model_dump()),
                kept=merged_kept(kept_outputs(rows, choices)),
            )
        except (OSError, ValueError, StopIteration) as exc:
            return JSONResponse(status_code=422, content={"detail": str(exc)})
        runs_dir = project_validation_runs_dir(txtinout)
        root = _resumable(runs_dir, spec, cache_dir) or new_validation_dir(runs_dir)
        pool = project_workers_dir(txtinout) / f"validation-{root.name}"
        graph = started.state.basin_graph()
        names = {c.id: c.name for c in graph.channels.values()} if graph is not None else {}

        def after() -> str:
            meta = postprocess_validation(
                spec, root, cache_dir=cache_dir, channel_names=names, workers_dir=pool
            )
            return str(meta["id"])

        def keep(status: ValidationJobStatus) -> None:
            note_analysis(
                txtinout,
                "validations",
                {
                    "id": root.name,
                    "folder": in_state(txtinout, root),
                    "model": spec.model,
                    "model_label": spec.model_label,
                    "period": spec.period.model_dump(mode="json"),
                    "runs": len(spec.sets),
                    "status": status.state,
                    "ok": status.ok,
                    "source": status.source,
                    "error": status.message,
                },
            )

        if not current.validation.start(
            spec, root, workers_dir=pool, graph=graph, after=after, on_end=keep
        ):
            return JSONResponse(
                status_code=409, content={"detail": "a validation is running already"}
            )
        return JSONResponse(status_code=202, content=job_view())
