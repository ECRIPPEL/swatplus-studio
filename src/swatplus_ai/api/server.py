"""FastAPI adapter for the swatplus-ai UI.

Surfaces parser + diagnostics output as ``/api/*`` JSON endpoints consumed
by ``ui/src/lib/api.ts``. Designed to run from ``swatplus-ai serve <path>``
on localhost only by default (``127.0.0.1:8765``).

Three endpoints are wired today: ``/api/project``, ``/api/findings`` and
``/api/landuse`` (and ``/api/soils``, the same by soil). Two more answer when the server was given observed
streamflow (``serve --observed``): ``/api/gauges`` (the fit at each gauge,
daily and monthly) and ``/api/hydrograph`` (observed and simulated flow of
one gauge); without observed data they answer 501 with a detail saying
so. The first of those requests converts the daily or monthly channel
output to the project's parquet cache, which can take seconds on a large
basin. ``/api/calibration`` reads a calibration folder afresh on every
request (``serve --calibration``, else the project's latest), so a
reload shows how far a running calibration is; without one it answers
501. ``/api/balance`` (with ``scope`` and ``id``) and
``/api/balance/options`` give the average annual water, nutrient and
carbon balance of the basin, a subbasin or an HRU from the run's HRU
outputs; without ``hru_wb_aa`` they answer 501. ``/api/lai`` gives the
LAI curve of every land use from ``hru_pw_mon`` (501 without it). Every other endpoint the UI ``api.ts`` calls returns
HTTP 501 with a stable JSON body so the UI's ``EndpointNotImplementedError``
renders a clean placeholder. The unimplemented list shrinks as the backend
grows (hydrograph and iterations arrive with the calibration and
evaluation modules).

Loading note: parsing a TxtInOut project touches ~60 input files, and
three endpoints each need the parsed tree. Each project is parsed and
checked with the setup rules once, up front, into an app of its own
whose endpoints serve from that snapshot; ``POST /api/project/open``
builds the app of another project and replaces the open one, caches
included. The server can start with no project (the routes then answer
409 until one is opened). A first project that cannot be loaded (e.g.
the rev.61 version floor) raises :class:`ProjectLoadError` from
:func:`create_app`, so ``swatplus-ai serve`` exits with the reason
instead of starting a server that answers HTTP 500 to every request;
a project opened later that cannot be loaded answers 422 and leaves
the open one in place. Tests that want a fresh snapshot just build a
fresh app; there is no global state to clear.

Host check: bound to a loopback address, the server must not answer a
page from another origin that reached it through DNS rebinding. Pass
``allowed_hosts`` (see :func:`allowed_hosts_for`) and Starlette's
``TrustedHostMiddleware`` rejects any request whose ``Host`` header is
not on the list with HTTP 400.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import datetime
import functools
import hmac
import ipaddress
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import weakref
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Final, Literal

import httpx
import pandas as pd
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send
from starlette.types import Message as ASGIMessage

from swatplus_ai import __version__, computer_settings
from swatplus_ai.api import resources
from swatplus_ai.api.adapters import (
    to_finding_vm,
    to_gauge_fit_vms,
    to_hydrograph_points,
    to_landuse_slices,
    to_project_meta,
    to_soil_slices,
)
from swatplus_ai.api.balance import to_balance_options_vm, to_balance_vm
from swatplus_ai.api.calibration import block_summary, calibration_view, find_calibration
from swatplus_ai.api.calibration_job import CalibrationJob, JobStatus
from swatplus_ai.api.calibration_options import (
    CalibrationOptions,
    options_view,
    read_options,
    write_options,
)
from swatplus_ai.api.calibration_runs import (
    BlockNotReady,
    calibration_hydrograph,
    calibration_runs,
)
from swatplus_ai.api.calibration_setup import (
    ET_FILE,
    FLOW_FILE,
    SCALES,
    SetupRequest,
    app_root,
    build_config,
    build_iterations,
    keep_started,
    new_app_root,
    parameter_catalog,
    plan_view,
    read_setup,
    setup_issues,
    setup_view,
    write_flow_file,
    write_setup,
)
from swatplus_ai.api.et import (
    clear_et,
    et_comparison,
    et_series,
    import_et,
    observed_et_file,
    project_lsus,
    read_et_import,
    read_observed_et,
    simulated_et,
)
from swatplus_ai.api.lai import to_lai_curves_vm
from swatplus_ai.api.models import (
    AssistantInfoVM,
    BalanceOptionsVM,
    BalanceViewVM,
    GaugeFitVM,
    LaiCurvesVM,
    SetupCheckStatusVM,
)
from swatplus_ai.api.network import basin_network
from swatplus_ai.api.outputs import output_files, output_series
from swatplus_ai.api.run_keep import keep_options, kept_outputs, read_run_keep, write_run_keep
from swatplus_ai.api.sensitivity import (
    ScreeningJob,
    ScreeningRequest,
    SensitivityJob,
    gauges,
    result_summary,
    sensitivity_view,
)
from swatplus_ai.api.sensitivity import plan as sensitivity_plan
from swatplus_ai.calibration.config import CalibrationConfig
from swatplus_ai.calibration.driver import CONFIG_NAME, reset_steps, step_names, workers_dir
from swatplus_ai.calibration.postprocess import (
    FINAL_RANGES,
    last_step,
    model_id,
    postprocess,
    read_band,
    read_models,
)
from swatplus_ai.calibration.results import read_calibration, read_stored_config
from swatplus_ai.calibration.sensitivity import SensitivityConfig
from swatplus_ai.diagnostics import DiagnosticEngine
from swatplus_ai.diagnostics.finding import Finding
from swatplus_ai.llm import credentials
from swatplus_ai.llm.backends import chatgpt
from swatplus_ai.llm.interface import LLMBackend, LLMError
from swatplus_ai.metrics import balance as metrics_balance
from swatplus_ai.metrics import band_factors
from swatplus_ai.metrics.vegetation import lai_curves
from swatplus_ai.modules.chat import ChatSession, ChatStore
from swatplus_ai.observed import (
    AlignedPairs,
    Gauge,
    GaugeIndex,
    Timestep,
    check_channels,
    project_gauge_fits,
    project_gauge_pairs,
    read_gauge_index,
)
from swatplus_ai.observed.align import align_series
from swatplus_ai.observed.evaluate import gauge_fits as score_gauges
from swatplus_ai.observed.gauges import INDEX_FILENAME, ChannelPosition
from swatplus_ai.observed.stations import (
    MatchStatus,
    Pairing,
    StationFlow,
    pair_stations,
    peek_flow_csv,
    read_flow_series,
    read_pairings,
    read_saved_flow,
    read_station_flow,
    write_gauge_index,
    write_pairings,
)
from swatplus_ai.observed.weather_extractor import (
    Download,
    Keep,
    find_downloads,
    read_downloads,
    station_places,
)
from swatplus_ai.parser.basin_graph import BasinGraph
from swatplus_ai.parser.outputs.series import series_cache_dir
from swatplus_ai.parser.txtinout import Progress, TxtInOutProject
from swatplus_ai.project_record import note_analysis, note_opening, note_run, note_setup_check
from swatplus_ai.project_state import (
    open_project_state,
    project_chats_dir,
    project_observed_dir,
    project_retrieval_cache_dir,
    project_settings_dir,
    project_setup_check_file,
    project_setup_findings_file,
    project_state_dir,
    project_streamflow_dir,
    read_project_name,
    resolve_txtinout_dir,
    write_project_name,
)
from swatplus_ai.prompts import (
    ProjectSummary,
    build_grounded_finding_detail_prompt,
    collect_handles,
    format_module1_response,
)
from swatplus_ai.prompts.project_status import swatplus_names
from swatplus_ai.runner.keep import KeptOutput
from swatplus_ai.runner.model_options import (
    option_views,
    precipitation_steps,
    read_model_options,
    unmet,
    write_model_options,
)
from swatplus_ai.runner.project_run import (
    ProjectRun,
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
    import pandas as pd

_LOG = logging.getLogger(__name__)

_TIMESTEPS: tuple[Literal["daily", "monthly"], ...] = ("daily", "monthly")

_UNIMPLEMENTED_PATHS: tuple[str, ...] = (
    "/api/iterations",
    "/api/cal-parameters",
    "/api/activity",
    "/api/validation",  # the Validation tab: built on the UI's mock first
)

_NOT_IMPLEMENTED_DETAIL = (
    "{path} is not implemented by the current swatplus-ai serve. "
    "It will be added in a later release; the UI shows a placeholder until then."
)


class _SpaStaticFiles(StaticFiles):
    """The built UI; a client-side route such as ``/evaluation`` gets ``index.html``.

    The UI routes in the browser, so a reload or a typed link asks the
    server for a path that is not a file. Paths whose last segment has no
    extension get ``index.html``; ``api/...`` paths and missing files with
    an extension stay 404.
    """

    async def get_response(self, path: str, scope: Scope) -> Response:
        try:
            response = await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            if exc.status_code != 404 or not _is_ui_route(path):
                raise
            return await super().get_response("index.html", scope)
        if response.status_code == 404 and _is_ui_route(path):
            return await super().get_response("index.html", scope)
        return response


def _is_ui_route(path: str) -> bool:
    return not path.startswith("api") and "." not in path.rsplit("/", 1)[-1]


class _AssistantRequest(BaseModel):
    """Body of ``POST /api/assistant``: what the UI's assistant bar sends."""

    model_config = ConfigDict(extra="ignore")

    text: str = Field(min_length=1, max_length=4000)
    mode: Literal["concise", "free"] = "free"
    # The screen it was asked on (a CHAT_SCREENS key; any other is ignored).
    screen: str | None = Field(default=None, max_length=32)


class ProjectLoadError(RuntimeError):
    """The project handed to :func:`create_app` could not be parsed or checked."""


def allowed_hosts_for(bind_host: str) -> list[str] | None:
    """Return the ``Host`` allow-list for a server bound to ``bind_host``.

    A loopback bind (``127.0.0.1``, any ``127.0.0.0/8`` address,
    ``localhost``, ``::1``) only accepts the loopback names a local
    browser sends, which blocks DNS-rebinding attacks from web pages.
    Any other bind returns ``None`` (no host check): the user opted into
    a non-local address and its names are not known here.

    Starlette's host parser does not understand bracketed IPv6 literals,
    so on a ``::1`` bind open the UI as ``http://localhost:<port>``; a
    request to ``http://[::1]:<port>`` is refused (fails closed).
    """
    host = bind_host.strip().strip("[]").lower()
    if host != "localhost":
        try:
            if not ipaddress.ip_address(host).is_loopback:
                return None
        except ValueError:
            return None
    allowed = ["127.0.0.1", "localhost"]
    if host not in allowed and ":" not in host:
        allowed.append(host)
    return allowed


