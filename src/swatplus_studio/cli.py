"""Command-line entry point for SWAT+ Studio."""

from __future__ import annotations

import asyncio
import contextlib
import secrets
from collections.abc import Callable
from pathlib import Path

import typer
from rich.console import Console
from rich.live import Live
from rich.panel import Panel
from rich.text import Text

from swatplus_studio import __version__, telemetry
from swatplus_studio.config_cli import app as config_app
from swatplus_studio.diagnostics.rule import Stage
from swatplus_studio.llm import credentials
from swatplus_studio.llm.backends.mock import MockBackend
from swatplus_studio.llm.credentials import (
    DEFAULT_MODELS,
    MOCK_PROVIDER,
    PROVIDER_CHOICES,
    PROVIDERS,
)
from swatplus_studio.llm.interface import LLMBackend, LLMError
from swatplus_studio.llm.tokens import TokenStore
from swatplus_studio.modules import SetupCheckResult, render_setup_check_result, run_setup_check
from swatplus_studio.modules.chat import open_chat
from swatplus_studio.project_state import (
    open_project_state,
    project_logs_dir,
    resolve_txtinout_dir,
)
from swatplus_studio.telemetry.cli import app as telemetry_app
from swatplus_studio.telemetry.logs_cli import app as logs_app
from swatplus_studio.telemetry.sinks import JsonlFileSink, NullSink, Sink

app = typer.Typer(
    name="swatplus-studio",
    help="Calibration and analysis of SWAT+ models: setup check, sensitivity analysis, calibration and evaluation.",
    no_args_is_help=True,
)
app.add_typer(telemetry_app, name="telemetry")
app.add_typer(logs_app, name="logs")
app.add_typer(config_app, name="config")

_MODEL_HELP = "Model id. Default: the backend's built-in model ({}).".format(
    ", ".join(f"{provider}: {model}" for provider, model in DEFAULT_MODELS.items())
)

# Conventional exit status for a run interrupted by Ctrl-C (128 + SIGINT).
_EXIT_INTERRUPTED = 130


@app.command()
def version() -> None:
    """Print the installed SWAT+ Studio version."""
    typer.echo(f"swatplus-studio {__version__}")


def _session_sink_factory(logs_dir: Path) -> Callable[[str], Sink]:
    """Return a factory building the production ``JsonlFileSink`` for a session id.

    ``logs_dir`` is the analysed project's ``swatplus_studio_v1/app/logs``
    (:func:`swatplus_studio.project_state.project_logs_dir`), so session logs
    land inside the project rather than in the launch directory.

    Respects the telemetry toggle: when the user has disabled logging
    (``telemetry disable`` or ``SWATPLUS_STUDIO_NO_LOG=1``), no file is
    created; emission is a no-op, but we still return a sink so the
    rest of the CLI doesn't branch on whether telemetry is on.
    """

    def _factory(session_id: str) -> Sink:
        if not telemetry.is_enabled():
            return NullSink()
        return JsonlFileSink(logs_dir / f"session-{session_id}.jsonl")

    return _factory


def _resolve_store() -> TokenStore | None:
    """Best-effort token-store access for auto-detect.

    A missing ``keyring`` install, or a machine with no usable keychain
    (headless Linux, WSL), must *not* crash ``swatplus-studio check``: the
    CLI falls back to MockBackend and tells the user how to wire
    credentials. ``LLMError`` is the documented signal for both.
    """
    try:
        return credentials.default_store()
    except LLMError:
        return None


def _lookup_key(store: TokenStore | None, provider: str) -> str | None:
    """Stored key for ``provider``; ``None`` when unset or the keychain fails."""
    if store is None:
        return None
    try:
        return store.get(credentials.key_name(provider))
    except LLMError:
        return None


