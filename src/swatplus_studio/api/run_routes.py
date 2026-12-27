"""The routes that run SWAT+: Run SWAT+, the calibration blocks and the sensitivity analysis.

The setup and status of a run (``/api/run*``), a calibration block's job
(``/api/calibration/job|start|stop``) and a sensitivity analysis
(``/api/sensitivity*``), with what they read and write in the project. The
calibration's views (``/api/calibration``, setup, options...) are the open
project's app's.
"""

from __future__ import annotations

import asyncio
import datetime
import json
import logging
import re
import shutil
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Literal

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from swatplus_studio.api.calibration import block_summary
from swatplus_studio.api.calibration_job import CalibrationJob, JobStatus
from swatplus_studio.api.calibration_options import (
    read_options,
)
from swatplus_studio.api.calibration_setup import (
    ET_FILE,
    FLOW_FILE,
    SCALES,
    app_root,
    build_config,
    build_iterations,
    keep_started,
    new_app_root,
    read_setup,
    setup_issues,
    setup_view,
    write_flow_file,
    write_setup,
)
from swatplus_studio.api.common import (
    Llm,
    ProjectSource,
    json_only,
    no_project_open,
)
from swatplus_studio.api.et import (
    observed_et_file,
)
from swatplus_studio.api.run_keep import keep_options, kept_outputs, read_run_keep, write_run_keep
from swatplus_studio.api.sensitivity import (
    ScreeningJob,
    ScreeningRequest,
    gauges,
    result_summary,
    sensitivity_view,
)
from swatplus_studio.api.sensitivity import plan as sensitivity_plan
from swatplus_studio.calibration.config import CalibrationConfig
from swatplus_studio.calibration.driver import CONFIG_NAME, step_names, workers_dir
from swatplus_studio.calibration.postprocess import (
    last_step,
    postprocess,
)
from swatplus_studio.calibration.results import read_calibration, read_stored_config
from swatplus_studio.calibration.sensitivity import SensitivityConfig
from swatplus_studio.parser.basin_graph import BasinGraph
from swatplus_studio.parser.outputs.series import series_cache_dir
from swatplus_studio.parser.txtinout import TxtInOutProject
from swatplus_studio.project_record import note_analysis, note_run
from swatplus_studio.project_state import (
    project_settings_dir,
    project_state_dir,
)
from swatplus_studio.runner.keep import KeptOutput
from swatplus_studio.runner.model_options import (
    option_views,
    precipitation_steps,
    read_model_options,
    unmet,
    write_model_options,
)
from swatplus_studio.runner.project_run import (
    RunSetup,
    RunStatus,
    SwatExecutable,
    editor_executables_folder,
    executable_revision,
    find_executables,
    read_run_setup,
    remember_executable,
    remembered_executable,
    setup_from_choice,
    write_run_setup,
)

if TYPE_CHECKING:
    from swatplus_studio.api.server import _OpenProject

_LOG = logging.getLogger(__name__)


class _KeepBody(BaseModel):
    """The Keep of one print.prt row: "all", or the names chosen."""

    model_config = ConfigDict(extra="ignore")

    variables: Literal["all"] | list[Annotated[str, Field(max_length=64)]] = Field(
        default="all", max_length=500
    )
    objects: Literal["all"] | list[Annotated[str, Field(max_length=64)]] = Field(
        default="all", max_length=50_000
    )
    kept: bool = True  # false: printed for Run SWAT+ only, not kept by the runs of a batch


class _PrintObjectBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str = Field(min_length=1, max_length=64)
    daily: bool
    monthly: bool
    yearly: bool
    avann: bool
    keep: _KeepBody | None = None  # the Keep column: what each run of a batch keeps


class _PrintOptionsBody(BaseModel):
    model_config = ConfigDict(extra="ignore", alias_generator=to_camel, populate_by_name=True)

    csvout: bool
    crop_yld: bool
    mgtout: bool
    hydcon: bool
    fdcout: bool


class _CalibrationStartRequest(BaseModel):
    """Body of ``POST /api/calibration/start``: the block (step) to run, ``iteration1/morris``."""

    model_config = ConfigDict(extra="ignore")

    block: str = Field(min_length=1, max_length=100)