def create_app(
    project_path: Path | None,
    *,
    static_dir: Path | None = None,
    allowed_hosts: Sequence[str] | None = None,
    observed: Path | None = None,
    backend: LLMBackend | None = None,
    model: str | None = None,
    calibration: Path | None = None,
    on_project_open: Callable[[Path], None] | None = None,
    session_token: str | None = None,
    allow_no_token: bool = False,
) -> FastAPI:
    """Build the FastAPI instance that backs ``swatplus-ai serve`` and the desktop app.

    Parameters
    ----------
    project_path:
        TxtInOut folder to open first, parsed here (the setup rules run
        when the Setup Check asks; the findings of its last run are read
        back from the project); or ``None`` to start with no project open. Every
        project route serves from that snapshot until another project is
        opened with ``POST /api/project/open`` (``{"path": ...}``), which
        parses the new folder and answers its project summary, or a 422
        with the reason. While no project is open, the project routes
        answer 409. ``POST /api/project/pick`` opens the folder dialog on
        this machine and answers ``{"path": ...}`` (``null`` when
        cancelled).
    static_dir:
        Optional path to a built UI bundle (``ui/dist/``), mounted at
        ``/`` so the same process delivers both the UI assets and the
        API (the production single-binary shape). Must be an existing
        directory. When omitted, only ``/api/*`` is served, which is what
        ``pnpm -C ui dev`` expects (vite proxies ``/api``).
    allowed_hosts:
        Optional ``Host`` header allow-list, enforced with Starlette's
        ``TrustedHostMiddleware`` (see :func:`allowed_hosts_for`).
        ``None`` disables the check.
    observed:
        Optional observed streamflow (the folder holding ``obs_index.csv``,
        or that file) of the first project, attached with
        :meth:`TxtInOutProject.with_observed`. It enables ``/api/gauges``
        and ``/api/hydrograph``. A project opened later has none.
    backend, model:
        The LLM that answers ``POST /api/assistant`` (the UI's assistant
        bar), as a :class:`~swatplus_ai.modules.chat.ChatSession` grounded
        in the project's findings and the I/O docs; its transcript goes
        to the project's ``swatplusai/app/chats/``. ``None`` answers 501.
        The backend's HTTP client is closed when the server shuts down.
    calibration:
        The calibration ``/api/calibration`` shows for the first project:
        a calibration folder or a calibration YAML (see
        :func:`~swatplus_ai.api.calibration.find_calibration`). ``None``,
        and every project opened later, shows the project's calibration
        started or resumed last.
    on_project_open:
        Called with the folder of each project opened through
        ``POST /api/project/open`` (the desktop app remembers it).
    session_token:
        A secret made when the app starts. Every ``/api/`` request must
        carry it in the ``X-SWATplus-Token`` header, so other programs
        and other users of the computer, which can reach a loopback
        port too, cannot use the API; the UI gets it from the address
        the window opens (``#token=...``). ``None`` checks nothing:
        for the tests, and only with ``allow_no_token`` when the app
        also serves the UI (``static_dir``), so the served app is never
        started without its key by mistake.
    allow_no_token:
        Serve the UI without a session key (tests only).

    Raises
    ------
    ProjectLoadError
        The first project could not be parsed or the setup rules failed on it.
    NotADirectoryError
        ``static_dir`` was given but is not a directory.
    """
    if static_dir is not None and not static_dir.is_dir():
        raise NotADirectoryError(f"static_dir is not a directory: {static_dir}")
    if static_dir is not None and session_token is None and not allow_no_token:
        raise ValueError("serving the UI needs a session key (session_token)")
    current = _OpenProject()
    llm = _Llm(backend=backend, model=model)
    signing = _SignIn()
    if project_path is not None:
        current.app = _project_app(
            project_path,
            observed=observed,
            backend=backend,
            model=model,
            calibration=calibration,
            run_rules=False,
        )
        current.check = _SetupCheck.restored(project_path)
        _open_state(project_path)

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        yield
        # Release the LLM client inside the server's own event loop.
        aclose = getattr(llm.backend, "aclose", None)
        if aclose is not None:
            await aclose()

    app = FastAPI(
        title="swatplus-ai",
        description="Local API for the SWAT+ai UI.",
        version=__version__,
        lifespan=lifespan,
        # No API pages (/docs, /redoc, /openapi.json): the UI is the only client.
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.add_middleware(_ProjectRoutes, current=current)
    if session_token is not None:
        app.add_middleware(_SessionToken, token=session_token)
    if allowed_hosts is not None:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(allowed_hosts))
    app.add_middleware(_SecurityHeaders)  # added last, so it runs first: every answer has them

    @app.post("/api/project/open")
    async def _open_project(request: Request) -> JSONResponse:
        refused = _json_only(request)
        if refused is not None:
            return refused
        if current.run.running():
            detail = "SWAT+ is running in the open project: stop the run before opening another"
            return JSONResponse(status_code=409, content={"detail": detail})
        if current.calibration.running():
            detail = (
                "a calibration block is running in the open project: stop it on the Calibration "
                "screen before opening another"
            )
            return JSONResponse(status_code=409, content={"detail": detail})
        if current.sensitivity.running():
            detail = (
                "a sensitivity analysis is running in the open project: stop it on the "
                "Sensitivity Analysis screen before opening another"
            )
            return JSONResponse(status_code=409, content={"detail": detail})
        try:
            ask = _OpenProjectRequest.model_validate(await request.json())
            txtinout = resolve_txtinout_dir(Path(ask.path))
            opened = await asyncio.to_thread(
                _project_app,
                txtinout,
                observed=None,
                backend=llm.backend,
                model=llm.model,
                calibration=None,
                run_rules=False,
            )
        except (ValueError, ProjectLoadError) as exc:
            return JSONResponse(status_code=422, content={"detail": str(exc)})
        current.app = opened
        current.check = _SetupCheck.restored(txtinout)
        _open_state(txtinout)
        if on_project_open is not None:
            on_project_open(Path(ask.path))
        return JSONResponse(content=opened.state.project_meta.model_dump(by_alias=True))

    @app.post("/api/project/pick")
    async def _pick_project(request: Request) -> JSONResponse:
        refused = _json_only(request)
        if refused is not None:
            return refused
        chosen = await asyncio.to_thread(_ask_folder)
        return JSONResponse(content={"path": chosen})

    @app.post("/api/setup-check")
    async def _start_setup_check(request: Request) -> JSONResponse:
        refused = _json_only(request)
        if refused is not None:
            return refused
        started = current.app
        if started is None:
            return _no_project_open("/api/setup-check")
        check = current.check
        if not check.start():
            return JSONResponse(
                status_code=409, content={"detail": "a setup check is already running"}
            )
        threading.Thread(
            target=_run_setup_check,
            args=(current, started, check),
            kwargs={"backend": llm.backend, "model": llm.model},
            daemon=True,
        ).start()
        return JSONResponse(status_code=202, content=check.status().model_dump(by_alias=True))

    @app.get("/api/setup-check")
    def _setup_check_status() -> JSONResponse:
        if current.app is None:
            return _no_project_open("/api/setup-check")
        return JSONResponse(content=current.check.status().model_dump(by_alias=True))

    @app.get("/api/observed")
    def _observed_stations() -> JSONResponse:
        if current.app is None:
            return _no_project_open("/api/observed")
        return JSONResponse(content=_stations_view(current.app.state.source.path))

    @app.post("/api/observed/pick")
    async def _pick_observed(request: Request) -> JSONResponse:
        refused = _json_only(request)
        if refused is not None:
            return refused
        chosen = await asyncio.to_thread(_ask_csv_file)
        return JSONResponse(content={"path": chosen})

    @app.post("/api/observed/import")
    async def _import_observed(request: Request) -> JSONResponse:
        refused = _json_only(request)
        if refused is not None:
            return refused
        if current.app is None:
            return _no_project_open("/api/observed/import")
        try:
            ask = _ObservedImportRequest.model_validate(await request.json())
            if ask.downloads:
                choices = [(Path(c.path), tuple(c.datasets)) for c in ask.downloads]
                keep = _near_channels(current.app.state.base_project)
                flow = await asyncio.to_thread(read_downloads, choices, keep=keep)
            elif ask.path and ask.timestep:
                # One station's Date,Flow series, on the channel the user picked.
                flow = await asyncio.to_thread(
                    read_flow_series, Path(ask.path), timestep=ask.timestep
                )
                if ask.channel_id is None:
                    raise ValueError("choose the channel the observed flow belongs to")
                code = flow.stations[0].code
                chosen = Pairing(
                    station=code,
                    channel_id=ask.channel_id,
                    channel_name=None,
                    distance_km=None,
                    area_ratio=None,
                    status="manual",
                )
                return await _attach_stations(flow, [chosen])
            elif ask.path:
                flow = await asyncio.to_thread(read_station_flow, Path(ask.path))
            else:
                raise ValueError("give the path of a flow CSV or the downloads to read")
        except (ValueError, OSError) as exc:
            return JSONResponse(status_code=422, content={"detail": str(exc)})
        # A station imported again keeps the choices made for it: its channel
        # chosen by hand, its position along the channel, being left out.
        saved = read_pairings(project_streamflow_dir(current.app.state.source.path))
        codes = {s.code for s in flow.stations}
        kept = [p for p in (saved[2] if saved else ()) if p.station in codes]
        return await _attach_stations(flow, kept)

    @app.post("/api/observed/peek")
    async def _peek_observed(request: Request) -> JSONResponse:
        """What a picked flow CSV holds, and the channels a one-station series can go on."""
        refused = _json_only(request)
        if refused is not None:
            return refused
        if current.app is None:
            return _no_project_open("/api/observed/peek")
        try:
            body = await request.json()
            path = body.get("path") if isinstance(body, dict) else None
            if not isinstance(path, str) or not path:
                raise ValueError("give the path of a flow CSV")
            peek = await asyncio.to_thread(peek_flow_csv, Path(path))
        except (ValueError, OSError) as exc:
            return JSONResponse(status_code=422, content={"detail": str(exc)})
        project: TxtInOutProject = current.app.state.base_project
        rows = project.chandeg_con.rows if project.chandeg_con is not None else ()
        channels = [
            {"id": r.id, "name": r.name, "areaKm2": round(r.area / 100, 1)}
            for r in sorted(rows, key=lambda r: -r.area)
        ]
        return JSONResponse(content={**peek, "path": path, "channels": channels})

    @app.post("/api/observed/find")
    async def _find_observed(request: Request) -> JSONResponse:
        """The downloads in ``folder``, or in the folder searched last, else the project's own.

        A POST with a JSON body: the search is remembered for the next one,
        and a GET could be sent by any web page.
        """
        refused = _json_only(request)
        if refused is not None:
            return refused
        try:
            ask = _FindObservedRequest.model_validate(await request.json())
        except ValueError as exc:
            return JSONResponse(status_code=422, content={"detail": str(exc)})
        folder = ask.folder
        if current.app is None:
            return _no_project_open("/api/observed/find")
        own = project_observed_dir(current.app.state.source.path)
        settings = project_settings_dir(current.app.state.source.path)
        if folder is None or not folder.strip():
            where = _last_search(settings) or own
        else:
            try:
                where = _search_folder(folder)
            except ValueError as exc:
                return JSONResponse(status_code=422, content={"detail": str(exc)})
        try:
            downloads = await asyncio.to_thread(find_downloads, where)
        except (OSError, ValueError, KeyError) as exc:
            detail = f"cannot read the observed data in {where}: {exc}"
            return JSONResponse(status_code=422, content={"detail": detail})
        _remember_search(settings, where)
        keep = _near_channels(current.app.state.base_project)
        return JSONResponse(
            content={
                "folder": str(where),
                "projectFolder": str(own),
                "downloads": [_download_view(d, keep) for d in downloads],
            }
        )

    @app.post("/api/observed/pick-folder")
    async def _pick_observed_folder(request: Request) -> JSONResponse:
        refused = _json_only(request)
        if refused is not None:
            return refused
        try:
            start = (await request.json()).get("start")
        except ValueError:
            start = None
        chosen = await asyncio.to_thread(
            _ask_download_folder, start if isinstance(start, str) else None
        )
        return JSONResponse(content={"path": chosen})

    @app.post("/api/observed/reveal")
    async def _reveal_observed(request: Request) -> JSONResponse:
        refused = _json_only(request)
        if refused is not None:
            return refused
        if current.app is None:
            return _no_project_open("/api/observed/reveal")
        folder = project_observed_dir(current.app.state.source.path)
        try:
            folder.mkdir(parents=True, exist_ok=True)
            await asyncio.to_thread(_reveal, folder)
        except OSError as exc:
            return JSONResponse(status_code=422, content={"detail": str(exc)})
        return JSONResponse(content={"folder": str(folder)})

    @app.post("/api/observed/station")
    @app.post("/api/observed/channel")
    async def _set_station(request: Request) -> JSONResponse:
        """Change one station: its channel (null: automatic), position or inclusion."""
        refused = _json_only(request)
        if refused is not None:
            return refused
        if current.app is None:
            return _no_project_open("/api/observed/station")
        try:
            ask = _StationChannelRequest.model_validate(await request.json())
        except ValueError as exc:
            return JSONResponse(status_code=422, content={"detail": str(exc)})
        txtinout = current.app.state.source.path
        saved = read_pairings(project_streamflow_dir(txtinout))
        flow = read_saved_flow(project_streamflow_dir(txtinout))
        if saved is None or flow is None:
            return JSONResponse(
                status_code=404, content={"detail": "no observed stations imported"}
            )
        pairs = {p.station: p for p in saved[2]}
        if ask.station not in pairs:
            return JSONResponse(status_code=404, content={"detail": f"no station {ask.station}"})
        pair = pairs[ask.station]
        given = ask.model_fields_set
        if "channel_id" in given:
            if ask.channel_id is not None:
                taken = [
                    p.station
                    for p in pairs.values()
                    if p.status == "manual"
                    and p.channel_id == ask.channel_id
                    and p.station != ask.station
                ]
                if taken:
                    detail = (
                        f"channel {ask.channel_id} is already set by hand for station {taken[0]}"
                    )
                    return JSONResponse(status_code=422, content={"detail": detail})
            status: MatchStatus = "manual" if ask.channel_id is not None else "area"
            pair = pair.model_copy(update={"channel_id": ask.channel_id, "status": status})
        if "position" in given and ask.position is not None:
            pair = pair.model_copy(update={"position": ask.position})
        if "included" in given and ask.included is not None:
            if not ask.included:
                pair = pair.model_copy(update={"status": "excluded"})
            elif pair.status == "excluded":
                pair = pair.model_copy(update={"status": "area"})
        pairs[ask.station] = pair
        return await _attach_stations(flow, tuple(pairs.values()))

    async def _attach_stations(flow: StationFlow, choices: Sequence[Pairing]) -> JSONResponse:
        """Pair (keeping the user's ``choices``), write the multisite files, attach them."""
        started = current.app
        assert started is not None
        source: _ProjectSource = started.state.source
        project: TxtInOutProject = started.state.base_project
        if project.chandeg_con is None:
            detail = "the project has no chandeg.con: there are no channels to pair stations with"
            return JSONResponse(status_code=422, content={"detail": detail})
        manual = {p.station: p.channel_id for p in choices if p.status == "manual" and p.channel_id}
        ids = {row.id for row in project.chandeg_con.rows}
        unknown = [c for c in manual.values() if c not in ids]
        if unknown:
            return JSONResponse(status_code=422, content={"detail": f"no channel {unknown[0]}"})
        pairs = pair_stations(
            flow.stations,
            project.chandeg_con,
            manual=manual,
            positions={p.station: p.position for p in choices},
            excluded=[p.station for p in choices if p.status == "excluded"],
        )
        folder = project_streamflow_dir(source.path)
        await asyncio.to_thread(write_gauge_index, folder, flow, pairs)
        write_pairings(folder, flow, pairs)
        attached = await asyncio.to_thread(
            _project_app,
            source.path,
            observed=folder,
            backend=llm.backend,
            model=llm.model,
            calibration=source.calibration,
            reuse=started,
        )
        if current.app is started:
            current.app = attached
        return JSONResponse(content=_stations_view(source.path))

    @app.get("/api/run")
    def _run_setup() -> JSONResponse:
        if current.app is None:
            return _no_project_open("/api/run")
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
        refused = _json_only(request)
        if refused is not None:
            return refused
        started = current.app
        if started is None:
            return _no_project_open("/api/run/draft")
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
        refused = _json_only(request)
        if refused is not None:
            return refused
        started = current.app
        if started is None:
            return _no_project_open("/api/run")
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
        try:
            ask = _RunRequest.model_validate(await request.json())
        except ValueError as exc:
            return JSONResponse(status_code=422, content={"detail": str(exc)})
        source: _ProjectSource = started.state.source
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
            fresh = _project_app(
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
        refused = _json_only(request)
        if refused is not None:
            return refused
        return JSONResponse(content=_run_status_view(current.run.stop()))

    @app.post("/api/run/pick")
    async def _pick_executable(request: Request) -> JSONResponse:
        refused = _json_only(request)
        if refused is not None:
            return refused
        chosen = await asyncio.to_thread(_ask_executable)
        return JSONResponse(content={"path": chosen})

    @app.get("/api/calibration/job")
    def _calibration_job() -> JSONResponse:
        return JSONResponse(content=current.calibration.status().model_dump(by_alias=True))

    @app.post("/api/calibration/start")
    async def _start_calibration(request: Request) -> JSONResponse:
        """Run the next block of the calibration set up on the screen, in the background."""
        refused = _json_only(request)
        if refused is not None:
            return refused
        started = current.app
        if started is None:
            return _no_project_open("/api/calibration/start")
        if current.calibration.running():
            detail = "a calibration block is running already"
            return JSONResponse(status_code=409, content={"detail": detail})
        if current.run.running():
            detail = "SWAT+ is running in this project (Run screen): wait for it to end"
            return JSONResponse(status_code=409, content={"detail": detail})
        if current.sensitivity.running():
            detail = "a sensitivity analysis is running in this project: wait for it to end"
            return JSONResponse(status_code=409, content={"detail": detail})
        try:
            ask = _CalibrationStartRequest.model_validate(await request.json())
            source: _ProjectSource = started.state.source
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
                {"id": root.name, "folder": _in_state(source.path, root), **_ran_with(config)},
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
            _postprocess_calibration(config, root, source.path, graph)

        last = ask.block == last_step(config)
        if not current.calibration.start(
            config, root, ask.block, on_end=keep_block, after=after if last else None
        ):
            detail = "a calibration block is running already"
            return JSONResponse(status_code=409, content={"detail": detail})
        return JSONResponse(
            status_code=202, content=current.calibration.status().model_dump(by_alias=True)
        )

    @app.post("/api/calibration/stop")
    async def _stop_calibration(request: Request) -> JSONResponse:
        refused = _json_only(request)
        if refused is not None:
            return refused
        return JSONResponse(content=current.calibration.stop().model_dump(by_alias=True))

    def _sensitivity_view() -> dict[str, Any]:
        started = current.app
        assert started is not None
        source: _ProjectSource = started.state.source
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
            return _no_project_open("/api/sensitivity")
        return JSONResponse(content=await asyncio.to_thread(_sensitivity_view))

    @app.post("/api/sensitivity/start")
    async def _start_sensitivity(request: Request) -> JSONResponse:
        """Run a Morris screening of the parameters on the screen, in the background."""
        refused = _json_only(request)
        if refused is not None:
            return refused
        started = current.app
        if started is None:
            return _no_project_open("/api/sensitivity/start")
        busy = None
        if current.sensitivity.running():
            busy = "a sensitivity analysis is running already"
        elif current.run.running():
            busy = "SWAT+ is running in this project (Run SWAT+ screen): wait for it to end"
        elif current.calibration.running():
            busy = "a calibration block is running in this project: wait for it to end"
        if busy is not None:
            return JSONResponse(status_code=409, content={"detail": busy})
        source: _ProjectSource = started.state.source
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
                    "folder": _in_state(source.path, folder) if folder else None,
                    "started_at": status.started_at,
                    "finished_at": status.finished_at,
                    "status": status.state,
                    "error": status.error,
                    "runs": status.total,
                    "runs_ok": status.ok,
                    "trajectories": config.trajectories,
                    "parameters": [p.key for p in config.parameters],
                    **_ran_with(config),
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
        refused = _json_only(request)
        if refused is not None:
            return refused
        current.sensitivity.stop()
        if current.app is None:
            return _no_project_open("/api/sensitivity/stop")
        return JSONResponse(content=await asyncio.to_thread(_sensitivity_view))

    @app.get("/api/about")
    def _about() -> JSONResponse:
        return JSONResponse(content=resources.about())

    @app.get("/api/settings/computer")
    def _computer_settings() -> JSONResponse:
        return JSONResponse(content=_computer_settings_view())

    @app.post("/api/settings/computer")
    async def _set_computer_settings(request: Request) -> JSONResponse:
        """Keep this computer's runs at once (1 to its logical cores)."""
        refused = _json_only(request)
        if refused is not None:
            return refused
        try:
            ask = _ComputerSettingsRequest.model_validate(await request.json())
            computer_settings.set_parallel_runs(ask.parallel_runs)
        except ValueError as exc:
            return JSONResponse(status_code=422, content={"detail": str(exc)})
        except OSError as exc:
            detail = f"cannot keep the setting: {exc}"
            return JSONResponse(status_code=422, content={"detail": detail})
        return JSONResponse(content=_computer_settings_view())

    @app.get("/api/rules")
    def _rules() -> JSONResponse:
        return JSONResponse(content=resources.rule_catalog())

    @app.get("/api/assistant")
    def _assistant_info() -> JSONResponse:
        return _assistant_info_response(llm.backend, llm.model)

    @app.post("/api/assistant/key")
    async def _set_assistant_key(request: Request) -> JSONResponse:
        """Keep a provider's API key and answer with it from now on; a null key removes it.

        Removing the key in use turns the AI off (another saved credential
        is never picked in its place); removing another leaves the AI as it is.
        """
        refused = _json_only(request)
        if refused is not None:
            return refused
        try:
            ask = _AssistantKeyRequest.model_validate(await request.json())
        except ValueError:
            # Not str(exc): pydantic's message repeats the input, the key.
            detail = "give the provider (anthropic or openai) and a key of 8 to 500 characters"
            return JSONResponse(status_code=422, content={"detail": detail})
        name = credentials.key_name(ask.provider)
        try:
            store = credentials.default_store()
            if ask.key is None:
                await asyncio.to_thread(store.delete, name)
            else:
                await asyncio.to_thread(store.set, name, ask.key)
        except LLMError as exc:
            detail = f"cannot keep the key in this computer's credential store: {exc}"
            return JSONResponse(status_code=503, content={"detail": detail})
        if ask.key is not None:
            credentials.choose(ask.provider)
            return await _answer_with(credentials.build_backend(ask.provider, ask.key))
        if credentials.read_choice() == ask.provider:
            credentials.choose(credentials.OFF)
            return await _answer_with(None)
        return _assistant_info_response(llm.backend, llm.model)

    @app.post("/api/assistant/provider")
    async def _choose_assistant(request: Request) -> JSONResponse:
        """Answer with a credential already saved (no key typed again), or turn the AI off."""
        refused = _json_only(request)
        if refused is not None:
            return refused
        try:
            ask = _AssistantChoiceRequest.model_validate(await request.json())
        except ValueError:
            detail = "give the provider: chatgpt, anthropic, openai or off"
            return JSONResponse(status_code=422, content={"detail": detail})
        if ask.provider == credentials.OFF:
            credentials.choose(credentials.OFF)
            return await _answer_with(None)
        backend = await asyncio.to_thread(credentials.backend_for, ask.provider)
        if backend is None:
            what = "ChatGPT sign-in" if ask.provider == credentials.CHATGPT else "key"
            detail = f"no {ask.provider} {what} is saved on this computer"
            return JSONResponse(status_code=409, content={"detail": detail})
        credentials.choose(ask.provider)
        return await _answer_with(backend)

    # The AI on a ChatGPT plan, through Sign in with ChatGPT
    # (llm/backends/chatgpt.py). The sign-in waits for the browser.
    async def _answer_with(
        backend: LLMBackend | None, extra: Mapping[str, Any] | None = None
    ) -> JSONResponse:
        llm.backend = backend
        llm.model = None  # the model picked for the account, or the provider's default
        started = current.app
        if started is not None:
            source: _ProjectSource = started.state.source
            rebuilt = await asyncio.to_thread(
                _project_app,
                source.path,
                observed=source.observed,
                backend=llm.backend,
                model=llm.model,
                calibration=source.calibration,
                reuse=started,
            )
            if current.app is started:
                current.app = rebuilt
        return _assistant_info_response(llm.backend, llm.model, extra)

    @app.post("/api/assistant/chatgpt/sign-in")
    async def _chatgpt_sign_in(request: Request) -> JSONResponse:
        """Sign in with ChatGPT in the browser and answer with its plan from now on.

        The account signed in last is reauthorized with its client;
        ``{"newAccount": true}`` registers another. ``POST
        /api/assistant/chatgpt/cancel`` stops the wait (HTTP 409 here).
        """
        refused = _json_only(request)
        if refused is not None:
            return refused
        try:
            body = await request.body()
            ask = _SignInRequest.model_validate(json.loads(body) if body.strip() else {})
        except ValueError:
            return JSONResponse(
                status_code=422, content={"detail": "give newAccount: true or false"}
            )
        store = chatgpt.SessionStore()
        cancel = threading.Event()
        signing.cancel = cancel
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                session = await chatgpt.sign_in(
                    store, client=client, new_account=ask.new_account, cancel=cancel
                )
        except chatgpt.SignInCancelled as exc:
            return JSONResponse(status_code=409, content={"detail": str(exc)})
        except LLMError as exc:
            return JSONResponse(status_code=502, content={"detail": str(exc)})
        finally:
            if signing.cancel is cancel:
                signing.cancel = None
        credentials.choose(credentials.CHATGPT)
        return await _answer_with(chatgpt.ChatGPTBackend(store, session))

    @app.post("/api/assistant/chatgpt/cancel")
    def _chatgpt_cancel(request: Request) -> JSONResponse:
        """Stop a sign-in that waits for the browser; it then saves nothing."""
        refused = _json_only(request)
        if refused is not None:
            return refused
        waiting = signing.cancel
        if waiting is not None:
            waiting.set()
        return JSONResponse(content={"cancelled": waiting is not None})

    @app.post("/api/assistant/chatgpt/sign-out")
    async def _chatgpt_sign_out(request: Request) -> JSONResponse:
        """Sign out of ChatGPT and turn the AI off; no other saved credential answers instead.

        New questions stop first, then the session is revoked at OpenAI
        (tried again on a network failure) and its tokens are cleared. The
        answer says whether OpenAI confirmed the revocation (``signOut``).
        """
        refused = _json_only(request)
        if refused is not None:
            return refused
        credentials.choose(credentials.OFF)
        await _answer_with(None)
        async with httpx.AsyncClient(timeout=30.0) as client:
            revoked = await chatgpt.sign_out(chatgpt.SessionStore(), client=client)
        if not revoked:
            _LOG.warning("OpenAI did not confirm the ChatGPT sign-out; disconnect in ChatGPT")
        return _assistant_info_response(llm.backend, llm.model, {"signOut": {"revoked": revoked}})

    @app.api_route("/api/{rest:path}", methods=["GET", "POST"], include_in_schema=False)
    async def _no_project(rest: str) -> JSONResponse:
        return _no_project_open(f"/api/{rest}")

    if static_dir is not None:
        app.mount("/", _SpaStaticFiles(directory=static_dir, html=True), name="ui")

    return app


@dataclasses.dataclass
class _Llm:
    """The LLM the project apps use; replaced when a key is given in the app."""

    backend: LLMBackend | None
    model: str | None


class _SignIn:
    """The ChatGPT sign-in waiting for the browser, if any: setting ``cancel`` stops it."""

    def __init__(self) -> None:
        self.cancel: threading.Event | None = None


class _OpenProject:
    """The app of the open project, or None, and its setup check; replaced when another opens."""

    def __init__(self) -> None:
        self.app: FastAPI | None = None
        self.check = _SetupCheck()
        self.run = ProjectRun()  # one SWAT+ run at a time, in the open project
        self.calibration = CalibrationJob()  # one calibration block at a time
        self.sensitivity = SensitivityJob()  # one sensitivity analysis at a time


@dataclasses.dataclass(frozen=True)
class _ProjectSource:
    """What a project app was built from, so a setup check can read it again."""

    path: Path
    observed: Path | None
    calibration: Path | None


class _SetupCheck:
    """The setup check of the open project: idle, running (with progress), done or failed."""

    def __init__(self, status: SetupCheckStatusVM | None = None) -> None:
        self._lock = threading.Lock()
        self._status = status or SetupCheckStatusVM(state="idle")

    @classmethod
    def restored(cls, txtinout: Path) -> _SetupCheck:
        """The last check saved for ``txtinout`` (done), or idle when none can be read."""
        try:
            text = project_setup_check_file(txtinout).read_text(encoding="utf-8")
            saved = SetupCheckStatusVM.model_validate_json(text)
        except (OSError, ValueError):
            return cls()
        return cls(saved if saved.state == "done" else None)

    def status(self) -> SetupCheckStatusVM:
        with self._lock:
            return self._status

    def start(self) -> bool:
        """Mark the check running; False when it already is."""
        with self._lock:
            if self._status.state == "running":
                return False
            self._status = SetupCheckStatusVM(state="running", stage="reading")
            return True

    def update(self, **fields: Any) -> None:
        with self._lock:
            self._status = self._status.model_copy(update=fields)

    def finish(
        self,
        findings: Sequence[Finding],
        *,
        save_to: Path | None = None,
        findings_to: Path | None = None,
    ) -> None:
        """Mark the check done with ``findings``; keep the result in ``save_to`` too.

        ``findings_to`` keeps the findings whole (evidence, references and
        sources), so a project opened later has them without running the
        rules again (:func:`_saved_findings`).
        """
        checked_at = datetime.datetime.now().isoformat(timespec="seconds")
        done = SetupCheckStatusVM(
            state="done", findings=[to_finding_vm(f) for f in findings], checked_at=checked_at
        )
        with self._lock:
            self._status = done
        if save_to is None:
            return
        try:  # the screen still shows the result if the project folder is read-only
            save_to.parent.mkdir(parents=True, exist_ok=True)
            save_to.write_text(done.model_dump_json(by_alias=True), encoding="utf-8")
            if findings_to is not None:
                whole = [f.model_dump(mode="json") for f in findings]
                findings_to.write_text(json.dumps(whole), encoding="utf-8")
        except OSError:
            _LOG.warning("cannot save the setup check to %s", save_to, exc_info=True)

    def fail(self, reason: str) -> None:
        with self._lock:
            self._status = SetupCheckStatusVM(state="failed", error=reason)


def _run_setup_check(
    current: _OpenProject,
    started: FastAPI,
    check: _SetupCheck,
    *,
    backend: LLMBackend | None,
    model: str | None,
) -> None:
    """Read the open project again from disk and run the setup rules, then put it in place.

    Reading again picks up files edited since the project was opened; the
    fresh project replaces the open one (every screen then serves it),
    unless another project was opened meanwhile.
    """
    source: _ProjectSource = started.state.source

    def reading(done: int, total: int, item: str) -> None:
        check.update(stage="reading", done=done, total=total, item=item)

    def rules(done: int, total: int, item: str) -> None:
        check.update(stage="rules", done=done, total=total, item=item)

    try:
        fresh = _project_app(
            source.path,
            observed=source.observed,
            backend=backend,
            model=model,
            calibration=source.calibration,
            read_progress=reading,
            rule_progress=rules,
        )
    except ProjectLoadError as exc:
        check.fail(str(exc))
        return
    if current.app is started:
        current.app = fresh
    check.finish(
        fresh.state.findings,
        save_to=project_setup_check_file(source.path),
        findings_to=project_setup_findings_file(source.path),
    )
    try:
        note_setup_check(
            source.path, fresh.state.findings, model_options=read_model_options(source.path)
        )
    except (OSError, ValueError):
        _LOG.warning("cannot keep the setup check in %s's record", source.path, exc_info=True)


def _open_state(txtinout: Path) -> None:
    """Create the project's swatplusai/ folder and record the opening (see project_state)."""
    try:
        open_project_state(txtinout, version=__version__)
        note_opening(txtinout)
    except OSError:  # a read-only project still opens; nothing of it can be kept
        _LOG.warning("cannot create the swatplusai folder of %s", txtinout, exc_info=True)


def _no_project_open(path: str) -> JSONResponse:
    detail = f"{path} needs an open project: open one with POST /api/project/open."
    return JSONResponse(status_code=409, content={"detail": detail})


# Routes of the server itself, served whether or not a project is open.
_SERVER_PATHS = frozenset(
    {
        "/api/project/open",
        "/api/project/pick",
        "/api/setup-check",
        "/api/observed",
        "/api/observed/pick",
        "/api/observed/import",
        "/api/observed/peek",
        "/api/observed/channel",
        "/api/observed/station",
        "/api/observed/find",
        "/api/observed/reveal",
        "/api/observed/pick-folder",
        "/api/assistant/key",
        "/api/assistant/provider",
        "/api/assistant/chatgpt/sign-in",
        "/api/assistant/chatgpt/cancel",
        "/api/assistant/chatgpt/sign-out",
        "/api/about",
        "/api/settings/computer",
        "/api/rules",
        "/api/run",
        "/api/run/draft",
        "/api/run/status",
        "/api/run/stop",
        "/api/run/pick",
        "/api/calibration/job",
        "/api/calibration/start",
        "/api/calibration/stop",
        "/api/sensitivity",
        "/api/sensitivity/start",
        "/api/sensitivity/stop",
    }
)


class _DownloadChoice(BaseModel):
    """One Weather Extractor download and the datasets kept of it."""

    model_config = ConfigDict(extra="ignore")

    path: str = Field(min_length=1, max_length=1000)
    datasets: list[str] = Field(min_length=1, max_length=50)


class _ObservedImportRequest(BaseModel):
    """Body of ``POST /api/observed/import``: a flow CSV (``path``) or downloads to read."""

    model_config = ConfigDict(extra="ignore")

    path: str | None = Field(default=None, min_length=1, max_length=1000)
    downloads: list[_DownloadChoice] | None = Field(default=None, max_length=20)
    # A one-station Date,Flow CSV: its time step and the channel it is on.
    timestep: Literal["daily", "monthly"] | None = None
    channel_id: int | None = Field(default=None, ge=1, alias="channelId")


class _FindObservedRequest(BaseModel):
    """Body of ``POST /api/observed/find``: the folder to search (none: the last one)."""

    model_config = ConfigDict(extra="ignore")

    folder: str | None = Field(default=None, max_length=1000)


class _AssistantKeyRequest(BaseModel):
    """Body of ``POST /api/assistant/key``: a provider and its API key (null removes it)."""

    model_config = ConfigDict(extra="ignore")

    provider: Literal["anthropic", "openai"]
    key: str | None = Field(default=None, min_length=8, max_length=500)


class _AssistantChoiceRequest(BaseModel):
    """Body of ``POST /api/assistant/provider``: the saved credential to answer with, or off."""

    model_config = ConfigDict(extra="ignore")

    provider: Literal["chatgpt", "anthropic", "openai", "off"]


class _SignInRequest(BaseModel):
    """Body of ``POST /api/assistant/chatgpt/sign-in``: register another account, or not."""

    model_config = ConfigDict(extra="ignore", alias_generator=to_camel, populate_by_name=True)

    new_account: bool = False


def _near_channels(project: TxtInOutProject) -> Keep | None:
    """Whether a station lies within the project's channels, with a margin of about 10 km.

    A regional download holds hundreds of stations far from the basin; only
    those near its channels can be paired with one (by hand or not).
    """
    rows = project.chandeg_con.rows if project.chandeg_con is not None else ()
    if not rows:
        return None
    margin = _NEAR_DEGREES
    south, north = min(r.lat for r in rows) - margin, max(r.lat for r in rows) + margin
    west, east = min(r.lon for r in rows) - margin, max(r.lon for r in rows) + margin

    def keep(lat: float | None, lon: float | None) -> bool:
        if lat is None or lon is None:
            return True
        return south <= lat <= north and west <= lon <= east

    return keep


def _download_view(download: Download, keep: Keep | None = None) -> dict[str, Any]:
    """A Weather Extractor download and its flow datasets, for the find dialog.

    ``near`` counts a dataset's stations that ``keep`` takes (the ones an
    import reads); None without ``keep``.
    """
    nearby: set[str] | None = None
    if keep is not None:
        try:
            places = station_places(download.path)
        except (OSError, ValueError):
            places = {}
        nearby = {
            code
            for d in download.datasets
            for code in d.stations
            if code not in places or keep(places[code][0], places[code][1])
        }
    return {
        "path": str(download.path),
        "name": download.path.name,
        "source": download.source,
        "accessed": download.accessed,
        "period": download.period,
        "datasets": [
            {
                "key": d.key,
                "label": d.label,
                "stations": len(d.stations),
                "near": None if nearby is None else len(set(d.stations) & nearby),
                "comparable": d.comparable,
            }
            for d in download.datasets
        ],
    }


# The margin around the project's channels within which stations are read (about 11 km).
_NEAR_DEGREES = 0.1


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


def _in_state(txtinout: Path, folder: Path) -> str:
    """``folder`` as the project's record names it: under ``swatplusai/`` when it is there."""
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


def _ran_with(config: CalibrationConfig | SensitivityConfig) -> dict[str, str | None]:
    """The executable a calibration or an analysis runs (its file name) and its revision."""
    command = config.executable
    program = Path(command if isinstance(command, Path) else command[0]).name
    return {"executable": program, "swatplus_revision": executable_revision(program)}


def _calibration_executable(txtinout: Path) -> Path | tuple[str, ...] | None:
    """The SWAT+ executable the calibration runs: the one chosen on the Run screen."""
    return remembered_executable(txtinout)


def _postprocess_calibration(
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


def _calibration_plan(
    project: TxtInOutProject, txtinout: Path, block: str, graph: BasinGraph | None = None
) -> tuple[CalibrationConfig, Path]:
    """The configuration and folder ``block`` runs with, once it may run; else ``ValueError``.

    The calibration set up on the screen runs in the newest
    ``swatplusai/runs/calibration/v<N>``, or in a new one for the first block and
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
    if block.endswith("/morris") and index > 0:
        scale = SCALES[[f"iteration{i}/morris" for i in (1, 2, 3)].index(block)]
        issues = setup_issues(view, scale)
        if issues:
            raise ValueError(" ".join(issues))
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
_SCREEN_CALIBRATION = re.compile(r"v\d+")


def _with_job(view: Any, root: Path, job: CalibrationJob | None) -> Any:
    """A calibration started on the screen runs only while its job does: a "running" step
    whose job ended is stopped, and the block its job just started is running."""
    if job is None or not _SCREEN_CALIBRATION.fullmatch(root.name):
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
    their Keep choice; see :func:`~swatplus_ai.api.run_keep.kept_outputs`.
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


class _ComputerSettingsRequest(BaseModel):
    """Body of ``POST /api/settings/computer``."""

    model_config = ConfigDict(extra="ignore", alias_generator=to_camel, populate_by_name=True)

    parallel_runs: int = Field(ge=1, le=4096)


def _computer_settings_view() -> dict[str, Any]:
    return {
        "parallelRuns": computer_settings.parallel_runs(),
        "standardParallelRuns": computer_settings.standard_parallel_runs(),
        "cores": computer_settings.cores(),
    }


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
            title="SWAT+ai: choose the SWAT+ executable",
            filetypes=[("Programs", "*.exe"), ("All files", "*.*")],
            initialdir=str(editor) if editor is not None else None,
        )
    finally:
        root.destroy()
    return chosen or None


def _reveal(folder: Path) -> None:
    """Open ``folder`` in this machine's file manager."""
    if sys.platform == "win32":
        os.startfile(folder)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(folder)])
    else:
        subprocess.Popen(["xdg-open", str(folder)])


