"""End-to-end orchestrator for ``swatplus-studio check <path>`` (Module 1).

Three concerns, one module:

1. :func:`run_setup_check` — parses the TxtInOut project, runs the setup
   stage of the diagnostic engine, builds the Module-1 prompt, dispatches
   one :meth:`LLMBackend.complete` call, and parses the reply through
   :func:`format_module1_response`. Telemetry (``session_start`` /
   ``session_end`` / ``user_action``) is the CLI's job — this function
   stays pure so tests and future callers (e.g. a web UI) can consume it
   without inheriting the CLI's side effects.
2. :class:`SetupCheckResult` — the frozen bundle every caller receives.
   Carries the project path, the condensed :class:`ProjectSummary`, the
   deterministic findings, the parsed LLM response (``None`` when
   ``skip_llm=True`` or when the LLM call failed, in which case
   ``llm_error`` describes the failure), the parser's informational
   notes (drift records, files ``file.cio`` leaves unread, output files
   that failed to parse), and the wall-clock of the whole orchestration.
3. :func:`render_setup_check_result` — the Rich renderer. Kept in the
   same file as the orchestrator because the two evolve together; when
   we add a field to the result we almost always add a row or panel
   here.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from swatplus_studio.diagnostics import DiagnosticEngine, DriftRecord, Finding
from swatplus_studio.diagnostics.rule import Stage
from swatplus_studio.llm.interface import LLMBackend, Message
from swatplus_studio.observed import read_gauge_index
from swatplus_studio.parser.txtinout import TxtInOutProject
from swatplus_studio.project_state import project_retrieval_cache_dir
from swatplus_studio.prompts import (
    FormattedResponse,
    ProjectSummary,
    build_grounded_module1_prompt,
    build_grounded_module2_prompt,
    build_grounded_module3_prompt,
    collect_handles,
    format_module1_response,
)

_LOG = logging.getLogger(__name__)

_SEVERITY_STYLE = {
    "error": "bold red",
    "warning": "yellow",
    "info": "cyan",
}

# Unknown columns listed per file in the parser-notes footer; the rest
# are counted, so a file with dozens of new columns stays one line.
_MAX_COLUMNS_SHOWN = 6
# Values SWAT+ ignores or reads by position (``user_invalid`` drift), at
# most this many listed; the rest are counted.
_MAX_READ_DIFFERENTLY_SHOWN = 10


@dataclass(frozen=True)
class SetupCheckResult:
    """Frozen bundle returned by :func:`run_setup_check`."""

    project_path: Path
    summary: ProjectSummary
    findings: tuple[Finding, ...]
    response: FormattedResponse | None
    duration_ms: int
    # ``"<ExceptionType>: <message>"`` when the LLM call raised. The
    # findings above are still valid in that case; ``response`` is None.
    llm_error: str | None = None
    # Parser notes, informational only (never findings). ``drifts`` is
    # every drift record of the parse; the footer shows the
    # ``unknown_column`` and ``user_invalid`` ones (``tool_bug`` drift
    # feeds setup rules). ``ignored_files`` are default-named inputs
    # on disk that file.cio does not enable; ``output_errors`` are
    # ``(file, error)`` pairs for output files that failed to parse
    # (their ``project.outputs`` field is None).
    drifts: tuple[DriftRecord, ...] = ()
    ignored_files: tuple[str, ...] = ()
    output_errors: tuple[tuple[str, str], ...] = ()
    # Output files that were read but are not listed in the last run's
    # ``files_out.out``: most likely left by an earlier run.
    stale_outputs: tuple[str, ...] = ()


async def run_setup_check(
    path: Path,
    *,
    backend: LLMBackend,
    skip_llm: bool = False,
    stage: Stage = "setup",
    stream: bool = False,
    on_delta: Callable[[str], None] | None = None,
    model: str | None = None,
    retrieval_cache_dir: Path | None = None,
    observed: Path | None = None,
    calibration: Path | None = None,
) -> SetupCheckResult:
    """Parse ``path``, run setup rules, and optionally call the LLM.

    Parameters
    ----------
    path:
        Directory containing a SWAT+ ``TxtInOut`` project.
    backend:
        Backend used when ``skip_llm`` is ``False``. Unused otherwise —
        callers that know they only want the rule-engine output can
        still pass a :class:`~swatplus_studio.llm.backends.mock.MockBackend`
        or any sentinel that satisfies the protocol.
    skip_llm:
        When ``True``, return ``response=None`` without dispatching a
        completion. Useful for offline runs and for tests that don't
        want to script a reply.
    stage:
        Diagnostic pipeline stage. Defaults to ``"setup"`` because that
        is the only stage wired into Module 1 today; the kwarg is kept
        so Module 2/3 can reuse the orchestrator without a fork.
    stream:
        When ``True``, dispatch via :meth:`LLMBackend.stream` and
        accumulate deltas into the final response text. When ``False``
        (default), a single :meth:`LLMBackend.complete` call is made —
        cheaper, and still the right choice for tests and for
        :class:`MockBackend` where tokens land in one shot anyway.
        Ignored when ``skip_llm`` is ``True``.
    on_delta:
        Optional observer invoked for each streamed text chunk. A
        terminal renderer uses this to update a ``rich.live.Live``
        panel; tests use it to assert chunk order. Ignored when
        ``skip_llm`` or ``stream`` are ``False``.
    model:
        Model id to request. ``None`` lets the backend use its
        ``DEFAULT_MODEL``.
    retrieval_cache_dir:
        Where the I/O docs corpus and BM25 index are cached. ``None``
        (default) keeps them inside the analysed project, under
        ``swatplus_studio_v1/app/cache/retrieval`` (see
        :func:`swatplus_studio.project_state.project_state_dir`). Unused
        when ``skip_llm`` is ``True``.

    observed:
        Observed streamflow in the HMSCal multisite format (the folder
        holding ``obs_index.csv``, or that file), attached to the project
        with :meth:`TxtInOutProject.with_observed` so the evaluation
        rules on gauges run. ``None`` leaves those rules skipped.
    calibration:
        Only for ``stage="calibration"``: the calibration folder or YAML
        to review (see :func:`~swatplus_studio.calibration.results.find_calibration`);
        ``None`` reviews the project's calibration started or resumed
        last. It is read and attached with
        :meth:`TxtInOutProject.with_calibration`, and the LLM explains the
        findings with the Module 2 (calibration) prompt, grounded in the
        I/O docs on the calibrated parameters.

    Parse failures propagate; a rule that fails is reported by the
    engine as an internal-error finding. Retrieval failures degrade
    inside :mod:`swatplus_studio.prompts.grounding` (the prompt then carries
    no passages), so there is no second fallback layer here: a bug in
    prompt assembly propagates. An exception raised by the backend call
    does not: the result keeps its findings, carries ``response=None``,
    and sets ``llm_error`` to ``"<ExceptionType>: <message>"``.
    """
    t0 = time.perf_counter()
    project = TxtInOutProject.read(path)
    if observed is not None:
        project = project.with_observed(read_gauge_index(observed))
    terms: tuple[str, ...] = ()
    if stage == "calibration":
        from swatplus_studio.calibration.results import find_calibration, read_calibration

        found = find_calibration(path, calibration)
        if found is None:
            raise ValueError(
                f"no calibration in the swatplus_studio_v1/runs/calibration folder of {path}; "
                "name a calibration folder or YAML"
            )
        record = read_calibration(*found)
        project = project.with_calibration(record)
        terms = tuple(dict.fromkeys(r.name for it in record.iterations for r, _active in it.listed))
    engine = DiagnosticEngine.from_builtin_rules()
    findings = tuple(engine.run(project, stage=stage))
    summary = ProjectSummary.from_project(project)

    response: FormattedResponse | None = None
    llm_error: str | None = None
    if not skip_llm:
        cache_dir = (
            retrieval_cache_dir
            if retrieval_cache_dir is not None
            else project_retrieval_cache_dir(path)
        )
        # The evaluation stage is Module 3, calibration Module 2; setup is Module 1.
        if stage == "calibration":
            messages, passages = build_grounded_module2_prompt(
                list(findings), summary, terms=terms, cache_dir=cache_dir
            )
        else:
            build_prompt = (
                build_grounded_module3_prompt
                if stage == "evaluation"
                else build_grounded_module1_prompt
            )
            messages, passages = build_prompt(list(findings), summary, cache_dir=cache_dir)
        try:
            raw_text = await _dispatch(
                backend, messages, stream=stream, on_delta=on_delta, model=model
            )
        except Exception as exc:
            # The findings are deterministic and already computed; a
            # timeout, auth failure or provider outage must not hide
            # them. Record the failure so the renderer can show it.
            llm_error = _describe_exception(exc)
            _LOG.warning("LLM call failed (%s); returning findings without a response", llm_error)
        else:
            known = collect_handles(findings, passages)
            response = format_module1_response(raw_text, known)

    duration_ms = round((time.perf_counter() - t0) * 1000)
    return SetupCheckResult(
        project_path=Path(path),
        summary=summary,
        findings=findings,
        response=response,
        duration_ms=duration_ms,
        llm_error=llm_error,
        drifts=project.drifts,
        ignored_files=project.ignored_files,
        output_errors=project.outputs.errors,
        stale_outputs=stale_output_files(project),
    )


async def _dispatch(
    backend: LLMBackend,
    messages: list[Message],
    *,
    stream: bool,
    on_delta: Callable[[str], None] | None,
    model: str | None,
) -> str:
    """Send ``messages`` to ``backend`` and return the full reply text."""
    if stream:
        chunks: list[str] = []
        async for delta in backend.stream(messages, model=model):
            chunks.append(delta)
            if on_delta is not None:
                on_delta(delta)
        return "".join(chunks)
    llm_response = await backend.complete(messages, model=model)
    return llm_response.text


def _describe_exception(exc: BaseException) -> str:
    # Some transport errors (e.g. ``httpx.ReadTimeout``) stringify to an
    # empty message; the type name alone is still actionable.
    message = str(exc).strip()
    name = type(exc).__name__
    return f"{name}: {message}" if message else name


def _render_summary_panel(summary: ProjectSummary, project_path: Path) -> Panel:
    body = Table.grid(padding=(0, 2))
    body.add_column(style="bold")
    body.add_column()
    for field, value in summary.model_dump().items():
        body.add_row(field, "-" if value is None else str(value))
    return Panel(body, title=f"Project summary: {project_path}", border_style="cyan")


def _render_findings_table(findings: tuple[Finding, ...]) -> Table:
    table = Table(
        title=f"Diagnostic findings ({len(findings)})",
        show_lines=False,
        expand=True,
    )
    table.add_column("severity", no_wrap=True)
    table.add_column("rule", style="magenta", no_wrap=True)
    table.add_column("location", style="dim")
    table.add_column("message")
    for finding in findings:
        style = _SEVERITY_STYLE.get(finding.severity, "")
        table.add_row(
            Text(finding.severity, style=style),
            finding.rule_ref,
            finding.location or "-",
            finding.message,
        )
    return table


def _render_response_panel(response: FormattedResponse) -> Panel:
    body = Text(response.text)
    # Highlight every citation span so the reader sees which handles the
    # LLM actually pinned. We colour known vs. unknown differently so a
    # skim catches citations that point outside the allowlist.
    unknown = set(response.unknown_citations)
    for citation in response.citations:
        style = "red" if citation.handle in unknown else "green"
        body.stylize(style, citation.start, citation.end)

    title = "LLM response"
    if response.has_unknown_citations:
        title += f"; unknown handles: {', '.join(response.unknown_citations)}"
    return Panel(body, title=title, border_style="green")


def _render_llm_error_panel(llm_error: str) -> Panel:
    # Text (not markup) so brackets in a provider error message are
    # printed verbatim instead of being parsed as Rich styles.
    body = Text()
    body.append(f"LLM unavailable: {llm_error}", style="bold red")
    body.append("\nThe findings above come from the rule engine and are unaffected.")
    return Panel(body, title="LLM error", border_style="red")


def _unknown_columns_by_file(drifts: tuple[DriftRecord, ...]) -> dict[str, list[str]]:
    by_file: dict[str, list[str]] = {}
    for drift in drifts:
        if drift.category != "unknown_column":
            continue
        columns = by_file.setdefault(drift.file, [])
        if drift.column not in columns:
            columns.append(drift.column)
    return by_file


def _read_differently(drifts: tuple[DriftRecord, ...]) -> list[DriftRecord]:
    return [d for d in drifts if d.category == "user_invalid"]


def _short_output_error(name: str, error: str) -> str:
    """``error`` from the file name on, without the folder a parse error starts with.

    Parse errors read ``<path>:<line>: <reason>``; the absolute folder
    adds nothing next to the project-summary panel.
    """
    start = error.find(f"{name}:")
    return error[start:] if start >= 0 else f"{name}: {error}"


def stale_output_files(project: TxtInOutProject) -> tuple[str, ...]:
    """Output files read from the folder that the last run's ``files_out.out`` does not list."""
    frames = project.outputs.model_dump(exclude={"folder", "errors"})
    return tuple(
        f"{name}.txt"
        for name, frame in frames.items()
        if frame is not None and frame.attrs.get("listed_in_files_out") is False
    )


