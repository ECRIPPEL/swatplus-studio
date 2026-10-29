"""End-to-end orchestrator for ``swatplus-ai check <path>`` (Module 1).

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
   ``llm_error`` describes the failure), and the wall-clock of the
   whole orchestration.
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

from swatplus_ai.diagnostics import DiagnosticEngine, Finding
from swatplus_ai.llm.interface import LLMBackend, Message
from swatplus_ai.parser.txtinout import TxtInOutProject
from swatplus_ai.project_state import project_retrieval_cache_dir
from swatplus_ai.prompts import (
    FormattedResponse,
    ProjectSummary,
    StaticPassage,
    build_grounded_module1_prompt,
    build_module1_prompt,
    collect_handles,
    format_module1_response,
)

_LOG = logging.getLogger(__name__)

_SEVERITY_STYLE = {
    "error": "bold red",
    "warning": "yellow",
    "info": "cyan",
}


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


async def run_setup_check(
    path: Path,
    *,
    backend: LLMBackend,
    skip_llm: bool = False,
    stage: str = "setup",
    stream: bool = False,
    on_delta: Callable[[str], None] | None = None,
    model: str | None = None,
    retrieval_cache_dir: Path | None = None,
) -> SetupCheckResult:
    """Parse ``path``, run setup rules, and optionally call the LLM.

    Parameters
    ----------
    path:
        Directory containing a SWAT+ ``TxtInOut`` project.
    backend:
        Backend used when ``skip_llm`` is ``False``. Unused otherwise —
        callers that know they only want the rule-engine output can
        still pass a :class:`~swatplus_ai.llm.backends.mock.MockBackend`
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
        ``.swatplus-ai/cache/retrieval`` (see
        :func:`swatplus_ai.project_state.project_state_dir`). Unused
        when ``skip_llm`` is ``True``.

    Parse and rule-engine failures propagate. An exception raised by
    the backend call does not: the result keeps its findings, carries
    ``response=None``, and sets ``llm_error`` to
    ``"<ExceptionType>: <message>"``.
    """
    t0 = time.perf_counter()
    project = TxtInOutProject.read(path)
    engine = DiagnosticEngine.from_builtin_rules()
    findings = tuple(engine.run(project, stage=stage))
    summary = ProjectSummary.from_project(project)

    response: FormattedResponse | None = None
    llm_error: str | None = None
    if not skip_llm:
        passages: tuple[StaticPassage, ...] = ()
        try:
            cache_dir = (
                retrieval_cache_dir
                if retrieval_cache_dir is not None
                else project_retrieval_cache_dir(path)
            )
            messages, passages = build_grounded_module1_prompt(
                list(findings), summary, cache_dir=cache_dir
            )
        except Exception as exc:
            # Grounding already swallows per-rule retriever exceptions
            # (`retrieve_passages_for_findings` logs + continues), so this
            # only fires on a genuinely broken prompt-build path — e.g. a
            # future retrieval-API change that raises at import / setup, or
            # a bug in the composition layer. Fall back to the un-grounded
            # prompt so the user still gets findings + a formatted reply
            # rather than a stack trace, and log loudly so the regression
            # is visible in session logs.
            _LOG.warning(
                "grounded prompt build failed (%s: %s); falling back to un-grounded prompt",
                type(exc).__name__,
                exc,
            )
            messages = build_module1_prompt(list(findings), summary)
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
        body.add_row(field, "—" if value is None else str(value))
    return Panel(body, title=f"Project summary — {project_path}", border_style="cyan")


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
            finding.id,
            finding.location or "—",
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
        title += f" — unknown handles: {', '.join(response.unknown_citations)}"
    return Panel(body, title=title, border_style="green")


def _render_llm_error_panel(llm_error: str) -> Panel:
    # Text (not markup) so brackets in a provider error message are
    # printed verbatim instead of being parsed as Rich styles.
    body = Text()
    body.append(f"LLM unavailable: {llm_error}", style="bold red")
    body.append("\nThe findings above come from the rule engine and are unaffected.")
    return Panel(body, title="LLM error", border_style="red")


def render_setup_check_result(result: SetupCheckResult, console: Console) -> None:
    """Print ``result`` to ``console`` in a three-section Rich layout.

    Layout: (1) project-summary panel, (2) findings table, (3) LLM
    response panel — with citations highlighted and unknown handles
    called out in the title. The LLM panel is omitted when
    ``result.response is None`` (offline / ``--skip-llm`` runs) so the
    output stays honest about what ran. When the LLM call failed, a red
    "LLM unavailable" panel takes its place.
    """
    console.print(_render_summary_panel(result.summary, result.project_path))
    console.print(_render_findings_table(result.findings))
    if result.response is not None:
        console.print(_render_response_panel(result.response))
    elif result.llm_error is not None:
        console.print(_render_llm_error_panel(result.llm_error))
    console.print(f"[dim]completed in {result.duration_ms} ms[/dim]")


__all__ = [
    "SetupCheckResult",
    "render_setup_check_result",
    "run_setup_check",
]
