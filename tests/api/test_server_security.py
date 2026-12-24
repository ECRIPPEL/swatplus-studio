"""The local API's guards: the session key, no API pages, no key in errors, no GET that writes."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from swatplus_studio.api import server

FIXTURE = Path(__file__).parents[1] / "fixtures" / "txtinout_minimal"
_KEY = "a-session-key-for-the-tests"


def _app(tmp_path: Path, **kwargs: object) -> TestClient:
    project = Path(shutil.copytree(FIXTURE, tmp_path / "TxtInOut"))
    static = tmp_path / "ui"
    static.mkdir()
    (static / "index.html").write_text("<html>the ui</html>", encoding="utf-8")
    kwargs.setdefault("allow_no_token", "session_token" not in kwargs)
    app = server.create_app(project, static_dir=static, **kwargs)  # type: ignore[arg-type]
    return TestClient(app, base_url="http://127.0.0.1")


def test_the_api_needs_the_session_key(tmp_path: Path) -> None:
    client = _app(tmp_path, session_token=_KEY)
    assert client.get("/api/project").status_code == 403
    assert client.get("/api/project", headers={"X-SWATplus-Token": "wrong"}).status_code == 403
    assert client.get("/api/project", headers={"X-SWATplus-Token": _KEY}).status_code == 200
    # The project app's routes, behind the server's, too.
    assert client.get("/api/findings").status_code == 403
    assert client.post("/api/run", json={}).status_code == 403


def test_the_ui_files_load_without_the_key(tmp_path: Path) -> None:
    client = _app(tmp_path, session_token=_KEY)
    page = client.get("/")
    assert page.status_code == 200
    assert _KEY not in page.text, "the key is in the window's address, never in the page"


def test_no_api_pages_are_served(tmp_path: Path) -> None:
    project = Path(shutil.copytree(FIXTURE, tmp_path / "TxtInOut"))
    client = TestClient(server.create_app(project), base_url="http://127.0.0.1")
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404, path


def test_a_refused_key_is_not_repeated_in_the_error(tmp_path: Path) -> None:
    client = _app(tmp_path)
    secret = "sk-ant-" + "x" * 600
    answer = client.post("/api/assistant/key", json={"provider": "anthropic", "key": secret})
    assert answer.status_code == 422
    assert "xxxxxxxx" not in answer.text


def test_the_observed_search_is_not_a_get(tmp_path: Path) -> None:
    # It remembers the folder searched: a GET could be sent by any web page.
    client = _app(tmp_path)
    folder = tmp_path / "somewhere"
    folder.mkdir()
    sent = client.get("/api/observed/find", params={"folder": str(folder)})
    assert sent.status_code >= 400 and "downloads" not in sent.text
    form = client.post("/api/observed/find", content=f'{{"folder": "{folder.as_posix()}"}}')
    assert form.status_code == 415
    assert not list((tmp_path / "TxtInOut").rglob("last_search.json")), "nothing remembered"


def test_the_ui_is_sent_with_a_content_security_policy(tmp_path: Path) -> None:
    client = _app(tmp_path, session_token=_KEY)
    page = client.get("/")
    policy = page.headers["content-security-policy"]
    # Scripts and connections from the app only; no plugins, frames or other pages.
    for rule in (
        "default-src 'self'",
        "script-src 'self'",
        "connect-src 'self'",
        "object-src 'none'",
        "frame-src 'none'",
        "frame-ancestors 'none'",
        "base-uri 'none'",
    ):
        assert rule in policy
    assert "unsafe-eval" not in policy
    assert page.headers["x-content-type-options"] == "nosniff"
    assert page.headers["referrer-policy"] == "no-referrer"
    api = client.get("/api/assistant", headers={server.SESSION_HEADER: _KEY})
    assert "content-security-policy" in api.headers


def test_the_ui_is_never_served_without_the_session_key_by_mistake(tmp_path: Path) -> None:
    project = Path(shutil.copytree(FIXTURE, tmp_path / "TxtInOut"))
    static = tmp_path / "ui"
    static.mkdir()
    with pytest.raises(ValueError, match="session key"):
        server.create_app(project, static_dir=static)
    # A test that wants no key says so.
    server.create_app(project, static_dir=static, allow_no_token=True)