def _select_backend(
    provider: str | None,
    *,
    skip_llm: bool,
    console: Console,
) -> LLMBackend:
    """Pick a backend based on the explicit flag + configured keys.

    Resolution order when ``provider`` is ``None``: anthropic first
    (default is Haiku, the cheaper option), then openai, finally
    ``MockBackend`` with a console warning so the user knows the
    response won't be useful but the pipeline will still render.

    When ``provider`` is explicit, missing credentials are a hard exit
    (code 1) with a concrete remediation hint; silently downgrading an
    explicit provider to mock would hide a misconfiguration.
    """
    if skip_llm or provider == MOCK_PROVIDER:
        return MockBackend()
    store = _resolve_store()
    if provider in PROVIDERS:
        key = _lookup_key(store, provider)
        if not key:
            console.print(
                f"[bold red]no {provider} key configured.[/bold red] "
                f"run [cyan]swatplus-studio config set-key {provider}[/cyan] and retry."
            )
            raise typer.Exit(code=1)
        return credentials.build_backend(provider, key)
    # Auto-detect, in ``PROVIDERS`` order.
    for candidate in PROVIDERS:
        candidate_key = _lookup_key(store, candidate)
        if candidate_key:
            return credentials.build_backend(candidate, candidate_key)
    console.print(
        "[yellow]no credentials configured: falling back to MockBackend. "
        "run [cyan]swatplus-studio config set-key <provider>[/cyan] to wire a real provider.[/yellow]"
    )
    return MockBackend()


def _provider_callback(value: str | None) -> str | None:
    """Validate the ``--provider`` value; typer maps a BadParameter to exit 2."""
    if value is None:
        return value
    normalized = value.strip().lower()
    if normalized not in PROVIDER_CHOICES:
        raise typer.BadParameter(
            f"unknown provider {value!r}; expected one of {', '.join(PROVIDER_CHOICES)}"
        )
    return normalized


@app.command()
def check(
    path: Path = typer.Argument(  # noqa: B008
        ...,
        exists=True,
        file_okay=False,
        dir_okay=True,
        readable=True,
        help="SWAT+ Editor project folder, or a TxtInOut/ folder.",
    ),
    skip_llm: bool = typer.Option(
        False,
        "--skip-llm",
        help="Run rules + render only; do not dispatch any LLM call.",
    ),
    provider: str | None = typer.Option(
        None,
        "--provider",
        help=(
            f"{' | '.join(PROVIDER_CHOICES)}. Default: auto-detect from configured keys "
            f"({', '.join(PROVIDERS)}, in that order), else mock."
        ),
        callback=_provider_callback,
    ),
    model: str | None = typer.Option(
        None,
        "--model",
        help=_MODEL_HELP,
    ),
    stream: bool = typer.Option(
        True,
        "--stream/--no-stream",
        help="Stream the LLM response token-by-token (default on).",
    ),
) -> None:
    """Run Module 1's setup diagnostic on a SWAT+ project.

    Boots per-session telemetry (``session_start`` / ``session_end``
    bracket the run, ``user_action`` records the CLI invocation), parses
    the project, runs the bundled rule set, optionally calls the LLM,
    and renders the result to the terminal.

    ``path`` may be a SWAT+ Editor project root (its
    ``Scenarios/Default/TxtInOut`` is analysed) or a TxtInOut folder.
    The session log and the retrieval cache go to the project's
    ``swatplus_studio_v1/`` folder (:mod:`swatplus_studio.project_state`).
    """

    def produce(txtinout: Path, console: Console) -> SetupCheckResult:
        # Built last, right before the run that closes it.
        backend = _select_backend(provider, skip_llm=skip_llm, console=console)
        return asyncio.run(
            _run_check_with_optional_live(
                path=txtinout,
                backend=backend,
                skip_llm=skip_llm,
                stream=stream,
                model=model,
                console=console,
            )
        )

    _run_diagnostic(
        "check",
        path,
        produce,
        skip_llm=skip_llm,
        provider=provider,
        model=model,
        stream=stream,
    )


