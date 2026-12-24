"""Shared fixtures for ``swatplus-studio`` CLI tests.

Home-directory isolation, telemetry state reset and the in-memory token
store (so CLI tests never reach the OS keychain) are suite-wide autouse
fixtures in ``tests/conftest.py``.

``_stub_retrieval`` autouses the root ``no_real_retrieval`` fixture (see
``tests/conftest.py``): every ``check`` run without ``--skip-llm`` would
otherwise build the grounded prompt against the real I/O docs fetcher.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

FIXTURES_DIR = Path(__file__).parent.parent / "fixtures"


@pytest.fixture(autouse=True)
def _stub_retrieval(no_real_retrieval: None) -> None:
    del no_real_retrieval


@pytest.fixture
def minimal_project_path(tmp_path: Path) -> Path:
    """Per-test copy of the committed synthetic SWAT+ project (a bare TxtInOut).

    A copy, not the committed folder: ``check`` writes its session log
    and retrieval cache into the analysed project's ``swatplus_studio_v1/``.
    """
    project = tmp_path / "txtinout_minimal"
    shutil.copytree(FIXTURES_DIR / "txtinout_minimal", project)
    return project
