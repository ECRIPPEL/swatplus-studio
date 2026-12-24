"""Tests for the ``swatplus-studio config`` sub-app.

Keyring integration with the host OS keychain is deliberately **not**
exercised here: CI runners don't have one, and tests must never touch
the developer's real credential store. The root ``memory_token_store``
fixture patches :func:`swatplus_studio.llm.credentials.default_store` to a
:class:`MemoryTokenStore`; the real :class:`KeyringTokenStore` is tested
separately in ``tests/llm/test_tokens.py``.
"""

from __future__ import annotations

from typing import Any

import pytest
from typer.testing import CliRunner

from swatplus_studio.config_cli import app
from swatplus_studio.llm.credentials import key_name
from swatplus_studio.llm.interface import LLMError
from swatplus_studio.llm.tokens import MemoryTokenStore


@pytest.fixture
def store(memory_token_store: MemoryTokenStore) -> MemoryTokenStore:
    """The fresh per-test in-memory store (see ``tests/conftest.py``)."""
    return memory_token_store


def _run(args: list[str]) -> Any:
    return CliRunner().invoke(app, args)


def test_set_key_writes_to_store(store: MemoryTokenStore) -> None:
    result = _run(["set-key", "anthropic", "sk-xxx"])
    assert result.exit_code == 0, result.stdout
    assert store.get(key_name("anthropic")) == "sk-xxx"
    assert "key stored" in result.stdout


def test_set_key_without_key_argument_prompts_with_hidden_input(
    store: MemoryTokenStore,
) -> None:
    # The recommended form: no secret on the command line, so nothing
    # lands in shell history.
    result = CliRunner().invoke(app, ["set-key", "anthropic"], input="sk-prompted\n")
    assert result.exit_code == 0, result.stdout
    assert store.get(key_name("anthropic")) == "sk-prompted"
    assert "API key" in result.stdout
    # hide_input=True: the typed key is never echoed back.
    assert "sk-prompted" not in result.stdout


def test_set_key_dash_reads_key_from_stdin(store: MemoryTokenStore) -> None:
    result = CliRunner().invoke(app, ["set-key", "openai", "-"], input="  sk-from-stdin \n")
    assert result.exit_code == 0, result.stdout
    # Surrounding whitespace and the trailing newline are stripped.
    assert store.get(key_name("openai")) == "sk-from-stdin"
    assert "sk-from-stdin" not in result.stdout


def test_set_key_dash_rejects_empty_stdin(store: MemoryTokenStore) -> None:
    result = CliRunner().invoke(app, ["set-key", "anthropic", "-"], input="  \n")
    assert result.exit_code == 2
    assert "empty" in result.stdout.lower()
    assert store.get(key_name("anthropic")) is None


def test_show_key_never_leaks_key_material(store: MemoryTokenStore) -> None:
    store.set(key_name("anthropic"), "sk-secret-abcdef")
    result = _run(["show-key", "anthropic"])
    assert result.exit_code == 0
    assert "present" in result.stdout
    # The literal key — and any 4-char prefix of it — must never appear.
    assert "sk-secret" not in result.stdout
    assert "abcdef" not in result.stdout


def test_show_key_unset_reports_unset(store: MemoryTokenStore) -> None:
    del store
    result = _run(["show-key", "anthropic"])
    assert result.exit_code == 0
    assert "unset" in result.stdout


def test_delete_key_is_idempotent(store: MemoryTokenStore) -> None:
    # First delete on an unset key must still exit 0.
    first = _run(["delete-key", "openai"])
    assert first.exit_code == 0
    store.set(key_name("openai"), "sk-x")
    second = _run(["delete-key", "openai"])
    assert second.exit_code == 0
    assert store.get(key_name("openai")) is None
    third = _run(["delete-key", "openai"])
    assert third.exit_code == 0


def test_status_lists_both_providers(store: MemoryTokenStore) -> None:
    store.set(key_name("anthropic"), "sk-x")
    result = _run(["status"])
    assert result.exit_code == 0
    assert "anthropic: present" in result.stdout
    assert "openai: unset" in result.stdout


def test_set_key_rejects_invalid_provider(store: MemoryTokenStore) -> None:
    del store
    result = _run(["set-key", "groq", "sk-x"])
    assert result.exit_code == 2
    assert "unknown provider" in result.stdout


def test_show_key_rejects_invalid_provider(store: MemoryTokenStore) -> None:
    del store
    result = _run(["show-key", "claude"])
    assert result.exit_code == 2


def test_set_key_rejects_empty_key_after_strip(store: MemoryTokenStore) -> None:
    result = _run(["set-key", "anthropic", "   "])
    assert result.exit_code == 2
    assert "empty" in result.stdout.lower()
    # Nothing was written to the store.
    assert store.get(key_name("anthropic")) is None


def test_keyring_missing_exits_with_install_hint(monkeypatch: pytest.MonkeyPatch) -> None:
    # Simulate the optional dep missing: _default_store raises LLMError.
    def _raise() -> MemoryTokenStore:
        raise LLMError(
            "KeyringTokenStore requires the optional 'keyring' package. "
            "Install it with:  pip install 'swatplus-studio[secrets]'."
        )

    monkeypatch.setattr("swatplus_studio.llm.credentials.default_store", _raise)
    result = _run(["show-key", "anthropic"])
    assert result.exit_code == 1
    assert "swatplus-studio[secrets]" in result.stdout


def test_provider_normalized_case_insensitively(store: MemoryTokenStore) -> None:
    result = _run(["set-key", "ANTHROPIC", "sk-upper"])
    assert result.exit_code == 0
    assert store.get(key_name("anthropic")) == "sk-upper"


class _LockedKeychain:
    """Token store whose every call fails the way an unusable keychain does."""

    def _fail(self) -> None:
        raise LLMError("The OS keychain is not available (KeyringLocked: collection is locked).")

    def get(self, key: str) -> str | None:
        del key
        self._fail()
        return None

    def set(self, key: str, value: str) -> None:
        del key, value
        self._fail()

    def delete(self, key: str) -> None:
        del key
        self._fail()


@pytest.mark.parametrize(
    "args",
    [
        ["set-key", "anthropic", "sk-x"],
        ["show-key", "anthropic"],
        ["delete-key", "openai"],
        ["status"],
    ],
)
def test_keychain_runtime_failure_exits_one_without_traceback(
    monkeypatch: pytest.MonkeyPatch, args: list[str]
) -> None:
    # Headless Linux / WSL: the store opens, then every call fails. Each
    # command must report the reason and exit 1, not crash.
    monkeypatch.setattr("swatplus_studio.llm.credentials.default_store", _LockedKeychain)
    result = _run(args)
    assert result.exit_code == 1, result.output
    assert "OS keychain is not available" in result.stdout
    assert result.exception is None or isinstance(result.exception, SystemExit)


def test_set_key_fails_before_prompting_when_keychain_unusable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _no_backend() -> MemoryTokenStore:
        raise LLMError("The OS keychain is not available (no recommended keyring backend).")

    monkeypatch.setattr("swatplus_studio.llm.credentials.default_store", _no_backend)
    result = CliRunner().invoke(app, ["set-key", "anthropic"], input="sk-should-not-be-read\n")
    assert result.exit_code == 1
    assert "API key" not in result.stdout  # the hidden prompt never appeared
    assert "OS keychain is not available" in result.stdout
