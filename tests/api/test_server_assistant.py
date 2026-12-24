"""Tests for the assistant endpoints behind the UI's assistant bar (``/api/assistant``)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from swatplus_studio.api.server import create_app
from swatplus_studio.llm.backends.mock import MockBackend
from swatplus_studio.llm.interface import LLMError, Message
from swatplus_studio.modules.chat import BRIEF_INSTRUCTION

MINIMAL = Path(__file__).parent.parent / "fixtures" / "txtinout_minimal"


class _Recording(MockBackend):
    """Mock backend that keeps every message list it answers."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.seen: list[list[Message]] = []

    async def respond(self, messages: list[Message], **kwargs: Any) -> Any:
        self.seen.append(list(messages))
        return await super().respond(messages, **kwargs)


class _Failing(MockBackend):
    async def respond(self, messages: list[Message], **kwargs: Any) -> Any:
        raise LLMError("provider down")


@pytest.fixture(autouse=True)
def _no_retrieval(no_real_retrieval: None) -> None:
    del no_real_retrieval


@pytest.fixture
def project(tmp_path: Path) -> Path:
    # A copy: the assistant writes its transcript into the project.
    copy = tmp_path / "txtinout_minimal"
    shutil.copytree(MINIMAL, copy)
    return copy


def _ask(client: TestClient, text: str, mode: str = "free") -> Any:
    return client.post("/api/assistant", json={"text": text, "mode": mode})


def _transcript(project: Path) -> list[dict[str, Any]]:
    (path,) = (project / "swatplus_studio_v1" / "app" / "chats").glob("chat-*.jsonl")
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_without_a_backend_the_assistant_is_not_connected() -> None:
    client = TestClient(create_app(MINIMAL))
    assert client.get("/api/assistant").json() == {
        "connected": False,
        "provider": None,
        "model": None,
        "use": None,
        "saved": [],
        "choice": None,
        "storeProblem": None,
        "chatgptAccount": None,
        "verified": False,
    }
    assert _ask(client, "hello").status_code == 501


def test_info_names_the_backend(project: Path) -> None:
    client = TestClient(create_app(project, backend=MockBackend(), model="m-1"))
    assert client.get("/api/assistant").json() == {
        "connected": True,
        "provider": "mock",
        "model": "m-1",
        "use": "offline",
        "saved": [],
        "choice": None,
        "storeProblem": None,
        "chatgptAccount": None,
        "verified": False,
    }


def test_answers_stream_and_keep_the_conversation(project: Path) -> None:
    backend = _Recording(replies=["First answer.", "Second answer."])
    client = TestClient(create_app(project, backend=backend))
    first = _ask(client, "What is nyskip?")
    assert first.status_code == 200
    assert first.headers["content-type"].startswith("text/plain")
    assert first.text == "First answer."
    assert _ask(client, "And esco?").text == "Second answer."
    # The second turn carries the first exchange as history.
    roles = [m.role for m in backend.seen[1]]
    assert roles == ["system", "user", "assistant", "user"]
    assert "findings" in backend.seen[1][0].content.lower()
    assert [r["content"] for r in _transcript(project)] == [
        "What is nyskip?",
        "First answer.",
        "And esco?",
        "Second answer.",
    ]


def test_concise_mode_asks_for_a_short_answer(project: Path) -> None:
    backend = _Recording(replies=["Short."])
    client = TestClient(create_app(project, backend=backend))
    _ask(client, "Is the warmup long enough?", mode="concise")
    question = backend.seen[0][-1].content
    assert question.startswith("Is the warmup long enough?")
    assert BRIEF_INSTRUCTION in question
    assert _transcript(project)[0]["content"] == "Is the warmup long enough?"


def test_requests_that_are_not_json_or_not_valid_are_refused(project: Path) -> None:
    client = TestClient(create_app(project, backend=MockBackend()))
    plain = client.post(
        "/api/assistant", content='{"text": "x"}', headers={"content-type": "text/plain"}
    )
    assert plain.status_code == 415
    assert _ask(client, "").status_code == 422
    assert client.post("/api/assistant", json={"text": "x", "mode": "loud"}).status_code == 422


