"""Tests for the Validation screen's routes (``/api/validation``)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

import swatplus_studio.api.server as server

MINIMAL = Path(__file__).parents[1] / "fixtures" / "txtinout_minimal"


def _body(
    model: str = "last", start: str = "2000-01-01", end: str = "2001-12-31"
) -> dict[str, object]:
    return {
        "model": model,
        "period": {"start": start, "end": end, "warmupYears": 1},
        "outputs": [],
        "options": {
            "csvout": False,
            "cropYld": False,
            "mgtout": False,
            "hydcon": False,
            "fdcout": False,
        },
    }


def test_the_setup_lists_the_last_run_and_the_run_screen_choices() -> None:
    res = TestClient(server.create_app(MINIMAL)).get("/api/validation")
    assert res.status_code == 200
    body = res.json()
    [last] = body["setup"]["models"]
    assert last["id"] == "last" and last["label"] == "Last run (Run SWAT+)" and last["runs"] == 1
    assert set(last["proposed"]) == {"start", "end", "warmupYears"}
    assert body["setup"]["outputs"] and "cropYld" in body["setup"]["options"]
    assert body["setup"]["executable"] is None
    assert body["job"]["state"] == "idle"


def test_a_start_needs_the_swatplus_program() -> None:
    client = TestClient(server.create_app(MINIMAL))
    res = client.post("/api/validation/start", json=_body())
    assert res.status_code == 422
    assert "Choose the SWAT+ program on the Run screen first." in res.json()["detail"]


def test_a_start_refuses_an_unknown_model_and_an_overlap(tmp_path: Path) -> None:
    exe = tmp_path / "swatplus.exe"
    exe.write_bytes(b"")
    from swatplus_studio.runner.project_run import remember_executable

    remember_executable(MINIMAL, exe)
    client = TestClient(server.create_app(MINIMAL))
    unknown = client.post("/api/validation/start", json=_body(model="calibrated-v7"))
    assert unknown.status_code == 422 and "no model 'calibrated-v7'" in unknown.json()["detail"]
    window = client.get("/api/validation").json()["setup"]["models"][0]["window"]
    before = f"{int(window['start'][:4]) - 1}-01-01"  # its warm-up, then its own years
    overlap = client.post("/api/validation/start", json=_body(start=before, end=window["end"]))
    assert overlap.status_code == 422
    assert overlap.json()["detail"].startswith("Validation can't overlap the last run's period")


def test_the_job_is_idle_and_stops_quietly() -> None:
    client = TestClient(server.create_app(MINIMAL))
    assert client.get("/api/validation/job").json()["state"] == "idle"
    assert client.post("/api/validation/stop", json={}).json()["state"] == "idle"
