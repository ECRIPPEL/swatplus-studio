"""The Sensitivity Analysis screen: its setup, a Morris screening run through the server, its result."""

from __future__ import annotations

import json
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
from fastapi.testclient import TestClient

import swatplus_studio.api.run_routes as run_routes
import swatplus_studio.api.server as server
from swatplus_studio.observed.stations import Pairing, Station, StationFlow, write_gauge_index
from swatplus_studio.project_state import project_streamflow_dir
from tests.calibration.project import FAKE, write_setup

JSON = {"content-type": "application/json"}


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The minimal fixture with one observed station on channel 1 and the fake SWAT+."""
    txtinout = write_setup(tmp_path).parent / "TxtInOut"
    flow = pd.read_csv(tmp_path / "flow.csv", parse_dates=["date"])
    daily = pd.DataFrame({"station": "G1", "date": flow["date"], "flow": flow["flow"]})
    station = Station(
        code="G1", name="Test gauge", lat=None, lon=None, area_km2=12.0,
        first_date=date(2001, 1, 1), last_date=date(2001, 12, 31), n_days=365,
    )  # fmt: skip
    pair = Pairing(
        station="G1", channel_id=1, channel_name=None, distance_km=None, area_ratio=None,
        status="manual",
    )  # fmt: skip
    source = StationFlow(source_path=tmp_path / "flow.csv", stations=(station,), daily=daily)
    write_gauge_index(project_streamflow_dir(txtinout), source, [pair])
    command = (sys.executable, str(FAKE))
    monkeypatch.setattr(run_routes, "_calibration_executable", lambda _: command)
    return txtinout


def _wait(client: TestClient) -> dict[str, Any]:
    for _ in range(600):
        view: dict[str, Any] = client.get("/api/sensitivity").json()
        if view["job"]["state"] != "running":
            return view
        time.sleep(0.1)
    raise AssertionError("the analysis did not end")


def test_the_screen_starts_with_the_standard_parameters_and_the_gauges(project: Path) -> None:
    view = TestClient(server.create_app(project)).get("/api/sensitivity").json()
    keys = [p["key"] for p in view["setup"]["parameters"]]
    assert keys == ["cn2", "esco", "alpha_bf"]  # the standard ten this cal_parms.cal has
    assert view["standard"] == view["setup"]["parameters"]
    assert (view["setup"]["trajectories"], view["setup"]["delta"]) == (15, 0.2)
    assert view["gauges"] == [{"channelId": 1, "code": "G1", "observed": True}]
    assert view["job"]["state"] == "idle" and view["result"] is None


def test_an_analysis_runs_saves_its_setup_and_shows_its_result(project: Path) -> None:
    client = TestClient(server.create_app(project))
    setup = client.get("/api/sensitivity").json()["setup"]
    setup["trajectories"] = 3
    setup["parameters"] = setup["parameters"][:2]  # cn2, esco
    started = client.post("/api/sensitivity/start", json=setup, headers=JSON)
    assert started.status_code == 202
    assert started.json()["job"]["total"] == 3 * 3
    view = _wait(client)
    assert view["job"]["state"] == "done", view["job"]["error"]
    assert view["job"]["done"] == 9
    result = view["result"]
    assert result["folder"].endswith("swatplus_studio_v1/runs/sensitivity/v1")
    assert (result["runs"], result["ok"], result["trajectories"]) == (9, 9, 3)
    assert result["parameters"] == ["cn2", "esco"]
    ids = [r["id"] for r in result["responses"]]
    assert ids[:2] == ["basin.wateryld", "basin.et"]
    assert "cha001.nse_daily" in ids
    gauge = next(r for r in result["responses"] if r["id"] == "cha001.q_mean")
    assert gauge["groupLabel"] == "Gauge G1 (cha001)"
    top = next(
        i
        for i in result["indices"]
        if i["response"] == "basin.wateryld" and i["parameter"] == "cn2"
    )
    assert top["muStar"] > 0 and top["group"] is not None
    folder = Path(result["folder"])
    for name in ("parameters.csv", "design.csv", "runs.csv", "effects.csv", "morris.csv"):
        assert (folder / name).is_file(), name
    assert (folder / "observed_flow.csv").is_file()

    again = TestClient(server.create_app(project)).get("/api/sensitivity").json()
    assert [p["key"] for p in again["setup"]["parameters"]] == ["cn2", "esco"]  # kept
    assert again["setup"]["trajectories"] == 3

    # The project's record keeps the analysis and what it gave.
    record = project / "swatplus_studio_v1" / "project.json"
    for _ in range(100):  # kept just after the job says it is done
        kept = json.loads(record.read_text(encoding="utf-8")).get("sensitivity_analyses")
        if kept:
            break
        time.sleep(0.05)
    (analysis,) = kept
    assert (analysis["id"], analysis["folder"]) == ("v1", "runs/sensitivity/v1")
    assert (analysis["status"], analysis["runs"], analysis["parameters"]) == (
        "done",
        9,
        ["cn2", "esco"],
    )
    responses = {r["response"]: r["ranking"] for r in analysis["results"]["responses"]}
    gauge = next(r for label, r in responses.items() if label.startswith("Gauge G1"))
    assert {i["parameter"] for i in gauge} <= {"cn2", "esco"}
    mu = [i["mu_star"] for i in gauge]
    assert mu == sorted(mu, reverse=True), "from the most to the least influential"


def test_refuses_parameters_the_project_cannot_change(project: Path) -> None:
    client = TestClient(server.create_app(project))
    setup = client.get("/api/sensitivity").json()["setup"]
    setup["parameters"][0] |= {"key": "nope", "name": "nope"}
    refused = client.post("/api/sensitivity/start", json=setup, headers=JSON)
    assert refused.status_code == 422 and "nope" in refused.json()["detail"]


def test_one_job_at_a_time_and_stop(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client = TestClient(server.create_app(project))
    slow = (sys.executable, "-c", "import time; time.sleep(30)")
    monkeypatch.setattr(run_routes, "_calibration_executable", lambda _: slow)
    setup = client.get("/api/sensitivity").json()["setup"] | {"trajectories": 2}
    assert client.post("/api/sensitivity/start", json=setup, headers=JSON).status_code == 202
    assert client.post("/api/sensitivity/start", json=setup, headers=JSON).status_code == 409
    run = client.post("/api/calibration/start", json={"block": "iteration1/morris"}, headers=JSON)
    assert run.status_code == 409 and "sensitivity" in run.json()["detail"]
    client.post("/api/sensitivity/stop", headers=JSON)
    assert _wait(client)["job"]["state"] == "stopped"