@app.command()
def evaluate(
    path: Path = typer.Argument(  # noqa: B008
        ...,
        exists=True,
        file_okay=False,
        dir_okay=True,
        readable=True,
        help="SWAT+ Editor project folder, or a TxtInOut/ folder, after a run.",
    ),
    observed: Path | None = typer.Option(  # noqa: B008
        None,
        "--observed",
        exists=True,
        readable=True,
        help=(
            "Observed streamflow in the HMSCal multisite format: the folder holding "
            "obs_index.csv, or that file. Without it only the water-balance checks run."
        ),
    ),
    skip_llm: bool = typer.Option(
        False,
        "--skip-llm",
        help="Run rules + render only; do not dispatch any LLM call.",
    ),
    provider: str | None = typer.Option(
        None,
        "--provider",
        help=(
            f"{' | '.join(PROVIDER_CHOICES)}. Default: auto-detect from configured keys "
            f"({', '.join(PROVIDERS)}, in that order), else mock."
        ),
        callback=_provider_callback,
    ),
    model: str | None = typer.Option(
        None,
        "--model",
        help=_MODEL_HELP,
    ),
    stream: bool = typer.Option(
        True,
        "--stream/--no-stream",
        help="Stream the LLM response token-by-token (default on).",
    ),
) -> None:
    """Rate a finished SWAT+ run (Module 3 evaluation stage).

    Runs the evaluation rules: the SWAT+ Editor hydrology checks on the
    annual-average outputs and, with ``--observed``, NSE, KGE, PBIAS and
    R2 at every gauge, daily and monthly, rated by Moriasi et al. (2015).
    Daily and monthly outputs are cached as parquet in the project's
    ``swatplus_studio_v1/`` folder. Unless ``--skip-llm`` is given, the LLM
    explains the findings with the Module 3 (evaluation) prompt.
    """

    def produce(txtinout: Path, console: Console) -> SetupCheckResult:
        # Built last, right before the run that closes it.
        backend = _select_backend(provider, skip_llm=skip_llm, console=console)
        return asyncio.run(
            _run_check_with_optional_live(
                path=txtinout,
                backend=backend,
                skip_llm=skip_llm,
                stream=stream,
                model=model,
                console=console,
                stage="evaluation",
                observed=observed,
            )
        )

    _run_diagnostic(
        "evaluate",
        path,
        produce,
        observed=None if observed is None else str(observed),
        skip_llm=skip_llm,
        provider=provider,
        model=model,
        stream=stream,
    )


