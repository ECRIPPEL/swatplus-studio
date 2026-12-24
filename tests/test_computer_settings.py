"""Tests for this computer's settings: the runs at once (``swatplus_studio.computer_settings``)."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

import swatplus_studio.api.server as server
from swatplus_studio import computer_settings
from swatplus_studio.project_state import user_state_dir
from swatplus_studio.runner.engine import default_workers


def test_four_runs_at_once_unless_the_user_chose_another_number(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(computer_settings.os, "cpu_count", lambda: 8)
    assert computer_settings.parallel_runs() == default_workers() == 4
    assert computer_settings.set_parallel_runs(8) == 8
    assert default_workers() == 8
    kept = json.loads((user_state_dir() / "settings.json").read_text(encoding="utf-8"))
    assert kept == {"parallel_runs": 8}, "kept in the user's folder, not in a project"
    for wrong in (0, 9, 2.5, True):
        with pytest.raises(ValueError, match="from 1 to 8"):
            computer_settings.set_parallel_runs(wrong)  # type: ignore[arg-type]
    monkeypatch.setattr(computer_settings.os, "cpu_count", lambda: 2)
    assert computer_settings.parallel_runs() == 2, "never more than the cores"
    assert computer_settings.standard_parallel_runs() == 2


def test_the_settings_route_answers_without_a_project(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(computer_settings.os, "cpu_count", lambda: 6)
    client = TestClient(server.create_app(None))
    view = client.get("/api/settings/computer").json()
    assert view == {"parallelRuns": 4, "standardParallelRuns": 4, "cores": 6}
    changed = client.post("/api/settings/computer", json={"parallelRuns": 6})
    assert changed.status_code == 200 and changed.json()["parallelRuns"] == 6
    assert client.post("/api/settings/computer", json={"parallelRuns": 7}).status_code == 422
    assert client.post("/api/settings/computer", json={"parallelRuns": 0}).status_code == 422
    assert client.get("/api/settings/computer").json()["parallelRuns"] == 6