class _StationChannelRequest(BaseModel):
    """Body of ``POST /api/observed/station``: what changes for a station (fields left out stay).

    ``channelId`` null goes back to the automatic pairing; ``position`` is
    where the station sits along its channel; ``included`` false leaves it out.
    """

    model_config = ConfigDict(extra="ignore", alias_generator=to_camel, populate_by_name=True)

    station: str = Field(min_length=1, max_length=200)
    channel_id: int | None = None
    position: ChannelPosition | None = None
    included: bool | None = None


def _stations_view(txtinout: Path) -> dict[str, Any]:
    """The imported stations and their pairing, for the Evaluation screen."""
    saved = read_pairings(project_streamflow_dir(txtinout))
    if saved is None:
        return {"source": None, "stations": []}
    source, stations, pairs = saved
    by_code: dict[str, Pairing] = {p.station: p for p in pairs}
    rows = []
    for st in stations:
        pair = by_code.get(st.code)
        rows.append(
            {
                "code": st.code,
                "name": st.name,
                "lat": st.lat,
                "lon": st.lon,
                "areaKm2": st.area_km2,
                "firstDate": st.first_date.isoformat(),
                "lastDate": st.last_date.isoformat(),
                "nDays": st.n_days,
                "channelId": None if pair is None else pair.channel_id,
                "channelName": None if pair is None else pair.channel_name,
                "distanceKm": None if pair is None else pair.distance_km,
                "areaRatio": None if pair is None else pair.area_ratio,
                "match": "unmatched" if pair is None else pair.status,
                "position": "outlet" if pair is None else pair.position,
                "series": st.series,
            }
        )
    return {"source": str(source), "stations": rows}