def test_a_backend_failure_is_reported_in_the_answer(project: Path) -> None:
    client = TestClient(create_app(project, backend=_Failing()))
    res = _ask(client, "hello")
    assert res.status_code == 200
    assert "LLM unavailable: provider down" in res.text
    assert not (project / "swatplus_studio_v1" / "app" / "chats").exists()


def test_the_question_names_the_screen_it_was_asked_on(project: Path) -> None:
    backend = _Recording(replies=["Three."])
    client = TestClient(create_app(project, backend=backend))
    client.post("/api/assistant", json={"text": "How many warnings?", "screen": "setup"})
    system, *_, question = backend.seen[0]
    assert "Asked on the Setup Check screen." in question.content
    assert "### Setup Check findings" in system.content
    assert "### Run output findings" in system.content
    assert _transcript(project)[0]["content"] == "How many warnings?"


def test_an_error_in_the_app_is_reported_in_the_answer(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1.0 unzipped over 0.6 kept a rule file whose check 1.0 dropped: the
    # rules raised while the answer streamed, and the cut stream reached
    # the AskBar only as "network error".
    from swatplus_studio.diagnostics.engine import DiagnosticEngine

    def broken(cls: type[DiagnosticEngine]) -> DiagnosticEngine:
        raise KeyError("No check registered under name 'gone'")

    client = TestClient(create_app(project, backend=MockBackend()))
    monkeypatch.setattr(DiagnosticEngine, "from_builtin_rules", classmethod(broken))
    res = _ask(client, "hello")
    assert res.status_code == 200
    assert "The assistant hit an error in SWAT+ai:" in res.text
    assert "No check registered under name 'gone'" in res.text


def test_the_chat_knows_the_app_and_the_projects_settings(project: Path) -> None:
    backend = _Recording(replies=["Run SWAT+, step 3."])
    client = TestClient(create_app(project, backend=backend))
    _ask(client, "How do I get the soil carbon pools?")
    system = backend.seen[0][0].content
    assert "## The app's screens" in system and "Run SWAT+" in system
    assert backend.tools_seen[0][0].name == "lookup_app_guide", "the model options are a lookup"
    assert "- Soil carbon model: Static soil carbon (0)" in system


def test_the_chat_reads_the_projects_record(project: Path) -> None:
    from swatplus_studio.project_record import note_run

    backend = _Recording(replies=["Run with rev 62."])
    client = TestClient(create_app(project, backend=backend))
    note_run(
        project,
        {"status": "done", "executable": "rev61.0.1_64rel.exe", "swatplus_revision": "61.0.1"},
    )
    _ask(client, "Is this run fine?")
    system = backend.seen[0][0].content
    assert "## Project record" in system
    assert '"executable": "rev61.0.1_64rel.exe"' in system, "read again for each question"
    assert "**SWAT+ versions:**" in system
    assert str(project) not in system.split("## Project record")[1].split("## Project summary")[0]


def test_the_status_comes_first_and_the_documentation_follows_swat_names(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from swatplus_studio.prompts import grounding

    searched: list[list[str]] = []
    monkeypatch.setattr(
        grounding, "retrieve_passages_for_context", lambda terms, **_: searched.append(terms) or ()
    )
    backend = _Recording(replies=["First run the Setup Check."])
    client = TestClient(create_app(project, backend=backend))
    _ask(client, "posso calibrar? e o hydrology.hyd?")
    system = backend.seen[0][0].content
    order = [system.index(f"## {h}") for h in ("Project status", "Project record", "Findings")]
    assert order == sorted(order), "the status first, then the project, then the findings"
    status = system.split("## Project status")[1].split("## Project record")[0]
    assert "The Setup Check has not run on this project" in status
    assert searched[0][0] == "hydrology.hyd", "the SWAT+ name of the question, not its words"
    assert "posso" not in searched[0]
