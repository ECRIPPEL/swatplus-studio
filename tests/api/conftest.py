"""Shared fixtures for the API tests."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

import swatplus_studio.api.server as server

_FIXTURES = (Path(__file__).parents[1] / "fixtures").resolve()


@pytest.fixture(autouse=True)
def _committed_fixtures_stay_clean(monkeypatch: pytest.MonkeyPatch) -> None:
    """Opening a project writes its swatplus_studio_v1/ folder; never into tests/fixtures.

    Many API tests open the committed minimal fixture directly; a test
    that checks the folder works on a copy in tmp_path, where opening
    behaves as for a user.
    """
    real: Callable[..., Path] = server.open_project_state

    def guarded(path: Path, *, version: str) -> Path:
        if Path(path).resolve().is_relative_to(_FIXTURES):
            return Path(path) / "swatplus_studio_v1"
        return real(path, version=version)

    monkeypatch.setattr(server, "open_project_state", guarded)
