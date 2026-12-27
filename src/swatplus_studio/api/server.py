"""The local server of the SWAT+ Studio UI (``swatplus-studio serve`` and the desktop app).

:func:`create_app` builds the server: the routes of the server itself (open
a project, the setup check, observed data, Settings, the rule catalog) and,
for each open project, an app of its own whose routes serve from that
project's snapshot (``_project_app``). The routes of three parts live in
their own modules and are added here:

* :mod:`.assistant_routes`: the AI the user chooses (keys, the choice,
  Sign in with ChatGPT);
* :mod:`.run_routes`: Run SWAT+, the calibration blocks' job and the
  sensitivity analysis;
* :mod:`.evaluation_routes`: the fit at the gauges, balances, outputs, LAI
  and ET of an open project.

:mod:`.common` holds what they share. The HTTP paths, the JSON they answer
and the order the routes are matched in are those of a single module.

Loading: each project is parsed once into its app; ``POST
/api/project/open`` builds another project's app and replaces the open one,
caches included. The server can start with no project (its routes then
answer 409 until one is opened). A first project that cannot be loaded
raises :class:`ProjectLoadError` from :func:`create_app`, so ``swatplus-studio
serve`` exits with the reason; a project opened later that cannot be loaded
answers 422 and leaves the open one in place. An endpoint without the data
it needs (observed flow, an output not printed) answers 501 with a detail
the UI shows.

Guards: bound to a loopback address, ``allowed_hosts`` (see
:func:`allowed_hosts_for`) makes Starlette's ``TrustedHostMiddleware``
refuse any other ``Host`` (DNS rebinding); every ``/api/`` request needs the
session key; every answer carries a content security policy.
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime
import functools
import hmac
import ipaddress
import json
import logging
import os
import subprocess
import sys
import threading
from collections.abc import AsyncIterator, Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Literal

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
from swatplus_ai.llm.interface import LLMBackend, LLMError
from swatplus_ai.prompts import (
    build_grounded_finding_detail_prompt,
    collect_handles,
    format_module1_response,
)

from swatplus_studio import __version__, computer_settings
from swatplus_studio.api import resources
from swatplus_studio.api.adapters import (
    to_finding_vm,
    to_landuse_slices,
    to_project_meta,
    to_soil_slices,
)
from swatplus_studio.api.assistant_routes import (
    ANSWERED,
    assistant_info_response,
    register_assistant_routes,
)
from swatplus_studio.api.calibration import calibration_view, find_calibration
from swatplus_studio.api.calibration_job import CalibrationJob
from swatplus_studio.api.calibration_options import (
    CalibrationOptions,
    options_view,
    read_options,
    write_options,
)
from swatplus_studio.api.calibration_runs import (
    BlockNotReady,
    calibration_hydrograph,
    calibration_runs,
)
from swatplus_studio.api.calibration_setup import (
    SetupRequest,
    parameter_catalog,
    plan_view,
    read_setup,
    setup_view,
    write_setup,
)
from swatplus_studio.api.common import (
    Llm,
    ProjectSource,
    SignIn,
    json_only,
    no_project_open,
    same_project,
)
from swatplus_studio.api.et import (
    clear_et,
    import_et,
    project_lsus,
    read_et_import,
)
from swatplus_studio.api.evaluation_routes import register_evaluation_routes
from swatplus_studio.api.models import (
    RuleSettingsVM,
    RuleSettingVM,
    SetupCheckStatusVM,
    SubprojectVM,
    ThresholdVM,
)
from swatplus_studio.api.network import basin_network
from swatplus_studio.api.run_routes import (
    SCREEN_CALIBRATION,
    in_state,
    postprocess_calibration,
    ran_with,
    register_run_routes,
    with_job,
)
from swatplus_studio.api.sensitivity import (
    SensitivityJob,
)
from swatplus_studio.api.validation_job import ValidationJob
from swatplus_studio.api.validation_routes import register_validation_routes
from swatplus_studio.assistant.context import StudioContext
from swatplus_studio.assistant.project_status import swatplus_names
from swatplus_studio.assistant.summary import summarize_project
from swatplus_studio.calibration.config import CalibrationConfig
from swatplus_studio.calibration.driver import reset_steps
from swatplus_studio.calibration.postprocess import (
    FINAL_RANGES,
    last_step,
    model_id,
    read_models,
)
from swatplus_studio.calibration.reset import delete_screen_calibrations
from swatplus_studio.diagnostics import DiagnosticEngine
from swatplus_studio.diagnostics.finding import Finding
from swatplus_studio.diagnostics.rule import CATEGORY_LABELS, ORIGIN_LABELS
from swatplus_studio.diagnostics.rule_settings import (
    RuleSettings,
    problems,
    read_rule_settings,
    values_in_force,
    write_rule_settings,
)
from swatplus_studio.modules.chat import ChatSession, ChatStore
from swatplus_studio.observed import (
    read_gauge_index,
)
from swatplus_studio.observed.gauges import INDEX_FILENAME, ChannelPosition
from swatplus_studio.observed.stations import (
    MatchStatus,
    Pairing,
    StationFlow,
    merge_flows,
    pair_stations,
    peek_flow_csv,
    read_flow_series,
    read_pairings,
    read_saved_flow,
    read_station_flow,
    write_gauge_index,
    write_pairings,
)
from swatplus_studio.observed.weather_extractor import (
    Download,
    Keep,
    find_downloads,
    read_downloads,
    station_places,
)
from swatplus_studio.parser.basin_graph import BasinGraph
from swatplus_studio.parser.outputs.series import series_cache_dir
from swatplus_studio.parser.txtinout import Progress, TxtInOutProject
from swatplus_studio.project_record import note_analysis, note_opening, note_setup_check
from swatplus_studio.project_state import (
    new_subproject,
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
    subproject_number,
    subprojects,
    use_subproject,
    write_project_name,
)
from swatplus_studio.runner.model_options import (
    read_model_options,
)
from swatplus_studio.runner.project_run import (
    ProjectRun,
)

if TYPE_CHECKING:
    import pandas as pd

_LOG = logging.getLogger(__name__)

_UNIMPLEMENTED_PATHS: tuple[str, ...] = (
    "/api/iterations",
    "/api/cal-parameters",
    "/api/activity",
)

_NOT_IMPLEMENTED_DETAIL = (
    "{path} is not implemented by the current swatplus-studio serve. "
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
    """Build the FastAPI instance that backs ``swatplus-studio serve`` and the desktop app.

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
        bar), as a :class:`~swatplus_studio.modules.chat.ChatSession` grounded
        in the project's findings and the I/O docs; its transcript goes
        to the project's ``swatplus_studio_v1/app/chats/``. ``None`` answers 501.
        The backend's HTTP client is closed when the server shuts down.
    calibration:
        The calibration ``/api/calibration`` shows for the first project:
        a calibration folder or a calibration YAML (see
        :func:`~swatplus_studio.api.calibration.find_calibration`). ``None``,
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
    llm = Llm(backend=backend, model=model)
    signing = SignIn()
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
        title="swatplus-studio",
        description="Local API for the SWAT+ Studio UI.",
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
        refused = json_only(request)
        if refused is not None:
            return refused
        busy = _busy("opening another")
        if busy is not None:
            return busy
        try:
            ask = _OpenProjectRequest.model_validate(await request.json())
            txtinout = resolve_txtinout_dir(Path(ask.path))
            if ask.subproject is not None:
                use_subproject(txtinout, ask.subproject)
            return await _open(txtinout, Path(ask.path))
        except ValueError as exc:
            return JSONResponse(status_code=422, content={"detail": str(exc)})

    def _busy(doing: str) -> JSONResponse | None:
        """409 while SWAT+ runs in the open project (``doing``: "opening another")."""
        if current.run.running():
            detail = f"SWAT+ is running in the open project: stop the run before {doing}"
            return JSONResponse(status_code=409, content={"detail": detail})
        if current.calibration.running():
            detail = (
                "a calibration block is running in the open project: stop it on the Calibration "
                f"screen before {doing}"
            )
            return JSONResponse(status_code=409, content={"detail": detail})
        if current.sensitivity.running():
            detail = (
                "a sensitivity analysis is running in the open project: stop it on the "
                f"Sensitivity Analysis screen before {doing}"
            )
            return JSONResponse(status_code=409, content={"detail": detail})
        return None

    async def _open(txtinout: Path, asked: Path) -> JSONResponse:
        """Read the project at ``txtinout`` (its subproject open) and make it the open one."""
        try:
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
            on_project_open(asked)
        meta = opened.state.project_meta.model_copy(update=_subproject_fields(txtinout))
        opened.state.project_meta = meta
        return JSONResponse(content=meta.model_dump(by_alias=True))

    @app.post("/api/project/subprojects")
    async def _list_subprojects(request: Request) -> JSONResponse:
        """The SWAT+ Studio projects of a folder, for the screen to ask which one to open."""
        refused = json_only(request)
        if refused is not None:
            return refused
        try:
            ask = _OpenProjectRequest.model_validate(await request.json())
            found = await asyncio.to_thread(_subproject_views, Path(ask.path))
        except ValueError as exc:
            return JSONResponse(status_code=422, content={"detail": str(exc)})
        return JSONResponse(content=[v.model_dump(by_alias=True) for v in found])

    @app.post("/api/project/restart")
    async def _restart_project(request: Request) -> JSONResponse:
        """Start the open project again from zero, in a new SWAT+ Studio project of its folder."""
        refused = json_only(request)
        if refused is not None:
            return refused
        if current.app is None:
            return no_project_open("/api/project/restart")
        busy = _busy("restarting the project")
        if busy is not None:
            return busy
        txtinout: Path = current.app.state.source.path
        try:
            await asyncio.to_thread(new_subproject, txtinout)
        except OSError as exc:
            detail = f"cannot start a new SWAT+ Studio project in {txtinout}: {exc}"
            return JSONResponse(status_code=503, content={"detail": detail})
        return await _open(txtinout, txtinout)

    @app.post("/api/project/pick")
    async def _pick_project(request: Request) -> JSONResponse:
        refused = json_only(request)
        if refused is not None:
            return refused
        chosen = await asyncio.to_thread(_ask_folder)
        return JSONResponse(content={"path": chosen})

    @app.post("/api/setup-check")
    async def _start_setup_check(request: Request) -> JSONResponse:
        refused = json_only(request)
        if refused is not None:
            return refused
        started = current.app
        if started is None:
            return no_project_open("/api/setup-check")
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
            return no_project_open("/api/setup-check")
        return JSONResponse(content=current.check.status().model_dump(by_alias=True))

    @app.get("/api/observed")
    def _observed_stations() -> JSONResponse:
        if current.app is None:
            return no_project_open("/api/observed")
        return JSONResponse(content=_stations_view(current.app.state.source.path))

    @app.post("/api/observed/pick")
    async def _pick_observed(request: Request) -> JSONResponse:
        refused = json_only(request)
        if refused is not None:
            return refused
        chosen = await asyncio.to_thread(_ask_csv_file)
        return JSONResponse(content={"path": chosen})

    @app.post("/api/observed/import")
    async def _import_observed(request: Request) -> JSONResponse:
        refused = json_only(request)
        if refused is not None:
            return refused
        if current.app is None:
            return no_project_open("/api/observed/import")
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
                folder = project_streamflow_dir(current.app.state.source.path)
                return await _add_stations(folder, flow, chosen=chosen)
            elif ask.path:
                flow = await asyncio.to_thread(read_station_flow, Path(ask.path))
            else:
                raise ValueError("give the path of a flow CSV or the downloads to read")
        except (ValueError, OSError) as exc:
            return JSONResponse(status_code=422, content={"detail": str(exc)})
        return await _add_stations(project_streamflow_dir(current.app.state.source.path), flow)

    @app.post("/api/observed/peek")
    async def _peek_observed(request: Request) -> JSONResponse:
        """What a picked flow CSV holds, and the channels a one-station series can go on."""
        refused = json_only(request)
        if refused is not None:
            return refused
        if current.app is None:
            return no_project_open("/api/observed/peek")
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
        refused = json_only(request)
        if refused is not None:
            return refused
        try:
            ask = _FindObservedRequest.model_validate(await request.json())
        except ValueError as exc:
            return JSONResponse(status_code=422, content={"detail": str(exc)})
        folder = ask.folder
        if current.app is None:
            return no_project_open("/api/observed/find")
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
        refused = json_only(request)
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
        refused = json_only(request)
        if refused is not None:
            return refused
        if current.app is None:
            return no_project_open("/api/observed/reveal")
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
        refused = json_only(request)
        if refused is not None:
            return refused
        if current.app is None:
            return no_project_open("/api/observed/station")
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

    async def _add_stations(
        folder: Path, flow: StationFlow, *, chosen: Pairing | None = None
    ) -> JSONResponse:
        """Add the stations of an import to those of the project, and pair them all.

        The stations imported before stay, with the choices made for them
        (a channel chosen by hand, a position along the channel, being left
        out). One imported again is read anew and comes back in: importing
        it says it is wanted, so it is no longer left out; it keeps its
        channel chosen by hand and its position, unless ``chosen`` (the
        channel picked for a ``Date,Flow`` series) says otherwise.
        """
        kept = await asyncio.to_thread(read_saved_flow, folder)
        merged = merge_flows(kept, flow)
        saved = read_pairings(folder)
        imported = {s.code for s in flow.stations}
        choices = [
            # Paired again from scratch, at the position it had.
            p.model_copy(update={"status": "unmatched", "channel_id": None})
            if p.status == "excluded" and p.station in imported
            else p
            for p in (saved[2] if saved else ())
            if chosen is None or p.station != chosen.station
        ]
        if chosen is not None:
            previous = next(
                (p for p in (saved[2] if saved else ()) if p.station == chosen.station), None
            )
            choices.append(
                chosen
                if previous is None
                else chosen.model_copy(update={"position": previous.position})
            )
        return await _attach_stations(merged, choices)

    async def _attach_stations(flow: StationFlow, choices: Sequence[Pairing]) -> JSONResponse:
        """Pair (keeping the user's ``choices``), write the multisite files, attach them."""
        started = current.app
        assert started is not None
        source: ProjectSource = started.state.source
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

    register_run_routes(app, current=current, llm=llm, project_app=_project_app)
    register_validation_routes(app, current=current)

    @app.get("/api/about")
    def _about() -> JSONResponse:
        return JSONResponse(content=resources.about())

    @app.get("/api/settings/computer")
    def _computer_settings() -> JSONResponse:
        return JSONResponse(content=_computer_settings_view())

    @app.post("/api/settings/computer")
    async def _set_computer_settings(request: Request) -> JSONResponse:
        """Keep this computer's runs at once (1 to its logical cores)."""
        refused = json_only(request)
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

    register_assistant_routes(
        app, current=current, llm=llm, signing=signing, project_app=_project_app
    )

    @app.api_route("/api/{rest:path}", methods=["GET", "POST"], include_in_schema=False)
    async def _no_project(rest: str) -> JSONResponse:
        return no_project_open(f"/api/{rest}")

    if static_dir is not None:
        app.mount("/", _SpaStaticFiles(directory=static_dir, html=True), name="ui")

    return app


