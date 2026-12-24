"""``swatplus-studio check`` when the LLM call fails.

The findings are deterministic and computed before the LLM is called, so
a timeout or provider error must not hide them: the command still prints
the project summary and the findings table, then an "LLM unavailable"
panel, and exits 0 because the deterministic part succeeded.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from swatplus_studio.cli import app as root_app
from swatplus_studio.llm.credentials import key_name
from swatplus_studio.llm.interface import LLMError, LLMResponse, Message
from swatplus_studio.llm.tokens import MemoryTokenStore


def _install_failing_backend(monkeypatch: pytest.MonkeyPatch, exc: Exception) -> None:
    """Replace ``AnthropicBackend`` in the CLI with one that raises ``exc``."""

    class _FailingBackend:
        def __init__(self, api_key: str, *, client: Any = None) -> None:
            del api_key, client

        async def complete(
            self,
            messages: list[Message],
            *,
            model: str | None = None,
            max_tokens: int = 1024,
            temperature: float = 0.7,
        ) -> LLMResponse:
            del messages, model, max_tokens, temperature
            raise exc

        async def stream(
            self,
            messages: list[Message],
            *,
            model: str | None = None,
            max_tokens: int = 1024,
            temperature: float = 0.7,
        ) -> AsyncIterator[str]:
            del messages, model, max_tokens, temperature
            yield "partial "
            raise exc

    monkeypatch.setattr("swatplus_studio.llm.credentials.AnthropicBackend", _FailingBackend)


def _assert_findings_rendered(stdout: str) -> None:
    assert "Project summary" in stdout
    assert "Diagnostic findings (" in stdout
    assert "check failed" not in stdout


def test_check_renders_findings_when_complete_raises(
    monkeypatch: pytest.MonkeyPatch,
    memory_token_store: MemoryTokenStore,
    minimal_project_path: Path,
    isolated_home: Path,
) -> None:
    del isolated_home
    memory_token_store.set(key_name("anthropic"), "sk-anthropic-key")
    _install_failing_backend(monkeypatch, LLMError("upstream overloaded"))
    result = CliRunner().invoke(
        root_app,
        ["check", str(minimal_project_path), "--provider", "anthropic", "--no-stream"],
    )
    assert result.exit_code == 0, result.stdout
    _assert_findings_rendered(result.stdout)
    assert "LLM unavailable: LLMError: upstream overloaded" in result.stdout
    assert result.stdout.index("Diagnostic findings (") < result.stdout.index("LLM unavailable")


def test_check_renders_findings_when_stream_raises(
    monkeypatch: pytest.MonkeyPatch,
    memory_token_store: MemoryTokenStore,
    minimal_project_path: Path,
    isolated_home: Path,
) -> None:
    del isolated_home
    memory_token_store.set(key_name("anthropic"), "sk-anthropic-key")
    # An empty-message timeout: the panel falls back to the type name.
    _install_failing_backend(monkeypatch, httpx.ReadTimeout(""))
    result = CliRunner().invoke(
        root_app,
        ["check", str(minimal_project_path), "--provider", "anthropic", "--stream"],
    )
    assert result.exit_code == 0, result.stdout
    _assert_findings_rendered(result.stdout)
    assert "LLM unavailable: ReadTimeout" in result.stdout
    assert "session:" in result.stdout