def in_state(txtinout: Path, folder: Path) -> str:
    """``folder`` as the project's record names it: under ``swatplus_studio_v1/`` when it is there."""
    try:
        return Path(folder).relative_to(project_state_dir(txtinout)).as_posix()
    except ValueError:
        return Path(folder).name


def _results(summary: Callable[[], Mapping[str, Any]], state: str) -> dict[str, Any]:
    """What a finished calibration block or analysis gave, for the record; else nothing."""
    if state != "done":
        return {}
    try:
        return {"results": dict(summary())}
    except Exception:  # the record keeps how it ended even when its results cannot be read
        _LOG.warning("cannot summarise the results for the project's record", exc_info=True)
        return {}


def ran_with(config: CalibrationConfig | SensitivityConfig) -> dict[str, str | None]:
    """The executable a calibration or an analysis runs (its file name) and its revision."""
    command = config.executable
    program = Path(command if isinstance(command, Path) else command[0]).name
    return {"executable": program, "swatplus_revision": executable_revision(program)}


def _calibration_executable(txtinout: Path) -> Path | tuple[str, ...] | None:
    """The SWAT+ executable the calibration runs: the one chosen on the Run screen."""
    return remembered_executable(txtinout)


def postprocess_calibration(
    config: CalibrationConfig, root: Path, txtinout: Path, graph: BasinGraph | None
) -> None:
    """The calibrated model of a finished calibration, for the Evaluation (its parquet cache)."""
    names = {c.id: c.name for c in graph.channels.values()} if graph is not None else {}
    postprocess(
        config,
        root,
        cache_dir=series_cache_dir(txtinout),
        channel_names=names,
        workers_dir=workers_dir(config, root),
    )


def chain_of(config: CalibrationConfig, block: str) -> tuple[str, ...]:
    """The blocks a start at ``block`` runs: it and every one after it, up to the last."""
    steps = step_names(config)
    return steps[steps.index(block) : steps.index(last_step(config)) + 1]


