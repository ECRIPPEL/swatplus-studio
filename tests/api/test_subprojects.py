"""Restart project: a new SWAT+ Studio project in the same TxtInOut, the earlier ones kept."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import swatplus_studio.api.server as server
import swatplus_studio.project_state as project_state
from swatplus_studio.llm.backends.mock import MockBackend

FIXTURE = Path(__file__).parents[1] / "fixtures" / "txtinout_minimal"


def _project(tmp_path: Path) -> Path:
    return Path(shutil.copytree(FIXTURE, tmp_path / "robit" / "TxtInOut"))


def _changed_by_a_run(project: Path) -> str:
    """What SWAT+ Studio does before it changes time.sim: keep the original, then change it."""
    original = (project / "time.sim").read_text(encoding="utf-8")
    kept = project / "swatplus_studio_v1" / "runs" / "simulation" / "original"
    kept.mkdir(parents=True, exist_ok=True)
    (kept / "time.sim").write_text(original, encoding="utf-8")
    lines = original.splitlines()
    lines[0] = "time.sim: changed by a run"
    (project / "time.sim").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return original


def test_restart_starts_a_new_project_from_zero_and_keeps_the_first(tmp_path: Path) -> None:
    project = _project(tmp_path)
    client = TestClient(server.create_app(None, backend=MockBackend()))
    assert client.post("/api/project/open", json={"path": str(project)}).status_code == 200
    assert client.post("/api/project/name", json={"name": "Robit basin"}).status_code == 200
    first = project / "swatplus_studio_v1"
    original = _changed_by_a_run(project)
    (first / "exports").mkdir(parents=True, exist_ok=True)
    (first / "exports" / "fit.csv").write_text("gauge,nse\n", encoding="utf-8")

    res = client.post("/api/project/restart", json={})
    assert res.status_code == 200, res.text
    meta = res.json()
    assert (meta["subproject"], meta["subprojects"]) == (2, 2)
    assert (meta["name"], meta["named"]) == ("Robit basin", True)  # one name for the project
    second = project / "swatplus_studio_v2"
    # The input files SWAT+ Studio changed are the originals again, kept in the new one too.
    assert (project / "time.sim").read_text(encoding="utf-8") == original
    assert (second / "runs" / "simulation" / "original" / "time.sim").is_file()
    # From zero: nothing of the first one; the first one stays as it was.
    assert not (second / "exports" / "fit.csv").exists()
    assert (first / "exports" / "fit.csv").is_file()

    found = client.post("/api/project/subprojects", json={"path": str(project)}).json()
    assert [(s["number"], s["folder"]) for s in found] == [
        (1, "swatplus_studio_v1"),
        (2, "swatplus_studio_v2"),
    ]

    v1 = client.post("/api/project/open", json={"path": str(project), "subproject": 1})
    assert v1.status_code == 200, v1.text
    assert (v1.json()["subproject"], v1.json()["subprojects"]) == (1, 2)
    # Renamed in v1: v2 takes the name too.
    client.post("/api/project/name", json={"name": "Robit"})
    record = json.loads((second / "project.json").read_text(encoding="utf-8"))
    assert record["name"] == "Robit"

    missing = client.post("/api/project/open", json={"path": str(project), "subproject": 9})
    assert missing.status_code == 422 and "v9" in missing.json()["detail"]


def test_a_folder_opens_the_project_opened_last(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _project(tmp_path)
    client = TestClient(server.create_app(None, backend=MockBackend()))
    client.post("/api/project/open", json={"path": str(project)})
    assert client.post("/api/project/restart", json={}).status_code == 200

    def opened(folder: str, when: str) -> None:
        manifest = project / folder / "project.json"
        record = json.loads(manifest.read_text(encoding="utf-8"))
        manifest.write_text(json.dumps(record | {"last_opened": when}), encoding="utf-8")

    # A new start of the app: no choice made yet in this process.
    monkeypatch.setattr(project_state, "_OPEN_SUBPROJECTS", {})
    opened("swatplus_studio_v1", "2026-12-23T10:00:05")
    opened("swatplus_studio_v2", "2026-12-23T10:00:00")
    assert project_state.project_state_dir(project).name == "swatplus_studio_v1"
    opened("swatplus_studio_v2", "2026-12-23T10:00:05")  # the same second: the newer one
    assert project_state.project_state_dir(project).name == "swatplus_studio_v2"


def test_one_project_in_a_folder_is_swatplus_studio_v1(tmp_path: Path) -> None:
    project = _project(tmp_path)
    client = TestClient(server.create_app(None, backend=MockBackend()))
    meta = client.post("/api/project/open", json={"path": str(project)}).json()
    assert (meta["subproject"], meta["subprojects"]) == (1, 1)
    found = client.post("/api/project/subprojects", json={"path": str(project)}).json()
    assert [s["folder"] for s in found] == ["swatplus_studio_v1"]


def test_restart_needs_an_open_project() -> None:
    client = TestClient(server.create_app(None, backend=MockBackend()))
    assert client.post("/api/project/restart", json={}).status_code == 409
