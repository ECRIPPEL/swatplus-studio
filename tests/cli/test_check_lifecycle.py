"""``swatplus-studio check`` session bookkeeping, backend cleanup and keychain fallbacks.

* The session log records the real exit status: the ``typer.Exit`` code
  as raised, and 130 for Ctrl-C (it used to log 1 and 0 respectively).
* ``session: <id>`` is printed only when a session log was written.
* The backend's HTTP client is closed when the run ends, success or not.
* A keychain that fails at runtime (headless Linux, WSL) does not crash
  ``check``: auto-detect falls back to the mock backend with the usual
  warning.
"""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, ClassVar

import pytest
import typer
from typer.testing import CliRunner

from swatplus_studio.cli import app as root_app
from swatplus_studio.llm.backends.api_key import AnthropicBackend, OpenAIBackend
from swatplus_studio.llm.credentials import key_name
from swatplus_studio.llm.interface import LLMError, LLMResponse, Message
from swatplus_studio.llm.tokens import MemoryTokenStore

_ANSI = re.compile(r"\x1b\[[0-9;]*m")


class ClosableBackend:
    """Protocol-compatible backend that records ``aclose`` calls."""

    instances: ClassVar[list[ClosableBackend]] = []

    def __init__(self, api_key: str, *, client: Any = None) -> None:
        del api_key, client
        self.closed = 0
        self.fail = False
        ClosableBackend.instances.append(self)

    async def complete(
        self,
        messages: list[Message],
        *,
        model: str | None = None,
        max_tokens: int = 1024,
        temperature: float = 0.7,
    ) -> LLMResponse:
        del messages, model, max_tokens, temperature
        if self.fail:
            raise LLMError("upstream overloaded")
        return LLMResponse(
            text="ok", model="fake", input_tokens=1, output_tokens=1, finish_reason="stop"
        )

    async def stream(
        self,
        messages: list[Message],
        *,
        model: str | None = None,
        max_tokens: int = 1024,
        temperature: float = 0.7,
    ) -> AsyncIterator[str]:
        del messages, model, max_tokens, temperature
        yield "ok"

    async def aclose(self) -> None:
        self.closed += 1


@pytest.fixture
def closable_backends(monkeypatch: pytest.MonkeyPatch) -> type[ClosableBackend]:
    ClosableBackend.instances = []
    monkeypatch.setattr("swatplus_studio.llm.credentials.AnthropicBackend", ClosableBackend)
    return ClosableBackend


class _LockedKeychain:
    def get(self, key: str) -> str | None:
        raise LLMError(f"The OS keychain is not available (KeyringLocked reading {key}).")

    def set(self, key: str, value: str) -> None:
        raise LLMError("The OS keychain is not available.")

    def delete(self, key: str) -> None:
        raise LLMError("The OS keychain is not available.")


