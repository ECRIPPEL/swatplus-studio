"""Shared fixtures for the ``swatplus_studio.modules`` test package.

Telemetry reset, home isolation and ``enable_telemetry`` come from the
root ``tests/conftest.py``. This file only adds what is specific to the
module tests:

* ``_stub_retrieval``: autouses the root ``no_real_retrieval`` fixture
  so no module test reaches the gitbook fetcher or the BM25 cache on
  disk. Tests that want specific retrieved passages re-patch
  :func:`swatplus_studio.prompts.grounding.retrieve_passages_for_findings`
  in their own body (later ``monkeypatch.setattr`` wins).
* ``minimal_project_path``: a per-test copy of the synthetic project.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

FIXTURES_DIR = Path(__file__).parent.parent / "fixtures"


@pytest.fixture(autouse=True)
def _stub_retrieval(no_real_retrieval: None) -> None:
    """Opt every module test into the root ``no_real_retrieval`` stub."""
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
