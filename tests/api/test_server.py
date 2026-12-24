"""Tests for :mod:`swatplus_studio.api.server`.

The server is a thin translator: parse the project once, run the setup
rules once, expose adapters via three endpoints, and return 501 for
everything the UI calls but the backend can't answer yet. These tests
pin all three shapes.

Fixture note: :class:`TestClient` uses httpx under the hood and is
synchronous, so the ``async`` 501 handlers are exercised via the same
path the real uvicorn loop would use — no ``pytest.mark.asyncio``
needed.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from swatplus_studio import __version__
from swatplus_studio.api.server import ProjectLoadError, allowed_hosts_for, create_app

FIXTURES_DIR = Path(__file__).parent.parent / "fixtures"
MINIMAL = FIXTURES_DIR / "txtinout_minimal"


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(MINIMAL))


def test_project_endpoint_returns_camel_case_meta(client: TestClient) -> None:
    res = client.get("/api/project")
    assert res.status_code == 200
    data = res.json()
    # Every camelCase key declared in schemas.ts's ProjectMeta must be
    # present — a snake_case leak would silently break the UI.
    for key in (
        "name",
        "path",
        "simulationStart",
        "simulationEnd",
        "warmupYears",
        "hrus",
        "channels",
        "weatherStations",
        "modelVersion",
        "outfallChannel",
        "climate",
        "areaKm2",
        "readyToRun",
        "outletLat",
        "outletLon",
        "biome",
    ):
        assert key in data, f"missing {key} in /api/project response"
    # No snake_case on the wire.
    assert "warmup_years" not in data
    assert "ready_to_run" not in data
    assert data["name"] == MINIMAL.name


def test_findings_endpoint_returns_list_of_camel_case_findings(client: TestClient) -> None:
    res = client.get("/api/findings")
    assert res.status_code == 200
    payload = res.json()
    assert isinstance(payload, list)
    if payload:
        finding = payload[0]
        assert "ruleId" in finding
        assert "rule_ref" not in finding
        assert finding["severity"] in {"info", "warning", "error"}


def test_landuse_endpoint_returns_list_of_slices(client: TestClient) -> None:
    res = client.get("/api/landuse")
    assert res.status_code == 200
    payload = res.json()
    assert isinstance(payload, list)
    for slice_ in payload:
        assert "className" in slice_
        assert "areaKm2" in slice_
        # Minimal fixture may round to zero, but the key shape must hold.
        assert isinstance(slice_["pct"], (int, float))


@pytest.mark.parametrize(
    "path",
    [
        "/api/iterations",
        "/api/cal-parameters",
        "/api/activity",
    ],
)
def test_unimplemented_endpoints_return_501_with_detail(client: TestClient, path: str) -> None:
    res = client.get(path)
    assert res.status_code == 501
    body = res.json()
    assert "detail" in body
    assert path in body["detail"]
    assert "not implemented" in body["detail"]


def test_app_version_matches_package_version() -> None:
    # The OpenAPI document must advertise the installed package version,
    # not a literal that drifts from pyproject.toml.
    assert create_app(MINIMAL).version == __version__


def test_ready_to_run_is_false_when_setup_has_errors() -> None:
    """Smoke: if a setup rule raises an error-severity finding on the
    minimal fixture, the ``readyToRun`` flag must reflect that.

    The minimal fixture might produce zero errors (that's fine — the rule
    set evolves). The contract we pin here is the formula: ``readyToRun``
    is ``True`` iff no error-severity findings came out of the setup stage.
    """
    with TestClient(create_app(MINIMAL)) as client:
        project = client.get("/api/project").json()
        findings = client.get("/api/findings").json()
    has_error = any(f["severity"] == "error" for f in findings)
    assert project["readyToRun"] is (not has_error)


def test_without_static_dir_only_the_api_is_served() -> None:
    with TestClient(create_app(MINIMAL)) as client:
        assert client.get("/api/project").status_code == 200
        # No UI bundle mounted, so no index.html materialises at /.
        assert client.get("/").status_code == 404


def test_missing_static_dir_is_rejected(tmp_path: Path) -> None:
    # A typo in the bundle path used to be skipped silently, leaving the
    # UI at / returning 404 with no hint why.
    missing = tmp_path / "dist-does-not-exist"
    with pytest.raises(NotADirectoryError, match="dist-does-not-exist"):
        create_app(MINIMAL, static_dir=missing, allow_no_token=True)


def test_static_dir_mount_serves_index_when_present(tmp_path: Path) -> None:
    static = tmp_path / "dist"
    static.mkdir()
    (static / "index.html").write_text("<html><body>UI</body></html>", encoding="utf-8")
    with TestClient(create_app(MINIMAL, static_dir=static, allow_no_token=True)) as client:
        res = client.get("/")
        assert res.status_code == 200
        assert "<body>UI</body>" in res.text


def test_per_app_cache_parses_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """Hitting /api/project, /api/findings, /api/landuse on the same app
    should trigger exactly one :meth:`TxtInOutProject.read` call: the
    project is parsed once in ``create_app``. A regression here would
    mean every UI navigation re-parses ~60 input files.
    """
    import swatplus_studio.api.server as server_module
    from swatplus_studio.parser.txtinout import TxtInOutProject

    call_count = {"n": 0}
    original = TxtInOutProject.read

    def _counting_read(path: Path, **kwargs: Any) -> TxtInOutProject:
        call_count["n"] += 1
        return original(path, **kwargs)

    monkeypatch.setattr(server_module.TxtInOutProject, "read", staticmethod(_counting_read))

    with TestClient(create_app(MINIMAL)) as client:
        client.get("/api/project")
        client.get("/api/findings")
        client.get("/api/landuse")

    assert call_count["n"] == 1


@pytest.fixture
def rev60_project(tmp_path: Path) -> Path:
    """Copy of the minimal fixture whose ``file.cio`` declares SWAT+ rev.60."""
    project = tmp_path / "txtinout"
    shutil.copytree(MINIMAL, project)
    cio = project / "file.cio"
    body = cio.read_text(encoding="utf-8").split("\n", 1)[1]
    cio.write_text(
        "file.cio: written by SWAT+ editor v2.1.3 on 2022-11-10 for SWAT+ rev.60.5.4\n" + body,
        encoding="utf-8",
    )
    return project


def test_unloadable_project_fails_at_create_app(rev60_project: Path) -> None:
    # The version gate used to fire inside every request (HTTP 500, and a
    # fresh parse each time since lru_cache does not cache exceptions).
    with pytest.raises(ProjectLoadError) as excinfo:
        create_app(rev60_project)
    message = str(excinfo.value)
    assert str(rev60_project) in message
    assert "rev.60.5.4" in message


def test_project_load_error_parses_only_once(
    rev60_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import swatplus_studio.api.server as server_module
    from swatplus_studio.parser.txtinout import TxtInOutProject

    calls = {"n": 0}
    original = TxtInOutProject.read

    def _counting_read(path: Path, **kwargs: Any) -> TxtInOutProject:
        calls["n"] += 1
        return original(path, **kwargs)

    monkeypatch.setattr(server_module.TxtInOutProject, "read", staticmethod(_counting_read))
    with pytest.raises(ProjectLoadError):
        create_app(rev60_project)
    assert calls["n"] == 1


@pytest.mark.parametrize(
    ("bind", "expected"),
    [
        ("127.0.0.1", ["127.0.0.1", "localhost"]),
        ("localhost", ["127.0.0.1", "localhost"]),
        ("LOCALHOST", ["127.0.0.1", "localhost"]),
        ("127.0.0.2", ["127.0.0.1", "localhost", "127.0.0.2"]),
        ("::1", ["127.0.0.1", "localhost"]),
        ("[::1]", ["127.0.0.1", "localhost"]),
        ("0.0.0.0", None),
        ("192.168.1.20", None),
        ("my-workstation.lan", None),
    ],
)
def test_allowed_hosts_for_bind_address(bind: str, expected: list[str] | None) -> None:
    assert allowed_hosts_for(bind) == expected


@pytest.mark.parametrize("host", ["127.0.0.1:8765", "localhost:8765", "localhost:5173"])
def test_loopback_host_header_is_accepted(host: str) -> None:
    app = create_app(MINIMAL, allowed_hosts=allowed_hosts_for("127.0.0.1"))
    with TestClient(app) as client:
        res = client.get("/api/project", headers={"host": host})
    assert res.status_code == 200


@pytest.mark.parametrize("host", ["attacker.example:8765", "attacker.example", "127.0.0.1.nip.io"])
def test_foreign_host_header_is_rejected(host: str) -> None:
    # DNS rebinding: a page on attacker.example re-resolves its name to
    # 127.0.0.1, so the browser sends the attacker's name as Host.
    app = create_app(MINIMAL, allowed_hosts=allowed_hosts_for("127.0.0.1"))
    with TestClient(app) as client:
        res = client.get("/api/project", headers={"host": host})
    assert res.status_code == 400


def test_no_host_check_without_allowed_hosts() -> None:
    with TestClient(create_app(MINIMAL)) as client:
        res = client.get("/api/project", headers={"host": "anything.example"})
    assert res.status_code == 200


def test_static_ui_serves_client_routes(tmp_path: Path) -> None:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>ui</html>", encoding="utf-8")
    (dist / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")
    client = TestClient(create_app(MINIMAL, static_dir=dist, allow_no_token=True))
    for route in ("/", "/evaluation", "/setup"):
        res = client.get(route)
        assert res.status_code == 200, route
        assert res.text == "<html>ui</html>"
    assert client.get("/assets/app.js").text == "console.log(1)"
    assert client.get("/assets/missing.js").status_code == 404
    assert client.get("/api/nope").status_code == 404