def _session_events(project: Path) -> list[dict[str, Any]]:
    sessions = sorted((project / "swatplus_studio_v1" / "app" / "logs").glob("session-*.jsonl"))
    assert len(sessions) == 1, sessions
    return [
        json.loads(line)
        for line in sessions[0].read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _logged_exit_code(project: Path) -> int:
    events = _session_events(project)
    assert events[-1]["event_type"] == "session_end"
    code = events[-1]["fields"]["exit_code"]
    assert isinstance(code, int)
    return code


@pytest.mark.parametrize("stream_flag", ["--stream", "--no-stream"])
def test_check_closes_the_backend(
    memory_token_store: MemoryTokenStore,
    closable_backends: type[ClosableBackend],
    minimal_project_path: Path,
    stream_flag: str,
) -> None:
    memory_token_store.set(key_name("anthropic"), "sk-anthropic-key")
    result = CliRunner().invoke(
        root_app, ["check", str(minimal_project_path), "--provider", "anthropic", stream_flag]
    )
    assert result.exit_code == 0, result.output
    assert [b.closed for b in closable_backends.instances] == [1]


def test_check_closes_the_backend_when_the_llm_call_fails(
    memory_token_store: MemoryTokenStore,
    closable_backends: type[ClosableBackend],
    minimal_project_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    memory_token_store.set(key_name("anthropic"), "sk-anthropic-key")
    original_init = ClosableBackend.__init__

    def _failing_init(self: ClosableBackend, api_key: str, *, client: Any = None) -> None:
        original_init(self, api_key, client=client)
        self.fail = True

    monkeypatch.setattr(ClosableBackend, "__init__", _failing_init)
    result = CliRunner().invoke(
        root_app, ["check", str(minimal_project_path), "--provider", "anthropic", "--no-stream"]
    )
    assert result.exit_code == 0, result.output
    assert "LLM unavailable" in result.stdout
    assert [b.closed for b in closable_backends.instances] == [1]


def test_session_id_is_printed_when_a_log_was_written(minimal_project_path: Path) -> None:
    result = CliRunner().invoke(root_app, ["check", str(minimal_project_path), "--skip-llm"])
    assert result.exit_code == 0, result.output
    session_id = _session_events(minimal_project_path)[0]["session_id"]
    assert f"session: {session_id}" in result.stdout


def test_session_id_is_not_printed_when_telemetry_is_off(
    minimal_project_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SWATPLUS_STUDIO_NO_LOG", "1")
    result = CliRunner().invoke(root_app, ["check", str(minimal_project_path), "--skip-llm"])
    assert result.exit_code == 0, result.output
    assert "session:" not in result.stdout
    assert not (minimal_project_path / "swatplus_studio_v1" / "app" / "logs").exists()


def test_session_log_records_the_typer_exit_code(
    minimal_project_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _exit_three(*_args: Any, **_kwargs: Any) -> Any:
        raise typer.Exit(code=3)

    monkeypatch.setattr("swatplus_studio.cli._select_backend", _exit_three)
    result = CliRunner().invoke(root_app, ["check", str(minimal_project_path)])
    assert result.exit_code == 3
    assert _logged_exit_code(minimal_project_path) == 3


def test_session_log_records_ctrl_c_as_130(
    minimal_project_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _interrupt(*_args: Any, **_kwargs: Any) -> Any:
        raise KeyboardInterrupt

    monkeypatch.setattr("swatplus_studio.cli._select_backend", _interrupt)
    result = CliRunner().invoke(root_app, ["check", str(minimal_project_path)])
    assert result.exit_code != 0
    assert _logged_exit_code(minimal_project_path) == 130


def test_auto_detect_falls_back_to_mock_when_keychain_fails(
    minimal_project_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("swatplus_studio.llm.credentials.default_store", _LockedKeychain)
    result = CliRunner().invoke(root_app, ["check", str(minimal_project_path), "--no-stream"])
    assert result.exit_code == 0, result.output
    assert "falling back to MockBackend" in result.stdout
    assert "Traceback" not in result.stdout


def test_auto_detect_falls_back_to_mock_when_keychain_cannot_open(
    minimal_project_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _no_backend() -> MemoryTokenStore:
        raise LLMError("The OS keychain is not available (no recommended keyring backend).")

    monkeypatch.setattr("swatplus_studio.llm.credentials.default_store", _no_backend)
    result = CliRunner().invoke(root_app, ["check", str(minimal_project_path), "--no-stream"])
    assert result.exit_code == 0, result.output
    assert "falling back to MockBackend" in result.stdout


def test_model_help_lists_each_backend_default() -> None:
    result = CliRunner().invoke(root_app, ["check", "--help"])
    assert result.exit_code == 0, result.output
    # Rich wraps the help text inside a box; drop the borders and compare
    # on collapsed whitespace.
    text = " ".join(_ANSI.sub("", result.output).replace("│", " ").split())
    assert AnthropicBackend.DEFAULT_MODEL in text
    assert OpenAIBackend.DEFAULT_MODEL in text
