"""Conversation about one SWAT+ project (``swatplus-studio chat``).

A :class:`ChatSession` holds what every turn needs: the project summary,
the rule findings (setup and evaluation stages; the gauge rule too when
observed data is attached), the LLM backend and the conversation so far.
Each question gets the project's status, record and settings as they are
then, the findings in short, and I/O-docs passages on the SWAT+ names it
uses (:func:`~swatplus_studio.prompts.grounding.retrieve_passages_for_context`),
sent with that question only, so the stored history stays plain text. A
backend that answers with tools may look up the rest
(:mod:`~swatplus_studio.modules.assistant_tools`), up to
:data:`SHALLOW_TOOL_CALLS` calls an answer; the calls and their results go
to the transcript, not to the history the next questions carry.
Replies are checked like the setup report: a ``[doc:<id>]`` handle the
model was not shown is reported as unknown.

Transcripts are JSON lines in ``<TxtInOut>/swatplus_studio_v1/app/chats/<id>.jsonl``
(:class:`ChatStore`), one record per message, so a conversation can be
resumed.
"""

from __future__ import annotations

import asyncio
import json
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final, cast

import swatplus_studio.telemetry as telemetry
from swatplus_studio.diagnostics import DiagnosticEngine
from swatplus_studio.diagnostics.finding import Finding
from swatplus_studio.llm.interface import LLMBackend, LLMError, Message, ToolCapableBackend
from swatplus_studio.modules.assistant_tools import AssistantTools
from swatplus_studio.modules.setup_check import _dispatch
from swatplus_studio.observed import read_gauge_index
from swatplus_studio.parser.txtinout import TxtInOutProject
from swatplus_studio.project_record import render_for_assistant
from swatplus_studio.project_state import (
    project_chats_dir,
    project_retrieval_cache_dir,
)
from swatplus_studio.prompts import (
    FormattedResponse,
    ProjectSummary,
    build_chat_messages,
    collect_handles,
    format_module1_response,
    grounding,
)
from swatplus_studio.prompts.app_context import render_project_settings
from swatplus_studio.prompts.project_status import (
    documentation_terms,
    project_status,
    render_status,
    swatplus_names,
)

MAX_HISTORY_MESSAGES: Final = 20
"""Prior messages sent with each question (ten exchanges). Older ones stay in the transcript."""

BRIEF_INSTRUCTION: Final = "(Answer in at most two sentences.)"
"""Appended to a question asked with ``brief=True`` (the UI's compact assistant bar)."""

SHALLOW_TOOL_CALLS: Final = 2
"""Tool calls a shallow answer may make; then it answers with what it found."""

ANSWER_TIMEOUT_S: Final = 240.0
"""How long one answer may take, its tool calls included."""

_REPEATED = "Error: this call was made already in this answer; answer with what you found."
_USED_UP = "Error: the tool calls of this answer are used up; answer with what you found."
_NO_TEXT = (
    "I could not finish this answer with the lookups I may make. "
    "Ask again, or ask a narrower question."
)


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
        # Tool calls are kept for the record; the conversation is the
        # questions and the answers.
        return [
            Message(role=r["role"], content=r["content"])
            for r in records
            if r.get("role") in ("user", "assistant")
        ]

    def append(self, message: Message) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        record = {
            "time": datetime.now(UTC).isoformat(timespec="seconds"),
            "role": message.role,
            "content": message.content,
        }
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")

    def append_tool_call(self, call: dict[str, Any]) -> None:
        """Keep one tool call of an answer: its tool, arguments and result."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        record = {"time": datetime.now(UTC).isoformat(timespec="seconds"), "role": "tool", **call}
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
    # The tool calls of the last answer (tool, arguments, result), for its record.
    last_tool_calls: list[dict[str, Any]] = field(default_factory=list)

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
        # The documentation on the SWAT+ names the question uses; the rest
        # (the findings' files, a parameter) the assistant looks up.
        terms = documentation_terms(question, (), self.names)
        passages = grounding.retrieve_passages_for_context(terms, cache_dir=cache_dir)
        status = render_status(project_status(self.project_path, self.findings, self.evaluation))
        tools = AssistantTools(self.findings, self.evaluation, cache_dir=cache_dir)
        with_tools = isinstance(self.backend, ToolCapableBackend)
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
            tool_budget=SHALLOW_TOOL_CALLS if with_tools else 0,
        )
        calls: list[dict[str, Any]] = []
        if with_tools:
            try:
                async with asyncio.timeout(ANSWER_TIMEOUT_S):
                    raw = await self._answer_with_tools(
                        messages, tools, calls, on_delta if stream else None
                    )
            except TimeoutError as exc:
                raise LLMError(f"the answer took longer than {ANSWER_TIMEOUT_S:.0f} s") from exc
        else:
            raw = await _dispatch(
                self.backend, messages, stream=stream, on_delta=on_delta, model=self.model
            )
        self.last_tool_calls = calls
        handles = collect_handles((*self.findings, *self.evaluation), [*passages, *tools.passages])
        response = format_module1_response(raw, handles)
        question_message = Message(role="user", content=question)
        answer_message = Message(role="assistant", content=raw)
        self.history += [question_message, answer_message]
        if self.store is not None:
            self.store.append(question_message)
            for call in calls:
                self.store.append_tool_call(call)
            self.store.append(answer_message)
        return response

    async def _answer_with_tools(
        self,
        messages: list[Message],
        tools: AssistantTools,
        calls: list[dict[str, Any]],
        on_text: Callable[[str], None] | None,
    ) -> str:
        """Answer, looking up what the context gives in short: up to
        :data:`SHALLOW_TOOL_CALLS` calls, then an answer in text.

        A call made twice ends the lookups; the last turn may not call tools,
        so the user always gets an answer. Each call goes to ``calls``.
        """
        backend = cast(ToolCapableBackend, self.backend)
        conversation = list(messages)
        texts: list[str] = []
        seen: set[str] = set()
        used = 0
        while True:
            may_call = used < SHALLOW_TOOL_CALLS
            if texts and on_text is not None:
                on_text("\n\n")  # the next turn's text, after the one shown
            answer = await backend.respond(
                conversation,
                tools=tools.specs,
                model=self.model,
                on_text=on_text,
                may_call=may_call,
            )
            if answer.text.strip():
                texts.append(answer.text.strip())
            if not answer.tool_calls or not may_call:
                break
            conversation.append(
                Message(role="assistant", content=answer.text, tool_calls=answer.tool_calls)
            )
            for call in answer.tool_calls:
                key = f"{call.name}:{json.dumps(call.arguments, sort_keys=True)}"
                if key in seen:
                    result, used = _REPEATED, SHALLOW_TOOL_CALLS
                elif used >= SHALLOW_TOOL_CALLS:
                    result = _USED_UP
                else:
                    result = tools.run(call)
                    used += 1
                    seen.add(key)
                    telemetry.emit("llm_tool_call_chosen", tool_name=call.name, level="shallow")
                calls.append({"tool": call.name, "arguments": call.arguments, "result": result})
                conversation.append(Message(role="tool", tool_call_id=call.id, content=result))
        if not texts:
            if on_text is not None:
                on_text(_NO_TEXT)
            return _NO_TEXT
        return "\n\n".join(texts)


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
