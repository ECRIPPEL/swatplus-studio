"""FastAPI adapter for the swatplus-ai UI.

Surfaces parser + diagnostics output as ``/api/*`` JSON endpoints consumed
by ``ui/src/lib/api.ts``. Designed to run from ``swatplus-ai serve <path>``
on localhost only by default (``127.0.0.1:8765``).

Three endpoints are wired today: ``/api/project``, ``/api/findings`` and
``/api/landuse``. Two more answer when the server was given observed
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
three endpoints each need the parsed tree. :func:`create_app` parses the
project and runs the setup rules once, up front, and every endpoint
serves from that snapshot. A project that cannot be loaded (e.g. the
rev.61 version floor) raises :class:`ProjectLoadError` from
:func:`create_app`, so ``swatplus-ai serve`` exits with the reason
instead of starting a server that answers HTTP 500 to every request
(and re-parses each time, since a failed parse is never cached). Tests
that want a fresh snapshot just build a fresh app; there is no global
state to clear.

Host check: bound to a loopback address, the server must not answer a
page from another origin that reached it through DNS rebinding. Pass
``allowed_hosts`` (see :func:`allowed_hosts_for`) and Starlette's
``TrustedHostMiddleware`` rejects any request whose ``Host`` header is
not on the list with HTTP 400.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import ipaddress
import threading
from collections.abc import AsyncIterator, Sequence
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.types import Scope

from swatplus_ai import __version__
from swatplus_ai.api.adapters import (
    to_finding_vm,
    to_gauge_fit_vms,
    to_hydrograph_points,
    to_landuse_slices,
    to_project_meta,
)
from swatplus_ai.api.balance import to_balance_options_vm, to_balance_vm
from swatplus_ai.api.calibration import calibration_view, find_calibration
from swatplus_ai.api.calibration_runs import (
    BlockNotReady,
    calibration_hydrograph,
    calibration_runs,
)
from swatplus_ai.api.lai import to_lai_curves_vm
from swatplus_ai.api.models import (
    AssistantInfoVM,
    BalanceOptionsVM,
    BalanceViewVM,
    GaugeFitVM,
    LaiCurvesVM,
)
from swatplus_ai.diagnostics import DiagnosticEngine
from swatplus_ai.llm.interface import LLMBackend, LLMError
from swatplus_ai.metrics import balance as metrics_balance
from swatplus_ai.metrics.vegetation import lai_curves
from swatplus_ai.modules.chat import ChatSession, ChatStore
from swatplus_ai.observed import (
    GaugeIndex,
    project_gauge_fits,
    project_gauge_pairs,
    read_gauge_index,
)
from swatplus_ai.parser.txtinout import TxtInOutProject
from swatplus_ai.project_state import project_chats_dir
from swatplus_ai.prompts import ProjectSummary

_TIMESTEPS: tuple[Literal["daily", "monthly"], ...] = ("daily", "monthly")

_UNIMPLEMENTED_PATHS: tuple[str, ...] = (
    "/api/iterations",
    "/api/cal-parameters",
    "/api/activity",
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
    project_path: Path,
    *,
    static_dir: Path | None = None,
    allowed_hosts: Sequence[str] | None = None,
    observed: Path | None = None,
    backend: LLMBackend | None = None,
    model: str | None = None,
    calibration: Path | None = None,
) -> FastAPI:
    """Build the FastAPI instance that backs ``swatplus-ai serve``.

    Parameters
    ----------
    project_path:
        TxtInOut folder to serve. Parsed, and checked with the setup
        rules, once here; every endpoint serves from that snapshot.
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
        or that file), attached with :meth:`TxtInOutProject.with_observed`.
        It enables ``/api/gauges`` and ``/api/hydrograph``.
    backend, model:
        The LLM that answers ``POST /api/assistant`` (the UI's assistant
        bar), as a :class:`~swatplus_ai.modules.chat.ChatSession` grounded
        in the project's findings and the I/O docs; its transcript goes
        to the project's ``.swatplus-ai/chats/``. ``None`` answers 501.
        The backend's HTTP client is closed when the server shuts down.
    calibration:
        The calibration ``/api/calibration`` shows: a calibration folder
        or a calibration YAML (see
        :func:`~swatplus_ai.api.calibration.find_calibration`). ``None``
        shows the project's calibration started or resumed last.

    Raises
    ------
    ProjectLoadError
        The project could not be parsed or the setup rules failed on it.
    NotADirectoryError
        ``static_dir`` was given but is not a directory.
    """
    if static_dir is not None and not static_dir.is_dir():
        raise NotADirectoryError(f"static_dir is not a directory: {static_dir}")
    try:
        project = TxtInOutProject.read(project_path)
        if observed is not None:
            project = project.with_observed(read_gauge_index(observed))
        findings = tuple(DiagnosticEngine.from_builtin_rules().run(project, stage="setup"))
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

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        yield
        # Release the LLM client inside the server's own event loop.
        aclose = getattr(backend, "aclose", None)
        if aclose is not None:
            await aclose()

    app = FastAPI(
        title="swatplus-ai",
        description="Local API for the SWAT+ai UI.",
        version=__version__,
        lifespan=lifespan,
    )
    if allowed_hosts is not None:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(allowed_hosts))

    @app.get("/api/project")
    def _project() -> JSONResponse:
        meta = to_project_meta(project, ready_to_run=ready)
        return JSONResponse(content=meta.model_dump(by_alias=True))

    @app.get("/api/findings")
    def _findings() -> JSONResponse:
        payload = [to_finding_vm(f).model_dump(by_alias=True) for f in findings]
        return JSONResponse(content=payload)

    @app.get("/api/landuse")
    def _landuse() -> JSONResponse:
        slices = to_landuse_slices(project)
        return JSONResponse(content=[s.model_dump(by_alias=True) for s in slices])

    # The first request converts a channel output to parquet; the UI asks
    # for gauges and the hydrograph at once, so build one at a time.
    series_lock = threading.Lock()

    @functools.cache
    def gauge_fits() -> list[GaugeFitVM]:
        return to_gauge_fit_vms(
            project_gauge_fits(project, project.observed, timestep=step) for step in _TIMESTEPS
        )

    @app.get("/api/gauges")
    def _gauges() -> JSONResponse:
        if project.observed is None:
            return _no_observed("/api/gauges")
        with series_lock:
            fits = gauge_fits()
        return JSONResponse(content=[vm.model_dump(by_alias=True) for vm in fits])

    @app.get("/api/hydrograph")
    def _hydrograph(
        gauge: str | None = None, timestep: Literal["daily", "monthly"] = "monthly"
    ) -> JSONResponse:
        if project.observed is None:
            return _no_observed("/api/hydrograph")
        index: GaugeIndex = project.observed
        candidates = [g for g in index.gauges if gauge is None or g.code == gauge]
        if not candidates:
            return JSONResponse(status_code=404, content={"detail": f"unknown gauge {gauge!r}"})
        with series_lock:
            for candidate in candidates:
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

    @app.get("/api/calibration")
    def _calibration() -> JSONResponse:
        found = find_calibration(project_path, calibration)
        if found is None:
            detail = (
                "/api/calibration found no calibration in the project's .swatplus-ai/runs: "
                "run swatplus-ai calibrate, or start serve with --calibration <folder or YAML>."
            )
            return JSONResponse(status_code=501, content={"detail": detail})
        config, root = found
        names = channel_names() if _same_project(Path(config.project), project_path) else None
        view = calibration_view(config, root, channel_names=names)
        return JSONResponse(content=view.model_dump(by_alias=True))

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
                    findings=(*findings, *evaluation),
                    backend=backend,
                    store=ChatStore.new(project_chats_dir(project_path)),
                    model=model,
                )
            )
        return chat_sessions[0]

    @app.get("/api/assistant")
    def _assistant_info() -> JSONResponse:
        info = AssistantInfoVM(
            connected=backend is not None,
            provider=None if backend is None else _provider_name(backend),
            model=model,
        )
        return JSONResponse(content=info.model_dump(by_alias=True))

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
                    await session.ask(
                        ask.text,
                        stream=True,
                        on_delta=chunks.put_nowait,
                        brief=ask.mode == "concise",
                    )
            except LLMError as exc:
                chunks.put_nowait(f"\n\nLLM unavailable: {exc}")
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

    if static_dir is not None:
        app.mount("/", _SpaStaticFiles(directory=static_dir, html=True), name="ui")

    return app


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
    """501 for an observed-data endpoint on a server started without ``--observed``."""
    detail = f"{path} needs observed streamflow: start swatplus-ai serve with --observed <folder>."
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