class _OpenProject:
    """The app of the open project, or None, and its setup check; replaced when another opens."""

    def __init__(self) -> None:
        self.app: FastAPI | None = None
        self.check = _SetupCheck()
        self.run = ProjectRun()  # one SWAT+ run at a time, in the open project
        self.calibration = CalibrationJob()  # one calibration block at a time
        self.sensitivity = SensitivityJob()  # one sensitivity analysis at a time
        self.validation = ValidationJob()  # one validation at a time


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
    source: ProjectSource = started.state.source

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


def _subproject_fields(txtinout: Path) -> dict[str, int]:
    """Which SWAT+ Studio project of the folder is open, and how many it has."""
    try:
        return {
            "subproject": subproject_number(project_state_dir(txtinout)),
            "subprojects": max(1, len(subprojects(txtinout))),
        }
    except ValueError:
        return {}


def _subproject_views(path: Path) -> list[SubprojectVM]:
    """The SWAT+ Studio projects of the folder at ``path``, v1 first, with what each holds."""
    views = []
    for state in subprojects(path):
        try:
            known = json.loads((state / "project.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            known = {}
        known = known if isinstance(known, dict) else {}

        def text(key: str, record: dict[str, Any] = known) -> str | None:
            value = record.get(key)
            return value if isinstance(value, str) else None

        def count(key: str, record: dict[str, Any] = known) -> int:
            value = record.get(key)
            return len(value) if isinstance(value, list) else 0

        views.append(
            SubprojectVM(
                number=subproject_number(state),
                folder=state.name,
                first_opened=text("first_opened"),
                last_opened=text("last_opened"),
                runs=count("runs"),
                calibrations=count("calibrations"),
            )
        )
    return views


def _open_state(txtinout: Path) -> None:
    """Create the project's swatplus_studio_v1/ folder and record the opening (see project_state)."""
    try:
        open_project_state(txtinout, version=__version__)
        note_opening(txtinout)
    except OSError:  # a read-only project still opens; nothing of it can be kept
        _LOG.warning("cannot create the swatplus_studio_v1 folder of %s", txtinout, exc_info=True)


# Routes of the server itself, served whether or not a project is open.
_SERVER_PATHS = frozenset(
    {
        "/api/project/open",
        "/api/project/pick",
        "/api/project/subprojects",
        "/api/project/restart",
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
        "/api/validation",
        "/api/validation/job",
        "/api/validation/start",
        "/api/validation/stop",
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
            title="SWAT+ Studio: choose the folder of a Weather Extractor download (or a folder above it)",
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
            title="SWAT+ Studio: choose the observed flow file (CSV)",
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
                detail = "this request does not carry the key of the SWAT+ Studio window"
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
            project_app.state.validation_job = self.current.validation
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
    # Which SWAT+ Studio project of the folder to open (1 is swatplus_studio_v1); the
    # one opened last when not given.
    subproject: int | None = Field(default=None, ge=1, le=999)


def _ask_folder() -> str | None:
    """The folder chosen in this machine's folder dialog, or None when cancelled."""
    import tkinter
    from tkinter import filedialog

    root = tkinter.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        chosen = filedialog.askdirectory(
            title="SWAT+ Studio: choose the SWAT+ project folder or its TxtInOut folder",
            mustexist=True,
        )
    finally:
        root.destroy()
    return chosen or None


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
    project's ``swatplus_studio_v1/observed/streamflow/`` are attached when there are any.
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
        title="swatplus-studio project",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    name, named = read_project_name(project_path)
    app.state.project_meta = to_project_meta(
        project, ready_to_run=ready, name=name, named=named
    ).model_copy(update=_subproject_fields(project_path))
    app.state.findings = findings
    app.state.base_project = base
    app.state.project = project
    app.state.source = ProjectSource(project_path, observed, calibration)

    @app.get("/api/project")
    def _project() -> JSONResponse:
        return JSONResponse(content=app.state.project_meta.model_dump(by_alias=True))

    @app.post("/api/project/name")
    async def _name_project(request: Request) -> JSONResponse:
        """Keep the name the user gives the project (its folder is often just TxtInOut)."""
        refused = json_only(request)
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
            detail = f"cannot keep the name in the project's swatplus_studio_v1 folder: {exc}"
            return JSONResponse(status_code=503, content={"detail": detail})
        app.state.project_meta = app.state.project_meta.model_copy(
            update={"name": name, "named": True}
        )
        return JSONResponse(content=app.state.project_meta.model_dump(by_alias=True))

    @app.get("/api/findings")
    def _findings() -> JSONResponse:
        payload = [to_finding_vm(f).model_dump(by_alias=True) for f in findings]
        return JSONResponse(content=payload)

    # The first request converts a channel output to parquet; the UI asks
    # for gauges and the hydrograph at once, so build one at a time.
    series_lock = threading.Lock()
    # The assistant's conversation, built on the first question.
    chat_lock = asyncio.Lock()
    chat_sessions: list[ChatSession] = []

    def rule_settings_view() -> RuleSettingsVM:
        """Every rule with this project's choices: on or off, and its thresholds in force."""
        settings = read_rule_settings(project_path)
        rows = []
        for rule in DiagnosticEngine.from_builtin_rules().rules:
            values = values_in_force(rule, settings)
            rows.append(
                RuleSettingVM(
                    id=rule.id,
                    origin=rule.origin,
                    origin_label=ORIGIN_LABELS[rule.origin],
                    category=rule.category or "",
                    category_label=CATEGORY_LABELS.get(rule.category or "", ""),
                    severity=rule.severity,
                    stages=list(rule.stage),
                    description=resources.rule_description(rule),
                    caveat=rule.caveat,
                    enabled=rule.id not in settings.disabled,
                    parameters=[
                        ThresholdVM(
                            name=name,
                            label=p.label or name,
                            unit=p.unit,
                            default=p.value,
                            value=values[name],
                        )
                        for name, p in rule.parameters.items()
                    ],
                )
            )
        return RuleSettingsVM(rules=rows, changed=not settings.empty)

    @app.get("/api/rules/settings")
    def _rule_settings() -> JSONResponse:
        return JSONResponse(content=rule_settings_view().model_dump(by_alias=True))

    @app.post("/api/rules/settings")
    async def _set_rule_settings(request: Request) -> JSONResponse:
        """Keep the project's choices (rules off, thresholds changed); they travel with it.

        A threshold equal to its default is not kept. The Setup Check uses
        the choices from its next run; the assistant's findings on the
        outputs are worked out again at once.
        """
        refused = json_only(request)
        if refused is not None:
            return refused
        try:
            ask = RuleSettings.model_validate(await request.json())
        except ValueError as exc:
            return JSONResponse(status_code=422, content={"detail": str(exc)})
        rules = DiagnosticEngine.from_builtin_rules().rules
        found = problems(rules, ask)
        if found:
            return JSONResponse(status_code=422, content={"detail": "; ".join(found)})
        defaults = {r.id: r.defaults for r in rules}
        kept = RuleSettings(
            disabled=ask.disabled,
            thresholds={
                rule_id: {n: v for n, v in changed.items() if v != defaults[rule_id][n]}
                for rule_id, changed in ask.thresholds.items()
            },
        )
        try:
            await asyncio.to_thread(write_rule_settings, project_path, kept)
        except OSError as exc:
            detail = (
                f"cannot keep the rule settings in the project's swatplus_studio_v1 folder: {exc}"
            )
            return JSONResponse(status_code=503, content={"detail": detail})
        if chat_sessions:

            def evaluate_again() -> None:
                with series_lock:
                    chat_sessions[0].evaluation = tuple(
                        DiagnosticEngine.from_builtin_rules().run(project, stage="evaluation")
                    )

            await asyncio.to_thread(evaluate_again)
        return JSONResponse(content=rule_settings_view().model_dump(by_alias=True))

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

    register_evaluation_routes(
        app,
        project=project,
        project_path=project_path,
        series_lock=series_lock,
        basin_graph=lambda: basin_graph(),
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
        names = channel_names() if same_project(Path(config.project), project_path) else None
        view = calibration_view(config, root, channel_names=names)
        view = with_job(view, root, calibration_job())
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
        refused = json_only(request)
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
        if found is None or not SCREEN_CALIBRATION.fullmatch(found[1].name):
            detail = "only a calibration set up on the screen can have a block reset here"
            return JSONResponse(status_code=409, content={"detail": detail})
        config, root = found
        view = with_job(calibration_view(config, root), root, job)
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
                {"id": root.name, "folder": in_state(project_path, root), **ran_with(config)},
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
        return JSONResponse(content=with_job(fresh, root, job).model_dump(by_alias=True))

    @app.post("/api/calibration/reset-all")
    async def _reset_all_calibrations(request: Request) -> JSONResponse:
        """Delete every calibration set up on the screen, and the validations.

        The blocks' runs, the calibrated models they gave the Evaluation and
        the validations go; the setup (Data, Criteria, Parameters) stays,
        and the screen shows the plan again, from block 1.
        """
        refused = json_only(request)
        if refused is not None:
            return refused
        job = calibration_job()
        if job is not None and job.running():
            detail = "a calibration block is running: stop it before resetting the calibration"
            return JSONResponse(status_code=409, content={"detail": detail})
        validation = getattr(app.state, "validation_job", None)
        if validation is not None and validation.running():
            detail = "a validation is running: stop it before resetting the calibration"
            return JSONResponse(status_code=409, content={"detail": detail})
        if calibration is not None:
            detail = "a calibration given on the command line is not reset from the screen"
            return JSONResponse(status_code=409, content={"detail": detail})
        found = find_calibration(project_path, None)
        try:
            deleted = await asyncio.to_thread(
                delete_screen_calibrations, project_path, series_cache_dir(project_path)
            )
        except OSError as exc:
            detail = f"the calibration could not be deleted: {exc}"
            return JSONResponse(status_code=409, content={"detail": detail})
        saved = read_setup(project_path)
        if saved.new_calibration:
            await asyncio.to_thread(
                write_setup, project_path, saved.model_copy(update={"new_calibration": False})
            )
        now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
        for name in deleted:
            entry: dict[str, Any] = {"id": name, "folder": name, "deleted": True}
            if found is not None and found[1].name == name:
                entry |= {
                    "folder": in_state(project_path, found[1]),
                    **ran_with(found[0]),
                }
            try:
                note_analysis(
                    project_path,
                    "calibrations",
                    entry,
                    block={"block": "all", "status": "reset", "finished_at": now},
                )
            except OSError:
                _LOG.warning("cannot keep the reset in %s's record", project_path, exc_info=True)
        plan = plan_view(calibration_setup(), read_options(project_path).effective)
        return JSONResponse(content=plan.model_dump(by_alias=True))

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
        refused = json_only(request)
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
                postprocess_calibration, config, root, project_path, basin_graph()
            )
        except (OSError, ValueError) as exc:
            return JSONResponse(status_code=409, content={"detail": str(exc)})
        return JSONResponse(content=final_view(config, root))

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
            names = channel_names() if same_project(Path(config.project), project_path) else None
            return calibration_hydrograph(config, root, block, gauge, channel_names=names)

        return _calibration_block("/api/calibration/hydrograph", build)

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

    @app.get("/api/observed/et")
    def _observed_et() -> JSONResponse:
        """The observed ET imported into the project, or null."""
        record = read_et_import(project_path)
        return JSONResponse(content=None if record is None else record.model_dump(by_alias=True))

    @app.post("/api/observed/et/import")
    async def _import_observed_et(request: Request) -> JSONResponse:
        """Import an observed ET file by LSU (``{"path": ..., "source": "modis"}``)."""
        refused = json_only(request)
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
        refused = json_only(request)
        if refused is not None:
            return refused
        await asyncio.to_thread(clear_et, project_path)
        return JSONResponse(content=None)

    def chat_session() -> ChatSession:
        # Built on the first question, so the evaluation rules (and, with
        # observed data, the gauge fits) only run when someone asks.
        if not chat_sessions:
            assert backend is not None
            with series_lock:
                evaluation = DiagnosticEngine.from_builtin_rules().run(project, stage="evaluation")
            chat_sessions.append(
                ChatSession(
                    summary=summarize_project(project),
                    findings=tuple(findings),
                    evaluation=tuple(evaluation),
                    context=StudioContext(project_path, swatplus_names(project)),
                    backend=backend,
                    store=ChatStore.new(project_chats_dir(project_path)),
                    model=model,
                    retrieval_cache_dir=project_retrieval_cache_dir(project_path),
                )
            )
        return chat_sessions[0]

    @app.get("/api/assistant")
    def _assistant_info() -> JSONResponse:
        return assistant_info_response(backend, model)

    @app.post("/api/assistant")
    async def _assistant(request: Request) -> Response:
        if backend is None:
            detail = (
                "/api/assistant needs an LLM backend; start the server with swatplus-studio serve."
            )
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
                ANSWERED.add(backend)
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
        refused = json_only(request)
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
                    summarize_project(project),
                    cache_dir=project_retrieval_cache_dir(project_path),
                )
                written: list[str] = []
                async for delta in backend.stream(messages, model=model):
                    written.append(delta)
                    chunks.put_nowait(delta)
                ANSWERED.add(backend)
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