_LAST_SEARCH_FILE = "last_search.json"


def _search_folder(text: str) -> Path:
    """The folder a typed or pasted path names: quotes and blanks around it dropped, a file's folder.

    Windows Explorer's "Copy as path" puts the path between double quotes.
    """
    cleaned = text.strip().strip('"').strip("'").strip()
    path = Path(cleaned).expanduser()
    if path.is_file():
        path = path.parent
    if not path.is_dir():
        raise ValueError(f"no folder {cleaned}")
    return path.resolve()


def _last_search(settings: Path) -> Path | None:
    """The folder searched last for this project (kept in ``settings``), when it still exists."""
    try:
        saved = json.loads((settings / _LAST_SEARCH_FILE).read_text(encoding="utf-8"))
        folder = Path(saved["folder"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return folder if folder.is_dir() else None


def _remember_search(settings: Path, folder: Path) -> None:
    try:
        settings.mkdir(parents=True, exist_ok=True)
        (settings / _LAST_SEARCH_FILE).write_text(
            json.dumps({"folder": str(folder)}, indent=2) + "\n", encoding="utf-8"
        )
    except OSError:  # a read-only project: the search still answers
        pass


def _ask_download_folder(start: str | None = None) -> str | None:
    """The folder chosen in this machine's folder dialog (opened at ``start``), or None."""
    import tkinter
    from tkinter import filedialog

    root = tkinter.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        chosen = filedialog.askdirectory(
            title="SWAT+ai: choose the folder of a Weather Extractor download (or a folder above it)",
            initialdir=start if start and Path(start).is_dir() else None,
            mustexist=True,
        )
    finally:
        root.destroy()
    return chosen or None


def _ask_csv_file() -> str | None:
    """The CSV file chosen in this machine's file dialog, or None when cancelled."""
    import tkinter
    from tkinter import filedialog

    root = tkinter.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        chosen = filedialog.askopenfilename(
            title="SWAT+ai: choose the observed flow file (CSV)",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
        )
    finally:
        root.destroy()
    return chosen or None


SESSION_HEADER = "x-swatplus-token"


# What the window may load and run: the app's own scripts, styles, fonts and
# API, nothing from elsewhere, no plugin, frame or other page around it.
# Inline styles stay allowed (the charts and the UI set style attributes);
# inline scripts and eval do not (the built UI has none).
CONTENT_SECURITY_POLICY: Final = "; ".join(
    (
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data: blob:",
        "font-src 'self' data:",
        "connect-src 'self'",
        "object-src 'none'",
        "frame-src 'none'",
        "frame-ancestors 'none'",
        "base-uri 'none'",
        "form-action 'self'",
    )
)
_SECURITY_HEADERS: Final = (
    (b"content-security-policy", CONTENT_SECURITY_POLICY.encode("ascii")),
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
)


class _SecurityHeaders:
    """Pure ASGI middleware: every answer carries the content security policy."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def with_headers(message: ASGIMessage) -> None:
            if message["type"] == "http.response.start":
                names = {name.lower() for name, _ in message.get("headers", [])}
                extra = [(n, v) for n, v in _SECURITY_HEADERS if n not in names]
                message["headers"] = [*message.get("headers", []), *extra]
            await send(message)

        await self.app(scope, receive, with_headers)


class _SessionToken:
    """Pure ASGI middleware: an ``/api/`` request without the session key gets 403.

    The UI's files (``/``, ``/assets/...``) need no key: the key is in the
    address the window opens, not in the page the server sends.
    """

    def __init__(self, app: ASGIApp, token: str) -> None:
        self.app = app
        self.token = token.encode("utf-8")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"].startswith("/api/"):
            given = dict(scope["headers"]).get(SESSION_HEADER.encode("ascii"), b"")
            if not hmac.compare_digest(given, self.token):
                detail = "this request does not carry the key of the SWAT+ai window"
                refused = JSONResponse(status_code=403, content={"detail": detail})
                await refused(scope, receive, send)
                return
        await self.app(scope, receive, send)


class _ProjectRoutes:
    """Pure ASGI middleware: ``/api/*`` requests go to the open project's app."""

    def __init__(self, app: ASGIApp, current: _OpenProject) -> None:
        self.app = app
        self.current = current

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        project_app = self.current.app
        if (
            project_app is not None
            and scope["type"] == "http"
            and scope["path"].startswith("/api/")
            and scope["path"] not in _SERVER_PATHS
        ):
            project_app.state.calibration_job = self.current.calibration
            await project_app(scope, receive, send)
            return
        await self.app(scope, receive, send)


class _ExplainRequest(BaseModel):
    """Body of ``POST /api/setup-check/explain``: which finding to detail."""

    model_config = ConfigDict(extra="ignore", alias_generator=to_camel, populate_by_name=True)

    finding_id: str = Field(min_length=1, max_length=200)


class _EtImportRequest(BaseModel):
    """Body of ``POST /api/observed/et/import``: the file, and the dataset to keep of it."""

    model_config = ConfigDict(extra="ignore")

    path: str = Field(min_length=1, max_length=1000)
    source: str | None = Field(default=None, max_length=40)


class _OpenProjectRequest(BaseModel):
    """Body of ``POST /api/project/open``."""

    model_config = ConfigDict(extra="ignore")

    path: str = Field(min_length=1, max_length=1000)


def _json_only(request: Request) -> JSONResponse | None:
    # A JSON body forces a CORS preflight, which this server never grants,
    # so a page from another origin cannot open projects or dialogs here.
    if request.headers.get("content-type", "").startswith("application/json"):
        return None
    return JSONResponse(status_code=415, content={"detail": "send application/json"})


def _ask_folder() -> str | None:
    """The folder chosen in this machine's folder dialog, or None when cancelled."""
    import tkinter
    from tkinter import filedialog

    root = tkinter.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        chosen = filedialog.askdirectory(
            title="SWAT+ai: choose the SWAT+ project folder or its TxtInOut folder",
            mustexist=True,
        )
    finally:
        root.destroy()
    return chosen or None


# The backends that answered a question in this process: a saved key is
# only known to work once it has, and no paid call is made to find out.
_ANSWERED: weakref.WeakSet[Any] = weakref.WeakSet()

_USES: Final[dict[str, str]] = {
    "chatgpt": "plan",
    "anthropic": "api_key",
    "openai": "api_key",
    "mock": "offline",
}


def _assistant_info_response(
    backend: LLMBackend | None, model: str | None, extra: Mapping[str, Any] | None = None
) -> JSONResponse:
    """Which AI answers, how it is paid, what is saved and what was chosen (no secret)."""
    provider = None if backend is None else _provider_name(backend)
    saved = credentials.saved_credentials()
    account = chatgpt.SessionStore().last_account()
    info = AssistantInfoVM(
        connected=backend is not None,
        provider=provider,
        # a ChatGPT sign-in answers with the model picked for its account
        model=model or getattr(backend, "model", None),
        use=None if provider is None else _USES.get(provider),
        saved=list(saved.providers),
        choice=credentials.read_choice(),
        store_problem=saved.problem,
        chatgpt_account=None if account is None else (account.email or "ChatGPT account"),
        verified=backend is not None and backend in _ANSWERED,
    )
    return JSONResponse(content={**info.model_dump(by_alias=True), **(extra or {})})


def _saved_findings(txtinout: Path) -> tuple[Finding, ...]:
    """The findings of the project's last setup check, as it saved them (none when absent)."""
    try:
        raw = json.loads(project_setup_findings_file(txtinout).read_text(encoding="utf-8"))
        return tuple(Finding.model_validate(item) for item in raw)
    except (OSError, ValueError, TypeError):
        return ()


def _project_app(
    project_path: Path,
    *,
    observed: Path | None,
    backend: LLMBackend | None,
    model: str | None,
    calibration: Path | None,
    read_progress: Progress | None = None,
    rule_progress: Progress | None = None,
    reuse: FastAPI | None = None,
    run_rules: bool = True,
) -> FastAPI:
    """The ``/api/*`` routes of one project, parsed and checked here.

    Every route serves from this snapshot; the caches below live as long
    as the project stays open. ``read_progress`` and ``rule_progress``
    follow the read and the setup rules (the setup check's progress bar).
    ``reuse`` takes the parsed project and its findings from another
    project app (to attach other observed data without reading the
    project again). Without ``observed``, the stations imported into the
    project's ``swatplusai/observed/streamflow/`` are attached when there are any.
    Without ``run_rules`` the setup rules do not run: the findings are
    those the project's last setup check saved (none before the first),
    so opening a project costs only its reading. Raises
    :class:`ProjectLoadError`.
    """
    if observed is None and (project_streamflow_dir(project_path) / INDEX_FILENAME).is_file():
        observed = project_streamflow_dir(project_path)
    try:
        if reuse is not None:
            base: TxtInOutProject = reuse.state.base_project
            findings: tuple[Finding, ...] = reuse.state.findings
        else:
            base = TxtInOutProject.read(project_path, progress=read_progress)
        project = base.with_observed(read_gauge_index(observed)) if observed is not None else base
        if reuse is None:
            findings = (
                tuple(
                    DiagnosticEngine.from_builtin_rules().run(
                        project, stage="setup", progress=rule_progress
                    )
                )
                if run_rules
                else _saved_findings(project_path)
            )
    except Exception as exc:
        # Parser and rule failures come in several types (ParseError,
        # UnsupportedSwatPlusVersionError, OSError, ...); the caller only
        # needs one to catch and the reason to show.
        raise ProjectLoadError(f"cannot load the SWAT+ project at {project_path}: {exc}") from exc
    ready = not any(f.severity == "error" for f in findings)
    if calibration is not None:
        try:  # a typo in the folder or YAML should stop the server, as a bad project does
            find_calibration(project_path, calibration)
        except Exception as exc:
            raise ProjectLoadError(f"cannot read the calibration {calibration}: {exc}") from exc

    app = FastAPI(
        title="swatplus-ai project",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    name, named = read_project_name(project_path)
    app.state.project_meta = to_project_meta(project, ready_to_run=ready, name=name, named=named)
    app.state.findings = findings
    app.state.base_project = base
    app.state.project = project
    app.state.source = _ProjectSource(project_path, observed, calibration)

    @app.get("/api/project")
    def _project() -> JSONResponse:
        return JSONResponse(content=app.state.project_meta.model_dump(by_alias=True))

    @app.post("/api/project/name")
    async def _name_project(request: Request) -> JSONResponse:
        """Keep the name the user gives the project (its folder is often just TxtInOut)."""
        refused = _json_only(request)
        if refused is not None:
            return refused
        try:
            body = await request.json()
            given = body.get("name") if isinstance(body, dict) else None
            if not isinstance(given, str):
                raise ValueError("give the project a name")
            name = await asyncio.to_thread(write_project_name, project_path, given)
        except ValueError as exc:
            return JSONResponse(status_code=422, content={"detail": str(exc)})
        except OSError as exc:
            detail = f"cannot keep the name in the project's swatplusai folder: {exc}"
            return JSONResponse(status_code=503, content={"detail": detail})
        app.state.project_meta = app.state.project_meta.model_copy(
            update={"name": name, "named": True}
        )
        return JSONResponse(content=app.state.project_meta.model_dump(by_alias=True))

    @app.get("/api/findings")
    def _findings() -> JSONResponse:
        payload = [to_finding_vm(f).model_dump(by_alias=True) for f in findings]
        return JSONResponse(content=payload)

    @app.get("/api/landuse")
    def _landuse() -> JSONResponse:
        slices = to_landuse_slices(project)
        return JSONResponse(content=[s.model_dump(by_alias=True) for s in slices])

    @app.get("/api/soils")
    def _soils() -> JSONResponse:
        slices = to_soil_slices(project)
        return JSONResponse(content=[s.model_dump(by_alias=True) for s in slices])

    @functools.cache
    def network() -> dict[str, Any] | None:
        return basin_network(project, basin_graph())  # the graph the calibration setup uses too

    @app.get("/api/network")
    def _network() -> JSONResponse:
        """The channels as points joined to the one downstream: the basin drawn without GIS files."""
        try:
            drawing = network()
        except Exception as exc:  # an unusual layout the basin graph cannot read
            return JSONResponse(status_code=501, content={"detail": f"/api/network: {exc}"})
        if drawing is None:
            detail = "/api/network needs chandeg.con (the channels and their coordinates)."
            return JSONResponse(status_code=501, content={"detail": detail})
        return JSONResponse(content=drawing)

    # The first request converts a channel output to parquet; the UI asks
    # for gauges and the hydrograph at once, so build one at a time.
    series_lock = threading.Lock()

    @functools.cache
    def gauge_fits() -> list[GaugeFitVM]:
        return to_gauge_fit_vms(
            project_gauge_fits(project, project.observed, timestep=step) for step in _TIMESTEPS
        )

    def model_flow(model: str, timestep: str) -> pd.DataFrame | None:
        """A calibrated model's band at ``timestep``, or None when it has none."""
        return read_band(series_cache_dir(project_path), model, timestep)

    def banded_pairs(
        gauge: Gauge, band: pd.DataFrame, names: Mapping[str, str], timestep: Timestep
    ) -> tuple[AlignedPairs, pd.DataFrame] | None:
        """A gauge paired with a calibrated model's mean flow, and the model's rows at it.

        None when the model has no flow at the gauge's channel or the gauge
        no file at ``timestep``, or when the two do not overlap.
        """
        rows = band[band["name"] == names.get(gauge.code)].set_index("date")
        has_file = gauge.daily_file if timestep == "daily" else gauge.monthly_file
        if rows.empty or has_file is None:
            return None
        try:
            paired = align_series(gauge.read_series(timestep), rows["flo_out"], timestep=timestep)
        except ValueError:
            return None
        return paired, rows

    def band_fields(
        gauge: Gauge | None, band: pd.DataFrame | None, names: Mapping[str, str], step: Timestep
    ) -> dict[str, Any]:
        """The p-factor and r-factor of a calibrated model at a gauge, over its common window."""
        if band is None:
            return {"band_note": f"the calibrated model has no {step} flow"}
        paired = None if gauge is None else banded_pairs(gauge, band, names, step)
        if paired is None:
            return {"band_note": "the calibrated model has no band at this gauge"}
        pairs, rows = paired
        when = pairs.pairs.index
        factors = band_factors(
            pairs.pairs["obs"],
            rows["flo_out_p025"].reindex(when),
            rows["flo_out_p975"].reindex(when),
        )
        return {
            "p_factor": factors.p_factor,
            "r_factor": factors.r_factor,
            "band_note": factors.note,
        }

    def model_fits(model: str) -> list[GaugeFitVM]:
        """The gauges scored against a calibrated model's mean flow (the accepted sets' mean).

        Each row adds the band's p-factor and r-factor, computed here once
        over the gauge's common window (the screen no longer computes them).
        """
        index: GaugeIndex = project.observed
        channels = check_channels(index.gauges, project)
        bands = {step: model_flow(model, step) for step in _TIMESTEPS}
        reports = []
        for step in _TIMESTEPS:
            band = bands[step]
            simulated = (
                pd.DataFrame(index=pd.DatetimeIndex([], name="date"))
                if band is None
                else band.pivot_table(index="date", columns="name", values="flo_out")
            )
            reports.append(
                score_gauges(index, channels, simulated, timestep=step, simulated_source=model)
            )
        by_code = {g.code: g for g in index.gauges}
        return [
            vm.model_copy(
                update=band_fields(
                    by_code.get(vm.code), bands[vm.timestep], channels.names, vm.timestep
                )
            )
            for vm in to_gauge_fit_vms(reports)
        ]

    @app.get("/api/gauges")
    def _gauges(source: str = "last") -> JSONResponse:
        if project.observed is None:
            return _no_observed("/api/gauges")
        with series_lock:
            fits = gauge_fits() if source == "last" else model_fits(source)
        return JSONResponse(content=[vm.model_dump(by_alias=True) for vm in fits])

    @app.get("/api/hydrograph")
    def _hydrograph(
        gauge: str | None = None,
        timestep: Literal["daily", "monthly"] = "monthly",
        source: str = "last",
    ) -> JSONResponse:
        """Observed and simulated flow of a gauge; a calibrated model adds its 95 % band."""
        if project.observed is None:
            return _no_observed("/api/hydrograph")
        index: GaugeIndex = project.observed
        candidates = [g for g in index.gauges if gauge is None or g.code == gauge]
        if not candidates:
            return JSONResponse(status_code=404, content={"detail": f"unknown gauge {gauge!r}"})
        if source != "last":
            band = model_flow(source, timestep)
            if band is None:
                detail = f"no calibrated model {source!r} with {timestep} flow"
                return JSONResponse(status_code=404, content={"detail": detail})
            names = check_channels(candidates, project).names
            for candidate in candidates:
                paired = banded_pairs(candidate, band, names, timestep)
                if paired is None:
                    continue
                model_pairs, rows = paired
                points = to_hydrograph_points(
                    model_pairs, low=rows["flo_out_p025"], high=rows["flo_out_p975"]
                )
                return JSONResponse(content=points)
        with series_lock:
            for candidate in candidates if source == "last" else ():
                pairs = project_gauge_pairs(project, candidate, timestep=timestep)
                if pairs is not None:
                    return JSONResponse(content=to_hydrograph_points(pairs))
        which = "any gauge" if gauge is None else f"gauge {gauge}"
        return JSONResponse(
            status_code=404,
            content={"detail": f"no {timestep} observed and simulated flow to pair for {which}"},
        )

    @functools.cache
    def channel_names() -> dict[int, str]:
        try:
            return {c.id: c.name for c in project.topology.graph().channels.values()}
        except Exception:  # names are a nicety; the screen falls back to channel numbers
            return {}

    @functools.cache
    def basin_graph() -> BasinGraph | None:
        try:
            return project.topology.graph()
        except Exception:  # an unusual layout: the setup shows the stations without outlets
            return None

    app.state.basin_graph = basin_graph

    def calibration_setup() -> Any:
        return setup_view(project, project_path, read_setup(project_path), graph=basin_graph())

    def calibration_job() -> CalibrationJob | None:
        return getattr(app.state, "calibration_job", None)

    @app.get("/api/calibration")
    def _calibration() -> JSONResponse:
        """The project's calibration; the plan of the one set up on the screen when none
        started, or when a new one was asked for."""
        fresh = calibration is None and read_setup(project_path).new_calibration
        found = None if fresh else find_calibration(project_path, calibration)
        if found is None:
            plan = plan_view(calibration_setup(), read_options(project_path).effective)
            return JSONResponse(content=plan.model_dump(by_alias=True))
        config, root = found
        names = channel_names() if _same_project(Path(config.project), project_path) else None
        view = calibration_view(config, root, channel_names=names)
        view = _with_job(view, root, calibration_job())
        return JSONResponse(content=view.model_dump(by_alias=True))

    @app.post("/api/calibration/new")
    async def _new_calibration(request: Request) -> JSONResponse:
        """Set up a new calibration: the screen shows the plan again, the results so far stay
        in their folder, and the next block starts in a new one."""
        if not request.headers.get("content-type", "").startswith("application/json"):
            return JSONResponse(status_code=415, content={"detail": "send application/json"})
        job = calibration_job()
        if job is not None and job.running():
            detail = "a calibration block is running: stop it before starting a new calibration"
            return JSONResponse(status_code=409, content={"detail": detail})
        saved = read_setup(project_path)
        await asyncio.to_thread(
            write_setup, project_path, saved.model_copy(update={"new_calibration": True})
        )
        plan = plan_view(calibration_setup(), read_options(project_path).effective)
        return JSONResponse(content=plan.model_dump(by_alias=True))

    @app.post("/api/calibration/reset")
    async def _reset_calibration_block(request: Request) -> JSONResponse:
        """Start a stopped or finished block of the screen's calibration again.

        Its runs and those of the blocks after it are deleted (they start
        from its results); the blocks before stay. The block runs next with
        the setup and Settings as they are then.
        """
        refused = _json_only(request)
        if refused is not None:
            return refused
        job = calibration_job()
        if job is not None and job.running():
            detail = "a calibration block is running: stop it before resetting a block"
            return JSONResponse(status_code=409, content={"detail": detail})
        try:
            body = await request.json()
            block = body.get("block") if isinstance(body, dict) else None
            if not isinstance(block, str) or not block:
                raise ValueError("name the block to reset")
        except ValueError as exc:
            return JSONResponse(status_code=422, content={"detail": str(exc)})
        found = None if calibration is not None else find_calibration(project_path, None)
        if found is None or not _SCREEN_CALIBRATION.fullmatch(found[1].name):
            detail = "only a calibration set up on the screen can have a block reset here"
            return JSONResponse(status_code=409, content={"detail": detail})
        config, root = found
        view = _with_job(calibration_view(config, root), root, job)
        status = next((b.status for b in view.blocks if b.id == block), None)
        if status is None:
            return JSONResponse(status_code=422, content={"detail": f"no block {block!r}"})
        if status not in ("stopped", "finished"):
            detail = f"block {block} is {status}: only a stopped or finished block can be reset"
            return JSONResponse(status_code=409, content={"detail": detail})
        removed = await asyncio.to_thread(reset_steps, config, root, block)
        try:
            note_analysis(
                project_path,
                "calibrations",
                {"id": root.name, "folder": _in_state(project_path, root), **_ran_with(config)},
                block={
                    "block": block,
                    "status": "reset",
                    "finished_at": datetime.datetime.now()
                    .astimezone()
                    .isoformat(timespec="seconds"),
                    "blocks_removed": list(removed),
                },
            )
        except OSError:
            _LOG.warning("cannot keep the reset in %s's record", project_path, exc_info=True)
        fresh = calibration_view(config, root, channel_names=channel_names())
        return JSONResponse(content=_with_job(fresh, root, job).model_dump(by_alias=True))

    def final_view(config: CalibrationConfig, root: Path) -> dict[str, Any]:
        """The post-processing of the screen's calibration: its final ranges and model."""
        model = next(
            (m for m in read_models(series_cache_dir(project_path)) if m["id"] == model_id(root)),
            None,
        )
        path = root / FINAL_RANGES
        rows = pd.read_csv(path).to_dict(orient="records") if path.is_file() else []
        return {
            "calibration": root.name,
            "lastBlock": last_step(config),
            "model": None
            if model is None
            else {"id": model["id"], "label": model["label"], "accepted": model["accepted"]},
            "ranges": [
                {
                    "parameter": r["parameter"],
                    "change": r["change"],
                    "initialMin": r["initial_min"],
                    "initialMax": r["initial_max"],
                    "finalMin": r["final_min"],
                    "finalMax": r["final_max"],
                }
                for r in rows
            ],
        }

    @app.get("/api/calibration/final")
    def _calibration_final() -> JSONResponse:
        """The final ranges and the calibrated model of the screen's calibration (none yet: empty)."""
        found = None if calibration is not None else find_calibration(project_path, None)
        if found is None:
            return JSONResponse(content={"calibration": None, "model": None, "ranges": []})
        return JSONResponse(content=final_view(*found))

    @app.post("/api/calibration/postprocess")
    async def _postprocess_again(request: Request) -> JSONResponse:
        """Post-process the screen's calibration again (its last block must have finished)."""
        refused = _json_only(request)
        if refused is not None:
            return refused
        job = calibration_job()
        if job is not None and job.running():
            detail = "a calibration block is running: wait for it to end"
            return JSONResponse(status_code=409, content={"detail": detail})
        found = None if calibration is not None else find_calibration(project_path, None)
        if found is None:
            return JSONResponse(
                status_code=409, content={"detail": "no calibration to post-process"}
            )
        config, root = found
        try:
            await asyncio.to_thread(
                _postprocess_calibration, config, root, project_path, basin_graph()
            )
        except (OSError, ValueError) as exc:
            return JSONResponse(status_code=409, content={"detail": str(exc)})
        return JSONResponse(content=final_view(config, root))

    @app.get("/api/evaluation/sources")
    def _evaluation_sources() -> JSONResponse:
        """What the Evaluation can show: the last run, and each calibrated model."""
        models = read_models(series_cache_dir(project_path))
        return JSONResponse(
            content=[{"id": "last", "label": "Last run (Run SWAT+)", "accepted": None}]
            + [{"id": m["id"], "label": m["label"], "accepted": m["accepted"]} for m in models]
        )

    @app.get("/api/calibration/setup")
    def _calibration_setup() -> JSONResponse:
        """The setup of the screen's calibration: stations and roles, criteria, period, parameters."""
        return JSONResponse(content=calibration_setup().model_dump(by_alias=True, mode="json"))

    @app.post("/api/calibration/setup")
    async def _set_calibration_setup(request: Request) -> JSONResponse:
        if not request.headers.get("content-type", "").startswith("application/json"):
            return JSONResponse(status_code=415, content={"detail": "send application/json"})
        try:
            ask = SetupRequest.model_validate(await request.json())
        except ValueError as exc:
            return JSONResponse(status_code=422, content={"detail": str(exc)})
        keep = read_setup(project_path).new_calibration
        await asyncio.to_thread(write_setup, project_path, ask.stored(new_calibration=keep))
        return JSONResponse(content=calibration_setup().model_dump(by_alias=True, mode="json"))

    @app.get("/api/calibration/parameters")
    def _calibration_parameters() -> JSONResponse:
        """The parameters SWAT+ can calibrate in the project (its cal_parms.cal)."""
        return JSONResponse(content=parameter_catalog(project))

    def _calibration_block(path: str, build: Any) -> JSONResponse:
        found = find_calibration(project_path, calibration)
        if found is None:
            detail = (
                f"{path} found no calibration; start serve with --calibration <folder or YAML>."
            )
            return JSONResponse(status_code=501, content={"detail": detail})
        config, root = found
        try:
            view = build(config, root)
        except (BlockNotReady, KeyError, ValueError, FileNotFoundError) as exc:
            return JSONResponse(status_code=404, content={"detail": str(exc).strip("'\"")})
        return JSONResponse(content=view.model_dump(by_alias=True))

    @app.get("/api/calibration/runs")
    def _calibration_runs(block: str) -> JSONResponse:
        return _calibration_block(
            "/api/calibration/runs", lambda config, root: calibration_runs(config, root, block)
        )

    @app.get("/api/calibration/hydrograph")
    def _calibration_hydrograph(block: str, gauge: int | None = None) -> JSONResponse:
        def build(config: Any, root: Path) -> Any:
            names = channel_names() if _same_project(Path(config.project), project_path) else None
            return calibration_hydrograph(config, root, block, gauge, channel_names=names)

        return _calibration_block("/api/calibration/hydrograph", build)

    def _no_hru_outputs(path: str) -> JSONResponse | None:
        if project.outputs.hru_wb_aa is None:
            detail = f"{path} needs the HRU average annual outputs of a run (hru_wb_aa.txt)."
            return JSONResponse(status_code=501, content={"detail": detail})
        return None

    @functools.cache
    def balance_options() -> BalanceOptionsVM:
        return to_balance_options_vm(*metrics_balance.balance_options(project))

    @functools.cache
    def carbon_tables() -> dict[str, Any]:
        return metrics_balance.read_hru_carbon(Path(project.outputs.folder))

    @functools.lru_cache(maxsize=64)
    def balance_view(scope: Literal["basin", "subbasin", "hru"], ident: str) -> BalanceViewVM:
        result = metrics_balance.balance(project, scope, ident, carbon_tables=carbon_tables())
        return to_balance_vm(result)

    @app.get("/api/balance/options")
    def _balance_options() -> JSONResponse:
        missing = _no_hru_outputs("/api/balance/options")
        if missing is not None:
            return missing
        return JSONResponse(content=balance_options().model_dump(by_alias=True))

    @app.get("/api/balance")
    def _balance(
        scope: Literal["basin", "subbasin", "hru"] = "basin", id: str = "basin"
    ) -> JSONResponse:
        missing = _no_hru_outputs("/api/balance")
        if missing is not None:
            return missing
        try:
            view = balance_view(scope, id)
        except (KeyError, ValueError) as exc:
            return JSONResponse(status_code=404, content={"detail": str(exc).strip("'\"")})
        return JSONResponse(content=view.model_dump(by_alias=True))

    @functools.cache
    def lai_view() -> LaiCurvesVM | None:
        curves = lai_curves(project)
        return None if curves is None else to_lai_curves_vm(curves)

    @app.get("/api/calibration/options")
    def _calibration_options() -> JSONResponse:
        """The project's advanced calibration options, with the standard values."""
        return JSONResponse(content=options_view(read_options(project_path)))

    @app.post("/api/calibration/options")
    async def _set_calibration_options(request: Request) -> JSONResponse:
        """Keep the standard method or the user's own values for the project."""
        if not request.headers.get("content-type", "").startswith("application/json"):
            return JSONResponse(status_code=415, content={"detail": "send application/json"})
        try:
            options = CalibrationOptions.model_validate(await request.json())
        except ValueError as exc:
            return JSONResponse(status_code=422, content={"detail": str(exc)})
        await asyncio.to_thread(write_options, project_path, options)
        return JSONResponse(content=options_view(options))

    @app.get("/api/outputs")
    def _outputs() -> JSONResponse:
        """The output files to plot, with their variables and objects."""
        return JSONResponse(content=output_files(project))

    @app.get("/api/outputs/series")
    def _output_series(file: str, variable: str, objects: str) -> JSONResponse:
        """One variable of some objects (comma-separated) of one output file."""
        try:
            with series_lock:  # the first request of a file converts it to parquet
                rows = output_series(project, file, variable, objects.split(","))
        except ValueError as exc:
            return JSONResponse(status_code=422, content={"detail": str(exc)})
        return JSONResponse(content=rows)

    @app.get("/api/lai")
    def _lai() -> JSONResponse:
        with series_lock:  # the first request converts hru_pw_mon to parquet
            view = lai_view()
        if view is None:
            detail = (
                "/api/lai needs the HRU plant outputs by month (hru_pw_mon.txt) or by day: "
                "set the print.prt hru_pw monthly flag and run SWAT+ again."
            )
            return JSONResponse(status_code=501, content={"detail": detail})
        return JSONResponse(content=view.model_dump(by_alias=True))

    @functools.cache
    def lsu_et() -> tuple[pd.DataFrame, bool | None] | None:
        return simulated_et(project)

    def _no_lsu_outputs(path: str) -> JSONResponse:
        detail = (
            f"{path} needs the landscape unit water balance by month (lsunit_wb_mon.txt): "
            "set the print.prt lsunit_wb monthly flag and run SWAT+ again."
        )
        return JSONResponse(status_code=501, content={"detail": detail})

    @app.get("/api/et")
    def _et() -> JSONResponse:
        """Simulated against observed monthly ET by landscape unit (LSU)."""
        with series_lock:  # the first request converts lsunit_wb_mon to parquet
            simulated = lsu_et()
        if simulated is None:
            return _no_lsu_outputs("/api/et")
        table, listed = simulated
        view = et_comparison(
            table,
            read_observed_et(project_path),
            record=read_et_import(project_path),
            listed_in_files_out=listed,
            lsus=project_lsus(project),
            graph=basin_graph(),
        )
        return JSONResponse(content=view.model_dump(by_alias=True))

    @app.get("/api/et/series")
    def _et_series(lsus: str) -> JSONResponse:
        """Month by month, the simulated and observed ET of some LSUs (``lsus=11,12``)."""
        try:
            wanted = [int(t) for t in lsus.split(",") if t.strip()]
        except ValueError:
            return JSONResponse(status_code=422, content={"detail": "lsus: LSUIDs, as in 11,12"})
        if not wanted or len(wanted) > 12:
            return JSONResponse(status_code=422, content={"detail": "lsus: 1 to 12 LSUIDs"})
        with series_lock:
            simulated = lsu_et()
        if simulated is None:
            return _no_lsu_outputs("/api/et/series")
        try:
            view = et_series(simulated[0], read_observed_et(project_path), wanted)
        except KeyError as exc:
            return JSONResponse(status_code=404, content={"detail": str(exc).strip("'\"")})
        return JSONResponse(content=view.model_dump(by_alias=True))

    @app.get("/api/observed/et")
    def _observed_et() -> JSONResponse:
        """The observed ET imported into the project, or null."""
        record = read_et_import(project_path)
        return JSONResponse(content=None if record is None else record.model_dump(by_alias=True))

    @app.post("/api/observed/et/import")
    async def _import_observed_et(request: Request) -> JSONResponse:
        """Import an observed ET file by LSU (``{"path": ..., "source": "modis"}``)."""
        refused = _json_only(request)
        if refused is not None:
            return refused
        try:
            ask = _EtImportRequest.model_validate(await request.json())
            record = await asyncio.to_thread(
                import_et,
                project_path,
                Path(ask.path),
                project_lsus(project),
                source=ask.source,
            )
        except (ValueError, OSError) as exc:
            return JSONResponse(status_code=422, content={"detail": str(exc)})
        return JSONResponse(content=record.model_dump(by_alias=True))

    @app.post("/api/observed/et/clear")
    async def _clear_observed_et(request: Request) -> JSONResponse:
        refused = _json_only(request)
        if refused is not None:
            return refused
        await asyncio.to_thread(clear_et, project_path)
        return JSONResponse(content=None)

    chat_lock = asyncio.Lock()
    chat_sessions: list[ChatSession] = []

    def chat_session() -> ChatSession:
        # Built on the first question, so the evaluation rules (and, with
        # observed data, the gauge fits) only run when someone asks.
        if not chat_sessions:
            assert backend is not None
            with series_lock:
                evaluation = DiagnosticEngine.from_builtin_rules().run(project, stage="evaluation")
            chat_sessions.append(
                ChatSession(
                    project_path=project_path,
                    summary=ProjectSummary.from_project(project),
                    findings=tuple(findings),
                    evaluation=tuple(evaluation),
                    names=swatplus_names(project),
                    backend=backend,
                    store=ChatStore.new(project_chats_dir(project_path)),
                    model=model,
                )
            )
        return chat_sessions[0]

    @app.get("/api/assistant")
    def _assistant_info() -> JSONResponse:
        return _assistant_info_response(backend, model)

    @app.post("/api/assistant")
    async def _assistant(request: Request) -> Response:
        if backend is None:
            detail = "/api/assistant needs an LLM backend; start the server with swatplus-ai serve."
            return JSONResponse(status_code=501, content={"detail": detail})
        if not request.headers.get("content-type", "").startswith("application/json"):
            # A JSON body forces a CORS preflight, which this server never
            # grants, so a page from another origin cannot spend the LLM key.
            return JSONResponse(status_code=415, content={"detail": "send application/json"})
        try:
            ask = _AssistantRequest.model_validate(await request.json())
        except ValueError as exc:
            return JSONResponse(status_code=422, content={"detail": str(exc)})
        chunks: asyncio.Queue[str | None] = asyncio.Queue()

        async def answer() -> None:
            try:
                async with chat_lock:
                    session = await asyncio.to_thread(chat_session)
                    response = await session.ask(
                        ask.text,
                        stream=True,
                        on_delta=chunks.put_nowait,
                        brief=ask.mode == "concise",
                        screen=ask.screen,
                    )
                _ANSWERED.add(backend)
                note = unknown_citations_note(response.unknown_citations)
                if note:
                    chunks.put_nowait(note)
            except LLMError as exc:
                chunks.put_nowait(f"\n\nLLM unavailable: {exc}")
            except Exception as exc:
                # Raised past here it would cut the stream, which the
                # browser shows only as "network error".
                _LOG.exception("the assistant could not answer")
                chunks.put_nowait(f"\n\nThe assistant hit an error in SWAT+ai: {exc}")
            finally:
                chunks.put_nowait(None)

        task = asyncio.create_task(answer())

        async def body() -> AsyncIterator[str]:
            while (chunk := await chunks.get()) is not None:
                yield chunk
            await task

        return StreamingResponse(body(), media_type="text/plain; charset=utf-8")

    @app.post("/api/setup-check/explain")
    async def _explain_finding(request: Request) -> Response:
        """The AI details one setup-check finding; a fixed question, no free text."""
        if backend is None:
            detail = "/api/setup-check/explain needs an LLM backend."
            return JSONResponse(status_code=501, content={"detail": detail})
        refused = _json_only(request)
        if refused is not None:
            return refused
        try:
            ask = _ExplainRequest.model_validate(await request.json())
        except ValueError as exc:
            return JSONResponse(status_code=422, content={"detail": str(exc)})
        finding = next((f for f in app.state.findings if f.id == ask.finding_id), None)
        if finding is None:
            detail = f"no finding {ask.finding_id!r} in this project's setup check"
            return JSONResponse(status_code=404, content={"detail": detail})
        chunks: asyncio.Queue[str | None] = asyncio.Queue()

        async def answer() -> None:
            try:
                messages, passages = await asyncio.to_thread(
                    build_grounded_finding_detail_prompt,
                    finding,
                    ProjectSummary.from_project(project),
                    cache_dir=project_retrieval_cache_dir(project_path),
                )
                written: list[str] = []
                async for delta in backend.stream(messages, model=model):
                    written.append(delta)
                    chunks.put_nowait(delta)
                _ANSWERED.add(backend)
                handles = collect_handles([finding], passages)
                checked = format_module1_response("".join(written), handles)
                note = unknown_citations_note(checked.unknown_citations)
                if note:
                    chunks.put_nowait(note)
            except LLMError as exc:
                chunks.put_nowait(f"\n\nLLM unavailable: {exc}")
            except Exception as exc:  # see /api/assistant: a cut stream reads "network error"
                _LOG.exception("the assistant could not explain %s", ask.finding_id)
                chunks.put_nowait(f"\n\nThe assistant hit an error in SWAT+ai: {exc}")
            finally:
                chunks.put_nowait(None)

        task = asyncio.create_task(answer())

        async def body() -> AsyncIterator[str]:
            while (chunk := await chunks.get()) is not None:
                yield chunk
            await task

        return StreamingResponse(body(), media_type="text/plain; charset=utf-8")

    for path in _UNIMPLEMENTED_PATHS:
        _register_not_implemented(app, path)

    return app


def unknown_citations_note(unknown: Sequence[str]) -> str:
    """The line ending an answer that cites ``[doc:<id>]`` passages it was not given ("" if none)."""
    if not unknown:
        return ""
    cited = ", ".join(f"[doc:{handle}]" for handle in unknown)
    return f"\n\n_Not among the documentation passages SWAT+ai gave the AI: {cited}._"


def _same_project(a: Path, b: Path) -> bool:
    """Whether two project paths (Editor root or TxtInOut) name the same TxtInOut folder."""
    from swatplus_ai.project_state import resolve_txtinout_dir

    try:
        return resolve_txtinout_dir(a).resolve() == resolve_txtinout_dir(b).resolve()
    except (OSError, ValueError):
        return False


def _provider_name(backend: LLMBackend) -> str:
    """``anthropic`` / ``openai`` / ``mock`` from the backend class name."""
    return type(backend).__name__.removesuffix("Backend").lower()


def _no_observed(path: str) -> JSONResponse:
    """501 for an observed-data endpoint of a project without observed data."""
    detail = (
        f"{path} needs observed streamflow: import it on Home, under Observed data"
        " (or start swatplus-ai serve with --observed <folder>)."
    )
    return JSONResponse(status_code=501, content={"detail": detail})


def _register_not_implemented(app: FastAPI, path: str) -> None:
    """Attach a 501 handler for ``path`` with a stable JSON error body.

    The UI client catches status 501 and throws ``EndpointNotImplementedError``;
    the detail body is what the component surfaces in the placeholder.
    """
    detail = _NOT_IMPLEMENTED_DETAIL.format(path=path)

    async def _handler() -> JSONResponse:
        return JSONResponse(status_code=501, content={"detail": detail})

    app.add_api_route(path, _handler, methods=["GET"], include_in_schema=False)


__all__ = ["ProjectLoadError", "allowed_hosts_for", "create_app"]