def _calibration_plan(
    project: TxtInOutProject, txtinout: Path, block: str, graph: BasinGraph | None = None
) -> tuple[CalibrationConfig, Path]:
    """The configuration and folder ``block`` runs with, once it may run; else ``ValueError``.

    The calibration set up on the screen runs in the newest
    ``swatplus_studio_v1/runs/calibration/v<N>``, or in a new one for the first block and
    after "new calibration". What the blocks that ran used is kept
    (:func:`keep_started`); the block must be the next one: the one before
    it finished, and after a calibration with at least two accepted sets to
    narrow the ranges from. The folder gets its ``calibration.json`` and
    observed flow here, so the screen shows the calibration at once.
    """
    saved = read_setup(txtinout)
    view = setup_view(project, txtinout, saved, graph=graph)
    method = read_options(txtinout).effective
    executable = _calibration_executable(txtinout)
    if executable is None:
        raise ValueError(
            "choose the SWAT+ executable on the Run screen first: the calibration runs the one "
            "chosen there"
        )
    root = None if saved.new_calibration else app_root(txtinout)
    if root is None:
        root = new_app_root(txtinout)
    stored = read_stored_config(root) if (root / CONFIG_NAME).is_file() else None
    record = read_calibration(stored, root) if stored is not None else None
    statuses: dict[str, str] = {}
    narrowed: dict[str, bool] = {}
    for it in record.iterations if record is not None else ():
        for step in (it.morris, it.runs):
            if step is not None:
                statuses[step.name] = step.status
        narrowed[it.runs.name] = it.ranges is not None
    started = {name for name, status in statuses.items() if status != "waiting"}
    if stored is not None and started:
        # The data and criteria are locked once a block ran; the scales not run yet follow the setup.
        config = keep_started(stored, build_iterations(view, method), started)
    else:
        config = build_config(
            view,
            method,
            txtinout=txtinout,
            executable=executable,
            flow_file=root / FLOW_FILE,
            et_file=root / ET_FILE,
        ).model_copy(update={"keep": _kept_for_batches(txtinout)})
    steps = step_names(config)
    if block not in steps:
        raise ValueError(f"unknown block {block!r}; the blocks are {list(steps)}")
    index = steps.index(block)
    if statuses.get(block) == "finished":
        raise ValueError(f"block {index + 1} has finished already")
    if index > 0:
        before = steps[index - 1]
        if statuses.get(before) != "finished":
            raise ValueError(f"block {index + 1} opens when block {index} has finished")
        if before.endswith("/runs") and not narrowed.get(before, False):
            raise ValueError(
                f"block {index} accepted fewer than two parameter sets, so block {index + 1} has "
                "no ranges to start from: widen the ranges or the acceptance limits (Settings) "
                "and start a new calibration"
            )
    # The blocks run on to the last one with this setup, frozen at the start:
    # the scales of the sensitivity blocks still to come are checked now.
    screenings = [f"iteration{i}/morris" for i in (1, 2, 3)]
    for later in chain_of(config, block):
        if later in screenings and steps.index(later) > 0:
            issues = setup_issues(view, SCALES[screenings.index(later)])
            if issues:
                raise ValueError(f"block {steps.index(later) + 1}: " + " ".join(issues))
    if project.observed is None:
        raise ValueError("import the observed streamflow on Home first")
    if not Path(config.observed.flow).is_file() or not started:
        write_flow_file(project.observed, config.gauges.all, Path(config.observed.flow))
    if config.observed.et is not None and (not Path(config.observed.et).is_file() or not started):
        kept = observed_et_file(txtinout)
        if kept is None:
            raise ValueError("import the observed ET on Home first, or turn ET off")
        Path(config.observed.et).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(kept, config.observed.et)
    root.mkdir(parents=True, exist_ok=True)
    (root / CONFIG_NAME).write_text(config.model_dump_json(indent=2), encoding="utf-8")
    if saved.new_calibration:
        write_setup(txtinout, saved.model_copy(update={"new_calibration": False}))
    return config, root


# A calibration started on the screen: ``runs/calibration/v<N>``.
SCREEN_CALIBRATION = re.compile(r"v\d+")


def with_job(view: Any, root: Path, job: CalibrationJob | None) -> Any:
    """A calibration started on the screen runs only while its job does: a "running" step
    whose job ended is stopped, and the block its job just started is running."""
    if job is None or not SCREEN_CALIBRATION.fullmatch(root.name):
        return view
    status = job.status()
    here = status.state == "running" and status.root == root.as_posix()

    def fix(block: Any) -> Any:
        if here and block.id == status.block and block.status == "waiting":
            return block.model_copy(update={"status": "running"})
        if not here and block.status == "running":
            return block.model_copy(update={"status": "stopped"})
        return block

    return view.model_copy(update={"blocks": tuple(fix(b) for b in view.blocks)})


class _RunChoice(BaseModel):
    """The Run screen's choices: the period, the time step, the model options and the prints."""

    model_config = ConfigDict(extra="ignore", alias_generator=to_camel, populate_by_name=True)

    start: datetime.date
    end: datetime.date
    warmup_years: int = Field(ge=0, le=100)
    outputs: list[_PrintObjectBody] = Field(max_length=500)
    options: _PrintOptionsBody
    step: int | None = Field(default=None, ge=0, le=1440)  # no step: the one of time.sim
    model_options: dict[str, str] = Field(default_factory=dict, max_length=50)


class _RunRequest(_RunChoice):
    """Body of ``POST /api/run``: the executable and the choices to write and run."""

    executable: str = Field(min_length=1, max_length=1000)


class _RunDraft(_RunChoice):
    """Body of ``POST /api/run/draft``: the Run screen as it is, the executable if one is chosen."""

    executable: str | None = Field(default=None, max_length=1000)


# The Run screen as the user left it, kept until SWAT+ runs (its files then hold it).
_RUN_DRAFT = "run_setup.json"


def _run_draft_path(txtinout: Path) -> Path:
    return project_settings_dir(txtinout) / _RUN_DRAFT