@app.command()
def review(
    calibration: Path = typer.Argument(  # noqa: B008
        ...,
        exists=True,
        readable=True,
        help="A calibration folder (<name>_v<N>), or the calibration YAML.",
    ),
    skip_llm: bool = typer.Option(
        False,
        "--skip-llm",
        help="Run rules + render only; do not dispatch any LLM call.",
    ),
    provider: str | None = typer.Option(
        None,
        "--provider",
        help=(
            f"{' | '.join(PROVIDER_CHOICES)}. Default: auto-detect from configured keys "
            f"({', '.join(PROVIDERS)}, in that order), else mock."
        ),
        callback=_provider_callback,
    ),
    model: str | None = typer.Option(
        None,
        "--model",
        help=_MODEL_HELP,
    ),
    stream: bool = typer.Option(
        True,
        "--stream/--no-stream",
        help="Stream the LLM response token-by-token (default on).",
    ),
) -> None:
    """Review a calibration (Module 2), finished or still running.

    Reads the calibration folder (a YAML names the folder it runs in) and
    runs the calibration rules: the plan, steps running or stopped,
    failed runs, the Morris classes, the accepted runs and why the others
    were rejected, how the ranges narrowed, and the validation; setup
    rules that bias a calibration (a uniform can_max) run too. Nothing is
    run or changed. Unless ``--skip-llm`` is given, the LLM explains the
    findings with the Module 2 (calibration) prompt, grounded in the I/O
    docs on the calibrated parameters.
    """
    from swatplus_studio.calibration.results import find_calibration

    try:
        found = find_calibration(Path("."), calibration)
    except Exception as exc:  # a YAML or calibration.json that does not load
        typer.echo(f"review failed: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    assert found is not None  # a named calibration is always found or raises
    project = Path(found[0].project)

    def produce(txtinout: Path, console: Console) -> SetupCheckResult:
        backend = _select_backend(provider, skip_llm=skip_llm, console=console)
        return asyncio.run(
            _run_check_with_optional_live(
                path=txtinout,
                backend=backend,
                skip_llm=skip_llm,
                stream=stream,
                model=model,
                console=console,
                stage="calibration",
                calibration=calibration,
            )
        )

    _run_diagnostic(
        "review",
        project,
        produce,
        calibration=str(calibration),
        skip_llm=skip_llm,
        provider=provider,
        model=model,
        stream=stream,
    )


@app.command()
def topology(
    path: Path = typer.Argument(  # noqa: B008
        ...,
        exists=True,
        file_okay=False,
        dir_okay=True,
        readable=True,
        help="SWAT+ Editor project folder, or a TxtInOut/ folder.",
    ),
    out: Path | None = typer.Option(  # noqa: B008
        None,
        "--out",
        file_okay=False,
        help="Folder for the tables. Default: the project's swatplus_studio_v1/app/topology/.",
    ),
) -> None:
    """Build the basin graph and write its tables (channels, subbasins, aquifers, routing units).

    Reads chandeg.con, reservoir.con, aquifer.con and rout_unit.con, finds
    the subbasin of every channel through the aquifers and routing units,
    the outlet of every subbasin and the outfalls, and writes
    channels.csv, subbasins.csv, aquifers.csv and routing_units.csv
    (notes.txt lists anything that did not fit together).
    """

    def body(txtinout: Path, console: Console) -> None:
        from rich.table import Table

        from swatplus_studio.parser.txtinout import TxtInOutProject
        from swatplus_studio.project_state import project_topology_dir

        graph = TxtInOutProject.read(txtinout).topology.graph()
        folder = out if out is not None else project_topology_dir(path)
        paths = graph.write_tables(folder)
        receiving = sum(r.receives_water for r in graph.reservoirs.values())
        console.print(
            f"[bold]{len(graph.channels)}[/bold] channels, [bold]{len(graph.subbasins)}[/bold] "
            f"subbasins, [bold]{len(graph.aquifers)}[/bold] aquifers, "
            f"[bold]{len(graph.routing_units)}[/bold] routing units, "
            f"{len(graph.reservoirs)} reservoirs ({receiving} receive water); "
            f"outfalls: {', '.join(str(o) for o in graph.outfalls) or 'none'}"
        )
        subbasins = graph.subbasin_table()
        if not subbasins.empty:
            table = Table("subbasin", "outlet channel", "channels", "area km2", "upstream km2")
            for row in subbasins.head(40).itertuples(index=False):
                table.add_row(
                    str(row.subbasin),
                    str(row.outlet_channel),
                    str(row.channels),
                    f"{row.area_km2:,.1f}",
                    f"{row.upstream_area_km2:,.1f}",
                )
            console.print(table)
            if len(subbasins) > 40:
                console.print(f"... {len(subbasins) - 40} more in subbasins.csv")
        for note in graph.notes:
            console.print(f"[yellow]note:[/yellow] {note}")
        console.print("Tables: " + ", ".join(str(p) for p in paths))

    _run_session("topology", path, body)


@app.command()
def calibrate(
    config_path: Path = typer.Argument(  # noqa: B008
        ...,
        exists=True,
        dir_okay=False,
        readable=True,
        help="Calibration YAML (project, executable, observed data, gauges, parameters, iterations).",
    ),
    root: Path | None = typer.Option(  # noqa: B008
        None,
        "--root",
        file_okay=False,
        help="Calibration folder. Default: the latest matching <name>_v<N> in swatplus_studio_v1/runs/calibration, or a new one.",
    ),
) -> None:
    """Run the hierarchical calibration (Module 2): Morris, sampling, runs, acceptance, narrowing.

    Each iteration screens its parameters with Morris (LH-OAT), draws its
    parameter sets, runs them in parallel worker folders, scores every run
    (relative errors of runoff coefficient, BFI and ET; NSE and KGE at a
    monthly or daily step) and narrows the ranges from the accepted runs
    by Morris class. Every finished run is saved at once: running the same
    command again resumes an interrupted calibration.
    """
    import yaml
    from rich.table import Table

    from swatplus_studio.calibration.config import load_config
    from swatplus_studio.calibration.driver import run_calibration
    from swatplus_studio.runner.engine import RunResult

    try:
        config = load_config(config_path)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        Console().print(f"[bold red]calibrate failed:[/bold red] {config_path}: {exc}")
        raise typer.Exit(code=1) from exc

    def body(txtinout: Path, console: Console) -> None:
        def progress(step: str, result: RunResult, ok: int, total: int) -> None:
            note = "" if result.message is None else f": {result.message}"
            console.print(
                f"[{step}] run {result.run_id} {result.status} in {result.seconds:,.0f} s "
                f"({ok}/{total} ok){note}"
            )

        outcome = run_calibration(config, root=root, progress=progress)
        console.print(f"Calibration folder: {outcome.root}")
        for result in outcome.iterations:
            console.print(
                f"[bold]{result.name}[/bold]: {result.accepted} of {result.runs} runs accepted "
                f"({result.ok} ran); tables in {result.folder}"
            )
            table = Table("parameter", "class", "range", "narrowed to")
            narrowed = {r.key: r for r in result.next_ranges}
            for r in result.ranges:
                new = narrowed[r.key]
                table.add_row(
                    r.key,
                    result.classes.get(r.key, "Not screened"),
                    f"{r.min:g} to {r.max:g}",
                    f"{new.min:g} to {new.max:g}",
                )
            console.print(table)
        check = outcome.validation
        if check is not None:
            console.print(
                f"[bold]validation[/bold] ({check.window.start} to {check.window.end}): "
                f"{check.accepted} of {check.runs} accepted sets still accepted ({check.ok} ran); "
                f"tables in {check.folder}"
            )

    _run_session("calibrate", Path(config.project), body)


@app.command()
def runs(
    folder: Path = typer.Argument(  # noqa: B008
        ...,
        exists=True,
        file_okay=False,
        help="A calibration folder (<name>_v<N>) or one batch folder (holding runs.sqlite).",
    ),
    workers: int | None = typer.Option(
        None,
        "--workers",
        min=1,
        help="Parallel runs for the time-left estimate (default: cores - 1).",
    ),
    show_failures: bool = typer.Option(
        False, "--failures", help="List the failed and timed-out runs."
    ),
    export: Path | None = typer.Option(  # noqa: B008
        None,
        "--export",
        file_okay=False,
        help="Write runs.csv and one CSV per kept output (batch folder only).",
    ),
) -> None:
    """Show how far a calibration or a batch is: runs ok, failed, pending, and the time left.

    Reads only the runs.sqlite files, so it works while the calibration runs.
    """
    from rich.table import Table

    from swatplus_studio.runner.engine import default_workers
    from swatplus_studio.runner.report import (
        batch_status,
        calibration_status,
        export_tables,
        failures,
    )
    from swatplus_studio.runner.store import STORE_NAME

    console = Console()
    parallel = workers or default_workers()
    batches = [folder] if (folder / STORE_NAME).is_file() else []
    if batches:
        steps = [batch_status(folder)]
    else:
        table = calibration_status(folder)
        if table.empty:
            console.print(
                f"[bold red]runs failed:[/bold red] no {STORE_NAME} in {folder} or its steps"
            )
            raise typer.Exit(code=1)
        steps = [batch_status(folder / step) for step in table["step"]]
        batches = [folder / step for step in table["step"]]
    view = Table(
        "step", "runs", "ok", "failed", "timeout", "pending", "mean run", "time left", "finished"
    )
    for path, status in zip(batches, steps, strict=True):
        left = status.hours_left(parallel)
        view.add_row(
            path.name if path == folder else path.relative_to(folder).as_posix(),
            str(status.total),
            str(status.ok),
            str(status.failed),
            str(status.timeout),
            str(status.pending),
            "" if status.mean_seconds is None else f"{status.mean_seconds / 60:,.1f} min",
            "" if left is None or status.pending == 0 else f"{left:,.1f} h",
            "yes" if status.finished else "no",
        )
    console.print(view)
    console.print(f"time left assumes {parallel} runs at a time")
    if show_failures:
        for path in batches:
            bad = failures(path)
            for row in bad.itertuples(index=False):
                step = path.name if path == folder else path.relative_to(folder).as_posix()
                console.print(f"{step} run {row.run_id} {row.status}: {row.message}")
    if export is not None:
        if len(batches) != 1 or batches[0] != folder:
            console.print("[bold red]runs failed:[/bold red] --export needs one batch folder")
            raise typer.Exit(code=1)
        for path in export_tables(folder, export):
            console.print(f"wrote {path}")


def _run_diagnostic(
    command: str,
    path: Path,
    produce: Callable[[Path, Console], SetupCheckResult],
    **session_fields: object,
) -> None:
    """``check`` / ``evaluate``: run :func:`_run_session` and render the result."""

    def body(txtinout: Path, console: Console) -> None:
        render_setup_check_result(produce(txtinout, console), console)

    _run_session(command, path, body, **session_fields)


def _run_session(
    command: str,
    path: Path,
    body: Callable[[Path, Console], None],
    **session_fields: object,
) -> None:
    """Session log, error reporting and exit code shared by the project commands."""
    with contextlib.suppress(OSError):  # a read-only project is still checked
        open_project_state(path, version=__version__)
    session_id = telemetry.start_session(_session_sink_factory(project_logs_dir(path)))
    # The project folder's name only, however the path was typed.
    telemetry.emit(
        "session_start", command=command, project_path=path.resolve().name, **session_fields
    )
    console = Console()
    exit_code = 0
    try:
        body(resolve_txtinout_dir(path), console)
    except typer.Exit as exc:
        exit_code = exc.exit_code
        raise
    except KeyboardInterrupt:
        exit_code = _EXIT_INTERRUPTED
        raise
    except Exception as exc:
        exit_code = 1
        console.print(f"[bold red]{command} failed:[/bold red] {exc}")
    finally:
        telemetry.emit("user_action", command=command, exit_code=exit_code)
        telemetry.emit("session_end", command=command, exit_code=exit_code)
    if exit_code != 0:
        raise typer.Exit(code=exit_code)
    # The id only helps locate a log file, so say nothing when none was written.
    if telemetry.is_enabled():
        typer.echo(f"session: {session_id}")


_CHAT_EXIT = frozenset({"/exit", "/quit"})


@app.command()
def chat(
    path: Path = typer.Argument(  # noqa: B008
        ...,
        exists=True,
        file_okay=False,
        dir_okay=True,
        readable=True,
        help="SWAT+ Editor project folder, or a TxtInOut/ folder.",
    ),
    observed: Path | None = typer.Option(  # noqa: B008
        None,
        "--observed",
        exists=True,
        readable=True,
        help=(
            "Observed streamflow (HMSCal multisite format: the folder holding "
            "obs_index.csv, or that file), so the fit at each gauge is part of the context."
        ),
    ),
    resume: str | None = typer.Option(
        None,
        "--resume",
        help="Continue a saved chat: its id (chat-<time>-<hex>) or 'last'.",
    ),
    save: bool = typer.Option(
        True,
        "--save/--no-save",
        help="Keep the transcript in the project's swatplus_studio_v1/app/chats/ (default on).",
    ),
    provider: str | None = typer.Option(
        None,
        "--provider",
        help=(
            f"{' | '.join(PROVIDER_CHOICES)}. Default: auto-detect from configured keys "
            f"({', '.join(PROVIDERS)}, in that order), else mock."
        ),
        callback=_provider_callback,
    ),
    model: str | None = typer.Option(
        None,
        "--model",
        help=_MODEL_HELP,
    ),
    stream: bool = typer.Option(
        True,
        "--stream/--no-stream",
        help="Stream each answer token-by-token (default on).",
    ),
) -> None:
    """Ask questions about a SWAT+ project, grounded in its findings and the SWAT+ I/O docs.

    The project is parsed and its setup and evaluation rules run once;
    every question then gets its own I/O-docs passages. Type ``/exit``
    (or end the input) to quit.
    """

    def body(txtinout: Path, console: Console) -> None:
        backend = _select_backend(provider, skip_llm=False, console=console)
        asyncio.run(
            _chat_loop(
                txtinout,
                backend=backend,
                console=console,
                observed=observed,
                resume=resume,
                save=save,
                model=model,
                stream=stream,
            )
        )

    _run_session(
        "chat",
        path,
        body,
        observed=None if observed is None else str(observed),
        resume=resume,
        save=save,
        provider=provider,
        model=model,
        stream=stream,
    )


async def _chat_loop(
    txtinout: Path,
    *,
    backend: LLMBackend,
    console: Console,
    observed: Path | None,
    resume: str | None,
    save: bool,
    model: str | None,
    stream: bool,
) -> None:
    """Read questions until ``/exit`` or end of input; print each answer."""
    try:
        session = open_chat(
            txtinout,
            backend=backend,
            observed=observed,
            resume=resume,
            save=save,
            model=model,
        )
        earlier = len(session.history) // 2
        saved = f"saved as {session.session_id}" if session.session_id else "not saved"
        console.print(
            f"[bold]chat[/bold] on {txtinout}: {len(session.findings)} findings"
            + (f", {earlier} earlier exchanges" if earlier else "")
            + f"; {saved}. Type /exit to quit."
        )
        while True:
            try:
                question = (await asyncio.to_thread(console.input, "[bold]you>[/bold] ")).strip()
            except EOFError:
                break
            if question in _CHAT_EXIT:
                break
            if not question:
                continue
            try:
                if stream:
                    response = await session.ask(
                        question,
                        stream=True,
                        on_delta=lambda chunk: console.print(
                            chunk, end="", markup=False, highlight=False
                        ),
                    )
                    console.print()
                else:
                    response = await session.ask(question)
                    console.print(response.text, markup=False, highlight=False)
            except LLMError as exc:
                console.print(f"[bold red]LLM unavailable:[/bold red] {exc}")
                continue
            if response.unknown_citations:
                unknown = ", ".join(response.unknown_citations)
                console.print(f"[yellow]citations not in the passages shown: {unknown}[/yellow]")
    finally:
        await _close_backend(backend)


@app.command()
def serve(
    path: Path | None = typer.Argument(  # noqa: B008
        None,
        exists=True,
        file_okay=False,
        dir_okay=True,
        readable=True,
        help=(
            "SWAT+ Editor project folder, or a TxtInOut/ folder. Without it the UI "
            "starts with no project open and opens one from the sidebar."
        ),
    ),
    host: str = typer.Option(
        "127.0.0.1",
        "--host",
        help="Bind address. Default 127.0.0.1 (localhost only). Pass 0.0.0.0 at your own risk.",
    ),
    port: int = typer.Option(
        8765,
        "--port",
        help="TCP port. Default 8765; vite dev proxy expects this value.",
    ),
    static_dir: Path | None = typer.Option(  # noqa: B008
        None,
        "--static-dir",
        exists=True,
        file_okay=False,
        dir_okay=True,
        readable=True,
        help="Directory with a built UI bundle (e.g. ui/dist/) to mount at /.",
    ),
    observed: Path | None = typer.Option(  # noqa: B008
        None,
        "--observed",
        exists=True,
        readable=True,
        help=(
            "Observed streamflow in the HMSCal multisite format (the folder holding "
            "obs_index.csv, or that file); enables the gauge fits and the hydrograph."
        ),
    ),
    provider: str | None = typer.Option(
        None,
        "--provider",
        help=(
            f"LLM for the UI's assistant bar: {' | '.join(PROVIDER_CHOICES)}. Default: "
            f"auto-detect from configured keys ({', '.join(PROVIDERS)}), else mock."
        ),
        callback=_provider_callback,
    ),
    model: str | None = typer.Option(
        None,
        "--model",
        help=_MODEL_HELP,
    ),
    calibration: Path | None = typer.Option(  # noqa: B008
        None,
        "--calibration",
        exists=True,
        readable=True,
        help=(
            "Calibration for the Calibration screen: a calibration folder, or the calibration "
            "YAML. Default: the project's calibration started or resumed last."
        ),
    ),
) -> None:
    """Serve the UI API from a SWAT+ project folder.

    Starts a local FastAPI server exposing ``/api/project``,
    ``/api/findings`` and ``/api/landuse`` against the parsed project,
    ``/api/gauges`` and ``/api/hydrograph`` with ``--observed``,
    ``/api/calibration`` (a calibration's blocks, progress and results,
    read again on every request), and ``/api/assistant``, which streams
    the assistant bar's answers from the LLM chosen with ``--provider``
    (the mock backend without a key).
    Endpoints the UI needs but the backend can't populate yet return
    HTTP 501; the UI renders a graceful placeholder.

    FastAPI and uvicorn are optional deps; if they're missing the
    command exits with an install hint (``pip install 'swatplus-studio[serve]'``)
    rather than a raw ``ModuleNotFoundError``.

    The project is parsed once, before the server starts: a project that
    cannot be read (e.g. a SWAT+ revision below the supported floor) exits
    1 with the reason instead of answering every request with HTTP 500.
    When bound to a loopback address the server only answers requests
    whose ``Host`` header names the local machine (DNS-rebinding guard).
    Every ``/api/`` request needs the session key printed at start: open
    the UI at the address shown, which carries it (``#token=...``).
    """
    try:
        import uvicorn

        from swatplus_studio.api.server import ProjectLoadError, allowed_hosts_for, create_app
    except ImportError as exc:
        typer.echo(
            "serve: fastapi/uvicorn not installed. "
            "run `pip install 'swatplus-studio[serve]'` and retry.",
            err=True,
        )
        raise typer.Exit(code=1) from exc

    if path is None and (observed is not None or calibration is not None):
        typer.echo("serve: --observed and --calibration need a project folder", err=True)
        raise typer.Exit(code=1)
    try:
        txtinout = None if path is None else resolve_txtinout_dir(path)
    except ValueError as exc:
        typer.echo(f"serve: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    token = secrets.token_urlsafe(24)
    try:
        app_instance = create_app(
            txtinout,
            static_dir=static_dir,
            allowed_hosts=allowed_hosts_for(host),
            observed=observed,
            backend=_select_backend(provider, skip_llm=False, console=Console()),
            model=model,
            calibration=calibration,
            session_token=token,
        )
    except ProjectLoadError as exc:
        typer.echo(f"serve: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    shown = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    typer.echo(f"serve: open the UI at http://{shown}:{port}/#token={token}")
    typer.echo(f"serve: or, with the Vite dev server, at http://localhost:5173/#token={token}")
    uvicorn.run(app_instance, host=host, port=port, log_level="info")


async def _run_check_with_optional_live(
    *,
    path: Path,
    backend: LLMBackend,
    skip_llm: bool,
    stream: bool,
    model: str | None,
    console: Console,
    stage: Stage = "setup",
    observed: Path | None = None,
    calibration: Path | None = None,
) -> SetupCheckResult:
    """Thin wrapper that binds a Rich ``Live`` panel to streamed deltas.

    Kept as a function (rather than inlined) so the ``check`` command
    stays linear and testable; tests that want to exercise streaming
    can call :func:`run_setup_check` directly without the ``Live``
    dance.
    """
    try:
        if skip_llm or not stream:
            return await run_setup_check(
                path,
                backend=backend,
                skip_llm=skip_llm,
                stream=False,
                model=model,
                stage=stage,
                observed=observed,
                calibration=calibration,
            )
        buffer = Text()
        panel = Panel(buffer, title="LLM response (streaming…)", border_style="green")
        with Live(panel, console=console, refresh_per_second=12, transient=True) as live:

            def _on_delta(chunk: str) -> None:
                buffer.append(chunk)
                live.update(panel)

            return await run_setup_check(
                path,
                backend=backend,
                skip_llm=False,
                stream=True,
                on_delta=_on_delta,
                model=model,
                stage=stage,
                observed=observed,
                calibration=calibration,
            )
    finally:
        await _close_backend(backend)


async def _close_backend(backend: LLMBackend) -> None:
    """Release the backend's HTTP client, inside the loop that used it.

    ``aclose`` is not part of the :class:`LLMBackend` protocol (the mock
    has nothing to release), so it is called only when present.
    """
    aclose = getattr(backend, "aclose", None)
    if aclose is not None:
        await aclose()


if __name__ == "__main__":
    app()
