"""The Studio's side of a chat: ``open_chat`` and the context it gives the assistant."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from swatplus_ai.llm.backends.mock import MockBackend
from swatplus_ai.llm.interface import Message

from swatplus_studio.assistant.app_context import screen_name
from swatplus_studio.assistant.context import StudioContext
from swatplus_studio.modules.chat import open_chat

MINIMAL = Path(__file__).parent.parent / "fixtures" / "txtinout_minimal"


@pytest.fixture
def project(tmp_path: Path) -> Path:
    copy = tmp_path / "txtinout_minimal"
    shutil.copytree(MINIMAL, copy)
    return copy


def test_open_chat_runs_the_rules_and_resumes(project: Path) -> None:
    first = open_chat(project, backend=MockBackend())
    assert first.findings  # the minimal fixture fires setup rules
    assert first.evaluation  # and evaluation rules, kept apart
    assert first.session_id is not None
    assert first.store is not None
    first.store.append(Message(role="user", content="hello"))
    resumed = open_chat(project, backend=MockBackend(), resume="last")
    assert resumed.session_id == first.session_id
    assert [m.content for m in resumed.history] == ["hello"]
    unsaved = open_chat(project, backend=MockBackend(), resume="last", save=False)
    assert unsaved.store is None
    assert [m.content for m in unsaved.history] == ["hello"]
    assert open_chat(project, backend=MockBackend(), save=False).session_id is None


def test_the_studio_names_the_screen_a_question_is_asked_on() -> None:
    assert screen_name("setup") == "Setup Check"
    assert screen_name("<script>") is None
    assert screen_name(None) is None


def test_the_studio_context_writes_what_the_assistant_reads(project: Path) -> None:
    session = open_chat(project, backend=MockBackend(), save=False)
    context = session.context
    assert isinstance(context, StudioContext)
    guide = context.app_guide("Soil carbon model")
    assert "Run SWAT+, step 3" in guide and "2: Century" in guide
    assert "Setup Check" in context.app_screens()
    status = context.status(session.findings, session.evaluation)
    assert status  # the setup check was never run on this copy: it says so
    assert context.screen_name("calibration") == "Calibration"
    assert "esco" in context.documentation_terms("what does esco do?")
