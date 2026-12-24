"""Tests for opening projects while the server runs (``/api/project/open``, ``/pick``)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import swatplus_studio.api.server as server
from swatplus_studio.api.models import ProjectMeta
from swatplus_studio.llm.backends.mock import MockBackend

FIXTURE = Path(__file__).parents[1] / "fixtures" / "txtinout_minimal"


def _copy(tmp_path: Path, name: str) -> Path:
    """A TxtInOut copy laid out as a SWAT+ Editor project ``<name>``."""
    return Path(shutil.copytree(FIXTURE, tmp_path / name / "Scenarios" / "Default" / "TxtInOut"))


def test_no_project_open_answers_409(tmp_path: Path) -> None:
    client = TestClient(server.create_app(None, backend=MockBackend()))
    res = client.get("/api/project")
    assert res.status_code == 409
    assert "needs an open project" in res.json()["detail"]
    assert client.get("/api/findings").status_code == 409
    # The assistant card still says what answers it.
    info = client.get("/api/assistant").json()
    assert info["connected"] is True and info["provider"] == "mock"


def test_open_a_project_then_another(tmp_path: Path) -> None:
    first, second = _copy(tmp_path, "first"), _copy(tmp_path, "second")
    opened: list[Path] = []
    client = TestClient(server.create_app(None, on_project_open=opened.append))

    editor_root = first.parents[2]
    res = client.post("/api/project/open", json={"path": str(editor_root)})
    assert res.status_code == 200
    meta = ProjectMeta.model_validate(res.json())
    assert Path(meta.path) == first  # an Editor project folder opens its TxtInOut
    assert client.get("/api/project").json()["path"] == meta.path
    assert client.get("/api/findings").status_code == 200

    res = client.post("/api/project/open", json={"path": str(second)})
    assert res.status_code == 200
    assert Path(client.get("/api/project").json()["path"]) == second
    assert opened == [editor_root, second]


def test_a_folder_that_cannot_be_opened_keeps_the_open_project(tmp_path: Path) -> None:
    project = _copy(tmp_path, "ok")
    client = TestClient(server.create_app(project))
    empty = tmp_path / "empty"
    empty.mkdir()
    res = client.post("/api/project/open", json={"path": str(empty)})
    assert res.status_code == 422
    assert res.json()["detail"]
    assert Path(client.get("/api/project").json()["path"]) == project

    (project / "file.cio").write_text("not a file.cio\n", encoding="utf-8")
    broken = client.post("/api/project/open", json={"path": str(project)})
    assert broken.status_code == 422
    assert "cannot load the SWAT+ project" in broken.json()["detail"]


def test_open_and_pick_need_a_json_body(tmp_path: Path) -> None:
    client = TestClient(server.create_app(None))
    assert client.post("/api/project/open", content="path=x").status_code == 415
    assert client.post("/api/project/pick", content="").status_code == 415


def test_pick_answers_the_folder_chosen_or_null(monkeypatch: pytest.MonkeyPatch) -> None:
    client = TestClient(server.create_app(None))
    monkeypatch.setattr(server, "_ask_folder", lambda: "C:/SWAT/URU")
    assert client.post("/api/project/pick", json={}).json() == {"path": "C:/SWAT/URU"}
    monkeypatch.setattr(server, "_ask_folder", lambda: None)
    assert client.post("/api/project/pick", json={}).json() == {"path": None}


def test_the_ui_is_served_with_no_project_open(tmp_path: Path) -> None:
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html>ui</html>", encoding="utf-8")
    client = TestClient(server.create_app(None, static_dir=dist, allow_no_token=True))
    assert client.get("/").text == "<html>ui</html>"
    assert client.get("/evaluation").text == "<html>ui</html>"


def test_the_soils_route_answers_slices(tmp_path: Path) -> None:
    client = TestClient(server.create_app(_copy(tmp_path, "soils")))
    res = client.get("/api/soils")
    assert res.status_code == 200
    rows = res.json()
    assert rows and {"className", "name", "pct", "areaKm2"} <= set(rows[0])


def test_the_open_project_is_named_by_the_user(tmp_path: Path) -> None:
    project = Path(shutil.copytree(_FIXTURE_FOR_NAME, tmp_path / "Basin" / "TxtInOut"))
    client = TestClient(server.create_app(project))
    meta = client.get("/api/project").json()
    assert (meta["name"], meta["named"]) == ("Basin", False)  # not "TxtInOut"
    named = client.post("/api/project/name", json={"name": "Rio Uruguai"})
    assert named.status_code == 200, named.text
    assert (named.json()["name"], named.json()["named"]) == ("Rio Uruguai", True)
    assert client.get("/api/project").json()["name"] == "Rio Uruguai"
    again = TestClient(server.create_app(project)).get("/api/project").json()
    assert (again["name"], again["named"]) == ("Rio Uruguai", True)  # kept in project.json
    bad = client.post("/api/project/name", json={"name": "  "})
    assert bad.status_code == 422
    refused = client.post("/api/project/name", content='{"name": "x"}')
    assert refused.status_code == 415  # JSON only


_FIXTURE_FOR_NAME = Path(__file__).parents[1] / "fixtures" / "txtinout_minimal"