def _write_run_draft(txtinout: Path, draft: _RunDraft) -> None:
    """Keep the draft in the project's settings; the executable goes to the user's own folder.

    A program is never kept in the project folder (a project may come
    from someone else): the chosen one is remembered as the Run button
    does, for this user and project.
    """
    if draft.executable and Path(draft.executable).is_file():
        remember_executable(txtinout, Path(draft.executable))
    write_run_keep(txtinout, [o.model_dump(mode="json") for o in draft.outputs])
    path = _run_draft_path(txtinout)
    path.parent.mkdir(parents=True, exist_ok=True)
    body = draft.model_dump(mode="json", by_alias=True, exclude={"executable"})
    path.write_text(json.dumps(body, indent=2) + "\n", encoding="utf-8")


def _kept_for_batches(txtinout: Path) -> tuple[KeptOutput, ...]:
    """What a sensitivity analysis or a calibration started now keeps of every run.

    The rows the Run screen prints (its draft, else ``print.prt``) with
    their Keep choice; see :func:`~swatplus_studio.api.run_keep.kept_outputs`.
    """
    draft = _read_run_draft(txtinout)
    if draft is not None:
        rows: list[dict[str, Any]] = list(draft["outputs"])
    else:
        try:
            rows = [o.model_dump() for o in read_run_setup(txtinout).outputs]
        except (OSError, ValueError):
            return ()
    return kept_outputs(rows, read_run_keep(txtinout))


def _read_run_draft(txtinout: Path) -> dict[str, Any] | None:
    """The kept draft as the screen sends it (camelCase), or None when there is none or it is unreadable."""
    try:
        body = json.loads(_run_draft_path(txtinout).read_text(encoding="utf-8"))
        draft = _RunDraft.model_validate(body)
    except (OSError, ValueError):
        return None
    return draft.model_dump(mode="json", by_alias=True, exclude={"executable"})


def _run_setup_view(
    setup: RunSetup,
    executables: Sequence[SwatExecutable],
    revision: str | None,
    txtinout: Path | None = None,
) -> dict[str, Any]:
    """The Run tab's starting point: executables, period, time step, model options, warm-up, prints."""
    return {
        "step": setup.step,
        "modelOptions": [] if txtinout is None else option_views(txtinout),
        "precipitation": []
        if txtinout is None
        else [{"file": f, "tstep": s} for f, s in sorted(precipitation_steps(txtinout).items())],
        "executables": [
            {"path": str(e.path), "label": e.label, "revision": e.revision} for e in executables
        ],
        "executable": str(executables[0].path) if executables else None,
        "projectRevision": revision,
        "start": setup.start.isoformat(),
        "end": setup.end.isoformat(),
        "warmupYears": setup.warmup_years,
        "outputs": [o.model_dump() for o in setup.outputs],
        "options": {
            "csvout": setup.options.csvout,
            "cropYld": setup.options.crop_yld,
            "mgtout": setup.options.mgtout,
            "hydcon": setup.options.hydcon,
            "fdcout": setup.options.fdcout,
        },
    }


def _run_status_view(status: RunStatus) -> dict[str, Any]:
    return {
        "state": status.state,
        "year": status.year,
        "yearIndex": status.year_index,
        "years": status.years,
        "fraction": status.fraction,
        "startedAt": status.started_at,
        "finishedAt": status.finished_at,
        "log": list(status.log),
        "error": status.error,
    }


def _ask_executable() -> str | None:
    """The SWAT+ executable chosen in this machine's file dialog, or None when cancelled."""
    import tkinter
    from tkinter import filedialog

    root = tkinter.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    editor = editor_executables_folder()
    try:
        chosen = filedialog.askopenfilename(
            title="SWAT+ Studio: choose the SWAT+ executable",
            filetypes=[("Programs", "*.exe"), ("All files", "*.*")],
            initialdir=str(editor) if editor is not None else None,
        )
    finally:
        root.destroy()
    return chosen or None


