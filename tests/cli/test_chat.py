"""Tests for the ``swatplus-studio chat`` command (mock backend, no key configured)."""

from __future__ import annotations

import re
from pathlib import Path

from typer.testing import CliRunner

from swatplus_studio.cli import app as root_app

_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def _chat(project: Path, *args: str, input: str) -> tuple[int, str]:
    result = CliRunner().invoke(root_app, ["chat", str(project), "--no-stream", *args], input=input)
    return result.exit_code, _ANSI.sub("", result.output)


def _transcripts(project: Path) -> list[Path]:
    return sorted((project / "swatplus_studio_v1" / "app" / "chats").glob("chat-*.jsonl"))


def test_chat_answers_and_saves_the_transcript(minimal_project_path: Path) -> None:
    code, out = _chat(minimal_project_path, input="What is nyskip?\n/exit\n")
    assert code == 0, out
    assert "findings" in out
    assert "[mock] What is nyskip?" in out
    (saved,) = _transcripts(minimal_project_path)
    assert len(saved.read_text(encoding="utf-8").splitlines()) == 2


def test_chat_resumes_the_last_conversation(minimal_project_path: Path) -> None:
    _chat(minimal_project_path, input="first\n")  # end of input also quits
    code, out = _chat(minimal_project_path, "--resume", "last", input="second\n/quit\n")
    assert code == 0, out
    assert "1 earlier exchanges" in out
    (saved,) = _transcripts(minimal_project_path)
    assert len(saved.read_text(encoding="utf-8").splitlines()) == 4


def test_chat_without_saving_writes_no_transcript(minimal_project_path: Path) -> None:
    code, out = _chat(minimal_project_path, "--no-save", input="hello\n/exit\n")
    assert code == 0, out
    assert "not saved" in out
    assert _transcripts(minimal_project_path) == []


def test_chat_reports_an_unknown_saved_chat(minimal_project_path: Path) -> None:
    code, out = _chat(minimal_project_path, "--resume", "chat-nope", input="")
    assert code == 1
    assert "no saved chat" in out


def test_chat_streams_by_default(minimal_project_path: Path) -> None:
    result = CliRunner().invoke(
        root_app, ["chat", str(minimal_project_path)], input="Stream this\n/exit\n"
    )
    assert result.exit_code == 0, result.output
    assert "[mock] Stream this" in _ANSI.sub("", result.output)
