"""Conversation about one SWAT+ project (``swatplus-ai chat``).

A :class:`ChatSession` holds what every turn needs: the project summary,
the rule findings (setup and evaluation stages; the gauge rule too when
observed data is attached), the LLM backend and the conversation so far.
Each question gets the project's status, record and settings as they are
then, and I/O-docs passages on the SWAT+ names of its context
(:func:`~swatplus_ai.prompts.grounding.retrieve_passages_for_context`),
sent with that question only, so the stored history stays plain text.
Replies are checked like the setup report: a ``[doc:<id>]`` handle the
model was not shown is reported as unknown.

Transcripts are JSON lines in ``<TxtInOut>/swatplusai/app/chats/<id>.jsonl``
(:class:`ChatStore`), one record per message, so a conversation can be
resumed.
"""

from __future__ import annotations

import json
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

from swatplus_ai.diagnostics import DiagnosticEngine
from swatplus_ai.diagnostics.finding import Finding
from swatplus_ai.llm.interface import LLMBackend, Message
from swatplus_ai.modules.setup_check import _dispatch
from swatplus_ai.observed import read_gauge_index
from swatplus_ai.parser.txtinout import TxtInOutProject
from swatplus_ai.project_record import render_for_assistant
from swatplus_ai.project_state import (
    project_chats_dir,
    project_retrieval_cache_dir,
    read_manifest,
)
from swatplus_ai.prompts import (
    FormattedResponse,
    ProjectSummary,
    build_chat_messages,
    collect_handles,
    format_module1_response,
    grounding,
)
from swatplus_ai.prompts.app_context import render_project_settings
from swatplus_ai.prompts.project_status import (
    documentation_terms,
    project_status,
    render_status,
    swatplus_names,
)

MAX_HISTORY_MESSAGES: Final = 20
"""Prior messages sent with each question (ten exchanges). Older ones stay in the transcript."""

BRIEF_INSTRUCTION: Final = "(Answer in at most two sentences.)"
"""Appended to a question asked with ``brief=True`` (the UI's compact assistant bar)."""


class ChatStore:
    """The JSON-lines transcript of one chat, appended one message at a time."""

    def __init__(self, path: Path) -> None:
        self.path = path

    @property
    def session_id(self) -> str:
        return self.path.stem

    @classmethod
    def new(cls, chats_dir: Path) -> ChatStore:
        """A store for a new chat; the file is created by the first message."""
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        return cls(chats_dir / f"chat-{stamp}-{secrets.token_hex(2)}.jsonl")

    @classmethod
    def find(cls, chats_dir: Path, session: str) -> ChatStore:
        """The saved chat ``session``: its id, or ``"last"`` for the newest one."""
        if session == "last":
            saved = sorted(chats_dir.glob("chat-*.jsonl"))
            if not saved:
                raise FileNotFoundError(f"no saved chat in {chats_dir}")
            return cls(saved[-1])
        path = chats_dir / f"{session.removesuffix('.jsonl')}.jsonl"
        if not path.is_file():
            raise FileNotFoundError(f"no saved chat {session!r} in {chats_dir}")
        return cls(path)

    def load(self) -> list[Message]:
        if not self.path.is_file():
            return []
        lines = self.path.read_text(encoding="utf-8").splitlines()
        records = [json.loads(line) for line in lines if line.strip()]
        return [Message(role=r["role"], content=r["content"]) for r in records]

    def append(self, message: Message) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        record = {
            "time": datetime.now(UTC).isoformat(timespec="seconds"),
            "role": message.role,
            "content": message.content,
        }
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")


@dataclass
class ChatSession:
    """One conversation about a parsed project."""

    project_path: Path
    summary: ProjectSummary
    findings: tuple[Finding, ...]
    backend: LLMBackend
    evaluation: tuple[Finding, ...] = ()
    names: frozenset[str] = frozenset()  # the project's SWAT+ names (see swatplus_names)
    store: ChatStore | None = None
    history: list[Message] = field(default_factory=list)
    model: str | None = None
    retrieval_cache_dir: Path | None = None

    @property
    def session_id(self) -> str | None:
        """The transcript's id, or ``None`` when the chat is not saved."""
        return None if self.store is None else self.store.session_id

    async def ask(
        self,
        question: str,
        *,
        stream: bool = False,
        on_delta: Callable[[str], None] | None = None,
        brief: bool = False,
        screen: str | None = None,
    ) -> FormattedResponse:
        """Answer ``question`` and add the exchange to the history (and the transcript).

        ``brief`` asks for a short answer and ``screen`` names the screen
        it was asked on (a ``CHAT_SCREENS`` key); the history keeps the
        plain question. A backend failure propagates and leaves the
        history unchanged.
        """
        cache_dir = (
            self.retrieval_cache_dir
            if self.retrieval_cache_dir is not None
            else project_retrieval_cache_dir(self.project_path)
        )
        terms = documentation_terms(
            question, self.findings, self.names, read_manifest(self.project_path)
        )
        passages = grounding.retrieve_passages_for_context(terms, cache_dir=cache_dir)
        status = render_status(project_status(self.project_path, self.findings, self.evaluation))
        messages = build_chat_messages(
            self.findings,
            self.summary,
            self.history[-MAX_HISTORY_MESSAGES:],
            f"{question}\n\n{BRIEF_INSTRUCTION}" if brief else question,
            passages,
            evaluation=self.evaluation,
            screen=screen,
            # Read again each time: the Run screen may have changed them, and
            # a run or a calibration block may have ended since.
            settings=render_project_settings(self.project_path),
            record=render_for_assistant(self.project_path),
            status=status,
        )
        raw = await _dispatch(
            self.backend, messages, stream=stream, on_delta=on_delta, model=self.model
        )
        handles = collect_handles((*self.findings, *self.evaluation), passages)
        response = format_module1_response(raw, handles)
        for message in (
            Message(role="user", content=question),
            Message(role="assistant", content=raw),
        ):
            self.history.append(message)
            if self.store is not None:
                self.store.append(message)
        return response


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
        project_path=Path(path),
        summary=ProjectSummary.from_project(project),
        findings=findings,
        evaluation=evaluation,
        names=swatplus_names(project),
        backend=backend,
        store=store,
        history=history,
        model=model,
        retrieval_cache_dir=retrieval_cache_dir,
    )


__all__ = ["BRIEF_INSTRUCTION", "MAX_HISTORY_MESSAGES", "ChatSession", "ChatStore", "open_chat"]
