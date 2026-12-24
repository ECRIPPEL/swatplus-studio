"""A conversation about one SWAT+ project (``swatplus-studio chat`` and the assistant bar).

The conversation itself is the assistant's (:mod:`swatplus_ai.chat`): its
history, the request it sends, the tools it may call. The Studio opens it
on a project (:func:`open_chat`): it parses the project, runs its rules
(setup and evaluation stages; the gauge rule too when observed data is
attached) and gives the session its context
(:class:`~swatplus_studio.assistant.context.StudioContext`), the project's
documentation cache and the folder of its transcripts
(``<TxtInOut>/swatplus_studio_v1/app/chats/<id>.jsonl``).
"""

from __future__ import annotations

from pathlib import Path

from swatplus_ai.chat import BRIEF_INSTRUCTION, MAX_HISTORY_MESSAGES, ChatSession, ChatStore
from swatplus_ai.llm.interface import LLMBackend, Message

from swatplus_studio.assistant.context import StudioContext
from swatplus_studio.assistant.project_status import swatplus_names
from swatplus_studio.assistant.summary import summarize_project
from swatplus_studio.diagnostics import DiagnosticEngine
from swatplus_studio.observed import read_gauge_index
from swatplus_studio.parser.txtinout import TxtInOutProject
from swatplus_studio.project_state import project_chats_dir, project_retrieval_cache_dir


def open_chat(
    path: Path,
    *,
    backend: LLMBackend,
    observed: Path | None = None,
    resume: str | None = None,
    save: bool = True,
    model: str | None = None,
    retrieval_cache_dir: Path | None = None,
) -> ChatSession:
    """Parse the project at ``path``, run its rules and open a chat on it.

    ``resume`` continues a saved chat (its id, or ``"last"``); with
    ``save`` false its history is loaded but nothing more is written.
    Raises :class:`FileNotFoundError` when ``resume`` names no saved chat.
    """
    project = TxtInOutProject.read(path)
    if observed is not None:
        project = project.with_observed(read_gauge_index(observed))
    engine = DiagnosticEngine.from_builtin_rules()
    findings = tuple(engine.run(project, stage="setup"))
    evaluation = tuple(engine.run(project, stage="evaluation"))
    chats = project_chats_dir(path)
    history: list[Message] = []
    store: ChatStore | None = None
    if resume is not None:
        found = ChatStore.find(chats, resume)
        history = found.load()
        store = found if save else None
    elif save:
        store = ChatStore.new(chats)
    return ChatSession(
        summary=summarize_project(project),
        findings=findings,
        evaluation=evaluation,
        context=StudioContext(Path(path), swatplus_names(project)),
        backend=backend,
        store=store,
        history=history,
        model=model,
        retrieval_cache_dir=retrieval_cache_dir or project_retrieval_cache_dir(path),
    )


__all__ = ["BRIEF_INSTRUCTION", "MAX_HISTORY_MESSAGES", "ChatSession", "ChatStore", "open_chat"]