def register_run_routes(
    app: FastAPI,
    *,
    current: _OpenProject,
    llm: Llm,
    project_app: Callable[..., FastAPI],
) -> None:
    """Add the run, calibration job and sensitivity routes to the server's ``app``.

    ``project_app`` builds the open project's app again (after a run, to read
    its new outputs).
    """

    @app.get("/api/run")
    def _run_setup() -> JSONResponse:
        if current.app is None:
            return no_project_open("/api/run")
        txtinout: Path = current.app.state.source.path
        try:
            setup = read_run_setup(txtinout)
        except (OSError, ValueError) as exc:
            detail = f"cannot read time.sim and print.prt: {exc}"
            return JSONResponse(status_code=422, content={"detail": detail})
        project: TxtInOutProject = current.app.state.base_project
        revision = project.file_cio.swatplus_version if project.file_cio else None
        executables = find_executables(txtinout)
        view = _run_setup_view(setup, executables, revision, txtinout)
        kept = read_run_keep(txtinout)
        for row in view["outputs"]:
            row["keep"] = kept.get(
                row["name"], {"variables": "all", "objects": "all", "kept": True}
            )
        printed = {row["name"] for row in view["outputs"]}
        try:
            graph = current.app.state.basin_graph()
        except Exception:  # names are a nicety: no graph, no object lists
            graph = None
        options = {
            name: choice for name, choice in keep_options(project, graph).items() if name in printed
        }
        return JSONResponse(
            content=view | {"draft": _read_run_draft(txtinout), "keepOptions": options}
        )

    @app.post("/api/run/draft")
    async def _save_run_draft(request: Request) -> JSONResponse:
        """Keep the Run screen as it is, in the project's settings, until SWAT+ runs."""
        refused = json_only(request)
        if refused is not None:
            return refused
        started = current.app
        if started is None:
            return no_project_open("/api/run/draft")
        try:
            draft = _RunDraft.model_validate(await request.json())
        except ValueError as exc:
            return JSONResponse(status_code=422, content={"detail": str(exc)})
        txtinout: Path = started.state.source.path
        try:
            await asyncio.to_thread(_write_run_draft, txtinout, draft)
        except OSError as exc:
            return JSONResponse(
                status_code=422, content={"detail": f"cannot keep the draft: {exc}"}
            )
        return JSONResponse(content={"saved": True})

    @app.post("/api/run")
    async def _start_run(request: Request) -> JSONResponse:
        refused = json_only(request)
        if refused is not None:
            return refused
        started = current.app
        if started is None:
            return no_project_open("/api/run")
        if current.run.running():
            return JSONResponse(status_code=409, content={"detail": "SWAT+ is running already"})
        if current.calibration.running():
            detail = (
                "a calibration block is running in this project: wait for it, or stop it on the "
                "Calibration screen, before running SWAT+ here"
            )
            return JSONResponse(status_code=409, content={"detail": detail})
        if current.sensitivity.running():
            detail = (
                "a sensitivity analysis is running in this project: wait for it, or stop it on "
                "the Sensitivity Analysis screen, before running SWAT+ here"
            )
            return JSONResponse(status_code=409, content={"detail": detail})
        if current.validation.running():
            detail = "a validation is running in this project: wait for it, or stop it on the Validation screen"
            return JSONResponse(status_code=409, content={"detail": detail})
        try:
            ask = _RunRequest.model_validate(await request.json())
        except ValueError as exc:
            return JSONResponse(status_code=422, content={"detail": str(exc)})
        source: ProjectSource = started.state.source
        executable = Path(ask.executable)
        if not executable.is_file():
            detail = f"no SWAT+ executable at {executable}"
            return JSONResponse(status_code=422, content={"detail": detail})
        try:
            setup = setup_from_choice(
                read_run_setup(source.path),
                start=ask.start,
                end=ask.end,
                warmup_years=ask.warmup_years,
                outputs=[o.model_dump(exclude={"keep"}) for o in ask.outputs],
                options=ask.options.model_dump(),
                step=ask.step,
            )
            chosen = read_model_options(source.path) | ask.model_options
            missing = unmet(source.path, chosen, step=setup.step)
            if missing:
                raise ValueError(" ".join(missing))
            write_model_options(source.path, ask.model_options)
            write_run_setup(source.path, setup)
            remember_executable(source.path, executable)
            write_run_keep(source.path, [o.model_dump(mode="json") for o in ask.outputs])
            _run_draft_path(source.path).unlink(missing_ok=True)  # the files hold it now
        except (OSError, ValueError) as exc:
            return JSONResponse(status_code=422, content={"detail": str(exc)})

        def read_outputs() -> None:
            # The new outputs: the open project is read again, as after a setup check.
            fresh = project_app(
                source.path,
                observed=source.observed,
                backend=llm.backend,
                model=llm.model,
                calibration=source.calibration,
                run_rules=False,
            )
            if current.app is started:
                current.app = fresh

        def keep_run(status: RunStatus) -> None:
            note_run(
                source.path,
                {
                    "started_at": status.started_at,
                    "finished_at": status.finished_at,
                    "status": status.state,
                    "error": status.error,
                    "executable": executable.name,
                    "swatplus_revision": status.swatplus_revision
                    or executable_revision(executable.name),
                    "period": {"start": setup.start.isoformat(), "end": setup.end.isoformat()},
                    "warmup_years": setup.warmup_years,
                    "time_step": setup.step,
                    "model_options": dict(chosen),
                },
            )

        current.run.start([str(executable)], source.path, after=read_outputs, on_end=keep_run)
        return JSONResponse(status_code=202, content=_run_status_view(current.run.status()))

    @app.get("/api/run/status")
    def _run_status() -> JSONResponse:
        return JSONResponse(content=_run_status_view(current.run.status()))

    @app.post("/api/run/stop")
    async def _stop_run(request: Request) -> JSONResponse:
        refused = json_only(request)
        if refused is not None:
            return refused
        return JSONResponse(content=_run_status_view(current.run.stop()))

    @app.post("/api/run/pick")
    async def _pick_executable(request: Request) -> JSONResponse:
        refused = json_only(request)
        if refused is not None:
            return refused
        chosen = await asyncio.to_thread(_ask_executable)
        return JSONResponse(content={"path": chosen})

    @app.get("/api/calibration/job")
    def _calibration_job() -> JSONResponse:
        return JSONResponse(content=current.calibration.status().model_dump(by_alias=True))

    @app.post("/api/calibration/start")
    async def _start_calibration(request: Request) -> JSONResponse:
        """Run the calibration set up on the screen from the block asked for to its last, in the background."""
        refused = json_only(request)
        if refused is not None:
            return refused
        started = current.app
        if started is None:
            return no_project_open("/api/calibration/start")
        if current.calibration.running():
            detail = "a calibration block is running already"
            return JSONResponse(status_code=409, content={"detail": detail})
        if current.run.running():
            detail = "SWAT+ is running in this project (Run screen): wait for it to end"
            return JSONResponse(status_code=409, content={"detail": detail})
        if current.sensitivity.running():
            detail = "a sensitivity analysis is running in this project: wait for it to end"
            return JSONResponse(status_code=409, content={"detail": detail})
        if current.validation.running():
            detail = "a validation is running in this project: wait for it, or stop it on the Validation screen"
            return JSONResponse(status_code=409, content={"detail": detail})
        try:
            ask = _CalibrationStartRequest.model_validate(await request.json())
            source: ProjectSource = started.state.source
            config, root = await asyncio.to_thread(
                _calibration_plan,
                started.state.project,
                source.path,
                ask.block,
                started.state.basin_graph(),
            )
        except ValueError as exc:
            return JSONResponse(status_code=422, content={"detail": str(exc)})

        def keep_block(status: JobStatus) -> None:
            note_analysis(
                source.path,
                "calibrations",
                {"id": root.name, "folder": in_state(source.path, root), **ran_with(config)},
                block={
                    "block": status.block,
                    "started_at": status.started_at,
                    "finished_at": status.finished_at,
                    "status": status.state,
                    "error": status.error,
                    **_results(lambda: block_summary(config, root, status.block), status.state),
                },
            )

        def after() -> None:
            graph = started.state.basin_graph()
            postprocess_calibration(config, root, source.path, graph)

        # The block asked for and every one after it, with the setup of now;
        # each one is kept in the record as it ends.
        if not current.calibration.start(
            config, root, chain_of(config, ask.block), on_end=keep_block, after=after
        ):
            detail = "a calibration block is running already"
            return JSONResponse(status_code=409, content={"detail": detail})
        return JSONResponse(
            status_code=202, content=current.calibration.status().model_dump(by_alias=True)
        )

    @app.post("/api/calibration/stop")
    async def _stop_calibration(request: Request) -> JSONResponse:
        refused = json_only(request)
        if refused is not None:
            return refused
        return JSONResponse(content=current.calibration.stop().model_dump(by_alias=True))

    def _sensitivity_view() -> dict[str, Any]:
        started = current.app
        assert started is not None
        source: ProjectSource = started.state.source
        view = sensitivity_view(
            started.state.project,
            source.path,
            current.sensitivity,
            executable=_calibration_executable(source.path),
            graph=started.state.basin_graph(),
        )
        return view.model_dump(by_alias=True, mode="json")

    @app.get("/api/sensitivity")
    async def _sensitivity() -> JSONResponse:
        """The Sensitivity Analysis screen: its setup, gauges, job and newest result."""
        if current.app is None:
            return no_project_open("/api/sensitivity")
        return JSONResponse(content=await asyncio.to_thread(_sensitivity_view))

    @app.post("/api/sensitivity/start")
    async def _start_sensitivity(request: Request) -> JSONResponse:
        """Run a Morris screening of the parameters on the screen, in the background."""
        refused = json_only(request)
        if refused is not None:
            return refused
        started = current.app
        if started is None:
            return no_project_open("/api/sensitivity/start")
        busy = None
        if current.sensitivity.running():
            busy = "a sensitivity analysis is running already"
        elif current.run.running():
            busy = "SWAT+ is running in this project (Run SWAT+ screen): wait for it to end"
        elif current.calibration.running():
            busy = "a calibration block is running in this project: wait for it to end"
        elif current.validation.running():
            busy = "a validation is running in this project: wait for it to end"
        if busy is not None:
            return JSONResponse(status_code=409, content={"detail": busy})
        source: ProjectSource = started.state.source
        try:
            ask = ScreeningRequest.model_validate(await request.json())
            config = await asyncio.to_thread(
                sensitivity_plan,
                started.state.project,
                source.path,
                ask,
                executable=_calibration_executable(source.path),
                graph=started.state.basin_graph(),
                keep=_kept_for_batches(source.path),
            )
        except ValueError as exc:
            return JSONResponse(status_code=422, content={"detail": str(exc)})

        stations = gauges(started.state.project, started.state.basin_graph())

        def keep_analysis(status: ScreeningJob) -> None:
            folder = Path(status.folder) if status.folder else None
            note_analysis(
                source.path,
                "sensitivity_analyses",
                {
                    "id": folder.name if folder else None,
                    "folder": in_state(source.path, folder) if folder else None,
                    "started_at": status.started_at,
                    "finished_at": status.finished_at,
                    "status": status.state,
                    "error": status.error,
                    "runs": status.total,
                    "runs_ok": status.ok,
                    "trajectories": config.trajectories,
                    "parameters": [p.key for p in config.parameters],
                    **ran_with(config),
                    **_results(
                        lambda: result_summary(folder, stations) if folder else {}, status.state
                    ),
                },
            )

        if not current.sensitivity.start(config, on_end=keep_analysis):
            detail = "a sensitivity analysis is running already"
            return JSONResponse(status_code=409, content={"detail": detail})
        return JSONResponse(status_code=202, content=await asyncio.to_thread(_sensitivity_view))

    @app.post("/api/sensitivity/stop")
    async def _stop_sensitivity(request: Request) -> JSONResponse:
        refused = json_only(request)
        if refused is not None:
            return refused
        current.sensitivity.stop()
        if current.app is None:
            return no_project_open("/api/sensitivity/stop")
        return JSONResponse(content=await asyncio.to_thread(_sensitivity_view))
