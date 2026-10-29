"""Shared fixtures for ``swatplus-ai`` CLI tests.

Mirrors the isolation fixtures under ``tests/modules/`` so CLI tests
don't touch the user's real home, don't leak telemetry state into each
other, and — crucially — never reach the OS keychain.

``_stub_retrieval`` autouses the root ``no_real_retrieval`` fixture (see
``tests/conftest.py``): every ``check`` run without ``--skip-llm`` would
otherwise build the grounded prompt against the real I/O docs fetcher.
"""

from __future__ import annotations

import shutil
from collections import deque
from pathlib import Path
from typing import Any

import pytest

import swatplus_ai.telemetry as telemetry

FIXTURES_DIR = Path(__file__).parent.parent / "fixtures"


@pytest.fixture(autouse=True)
def reset_telemetry_state(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(telemetry, "_DEFAULT_SINK", None)
    monkeypatch.setattr(telemetry, "_SESSION_ID", None)
    monkeypatch.setattr(telemetry, "_BUFFER", deque(maxlen=telemetry._BUFFER_MAXLEN))
    monkeypatch.setattr(telemetry, "_SINK_FAILURE_WARNED", False)


@pytest.fixture(autouse=True)
def _stub_retrieval(no_real_retrieval: None) -> None:
    del no_real_retrieval


@pytest.fixture
def isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("SWATPLUS_AI_NO_LOG", raising=False)
    return tmp_path


@pytest.fixture
def enable_telemetry(monkeypatch: pytest.MonkeyPatch) -> None:
    def _always_enabled(*_args: Any, **_kwargs: Any) -> bool:
        return True

    monkeypatch.setattr("swatplus_ai.telemetry.config.is_enabled", _always_enabled)


@pytest.fixture
def minimal_project_path(tmp_path: Path) -> Path:
    """Per-test copy of the committed synthetic SWAT+ project (a bare TxtInOut).

    A copy, not the committed folder: ``check`` writes its session log
    and retrieval cache into the analysed project's ``.swatplus-ai/``.
    """
    project = tmp_path / "txtinout_minimal"
    shutil.copytree(FIXTURES_DIR / "txtinout_minimal", project)
    return project