def _render_parser_notes(result: SetupCheckResult) -> Panel | None:
    """Footer listing what the parser saw but no rule reports, or None if nothing.

    Informational: unknown header columns (grouped by file), values
    SWAT+ ignores or reads by position, default-named input files that
    ``file.cio`` leaves unread, output files that failed to parse, and
    output files the last run did not write.
    """
    unknown = _unknown_columns_by_file(result.drifts)
    differently = _read_differently(result.drifts)
    if not (
        unknown
        or differently
        or result.ignored_files
        or result.output_errors
        or result.stale_outputs
    ):
        return None
    # Text (not markup): file names and parser messages may hold brackets.
    sections: list[Text] = []
    if unknown:
        text = Text()
        text.append("Unknown columns", style="bold")
        text.append(" (not in SWAT+ Studio's baseline; their values were not used):")
        for file, columns in unknown.items():
            hidden = len(columns) - _MAX_COLUMNS_SHOWN
            more = f" (+{hidden} more)" if hidden > 0 else ""
            text.append(f"\n  {file}: {', '.join(columns[:_MAX_COLUMNS_SHOWN])}{more}")
        sections.append(text)
    if differently:
        text = Text()
        text.append("Read differently by SWAT+", style="bold")
        text.append(" (values SWAT+ ignores, or lines it reads by position):")
        for drift in differently[:_MAX_READ_DIFFERENTLY_SHOWN]:
            text.append(f"\n  {drift.file}, {drift.column}: {drift.observed}")
            text.append(f"\n      SWAT+: {drift.expected_by_fortran}", style="dim")
        hidden = len(differently) - _MAX_READ_DIFFERENTLY_SHOWN
        if hidden > 0:
            text.append(f"\n  (+{hidden} more)")
        sections.append(text)
    if result.ignored_files:
        text = Text()
        text.append("Not read", style="bold")
        text.append(" (file.cio switches the slot off or names another file): ")
        text.append(", ".join(result.ignored_files))
        sections.append(text)
    if result.output_errors:
        text = Text()
        text.append("Output files that failed to parse", style="bold")
        text.append(" (left out of the analysis):")
        for name, error in result.output_errors:
            text.append(f"\n  {_short_output_error(name, error)}")
        sections.append(text)
    if result.stale_outputs:
        text = Text()
        text.append("Outputs from an earlier run", style="bold")
        text.append(" (not listed in files_out.out; their values may not match this run): ")
        text.append(", ".join(result.stale_outputs))
        sections.append(text)
    return Panel(Text("\n").join(sections), title="Parser notes", border_style="dim")


def render_setup_check_result(result: SetupCheckResult, console: Console) -> None:
    """Print ``result`` to ``console`` in a three-section Rich layout.

    Layout: (1) project-summary panel, (2) findings table, (3) LLM
    response panel — with citations highlighted and unknown handles
    called out in the title. The LLM panel is omitted when
    ``result.response is None`` (offline / ``--skip-llm`` runs) so the
    output stays honest about what ran. When the LLM call failed, a red
    "LLM unavailable" panel takes its place. A dim "Parser notes" footer
    follows when the parser recorded unknown columns, unread input files
    or output parse errors.
    """
    console.print(_render_summary_panel(result.summary, result.project_path))
    console.print(_render_findings_table(result.findings))
    if result.response is not None:
        console.print(_render_response_panel(result.response))
    elif result.llm_error is not None:
        console.print(_render_llm_error_panel(result.llm_error))
    notes = _render_parser_notes(result)
    if notes is not None:
        console.print(notes)
    console.print(f"[dim]completed in {result.duration_ms} ms[/dim]")


__all__ = [
    "SetupCheckResult",
    "render_setup_check_result",
    "run_setup_check",
]
