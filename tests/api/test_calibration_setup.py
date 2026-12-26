"""The calibration set up on the Calibration screen, and its blocks run one at a time."""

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
from swatplus_studio.api.calibration_job import CalibrationJob
from swatplus_studio.api.calibration_options import (
    CalibrationOptions,
    MethodValues,
    Tolerances,
    standard_values,
    write_options,
)
from swatplus_studio.api.calibration_setup import (
    CalibrationSetupView,
    Period,
    ScaleSetup,
    SetupCriteria,
    SetupParameter,
    SetupStation,
    build_config,
    build_iterations,
    keep_started,
    plan_view,
)
from swatplus_studio.api.models import CalibrationViewVM
from swatplus_studio.observed.stations import Pairing, Station, StationFlow, write_gauge_index
from swatplus_studio.project_state import project_streamflow_dir
from tests.calibration.project import FAKE, write_setup

JSON = {"content-type": "application/json"}


def _station(code: str, channel: int, **roles: bool) -> SetupStation:
    return SetupStation(
        code=code,
        name=None,
        channel_id=channel,
        channel_name=f"cha{channel:03d}",
        position="outlet",
        area_km2=None,
        first_date=date(2001, 1, 1),
        last_date=date(2001, 12, 31),
        subbasin_outlet=True,
        catchment_km2=10.0,
        aquifers=1,
        observed_bfi=None,
        rc=roles.get("rc", False),
        fit=roles.get("fit", False),
        bfi=roles.get("bfi", False),
    )


def _parameter(name: str, low: float, high: float, **extra: Any) -> SetupParameter:
    return SetupParameter(
        key=extra.pop("key", name),
        name=name,
        obj_type="hru",
        change=extra.pop("change", "absval"),
        min=low,
        max=high,
        abs_min=low,
        abs_max=high,
        **extra,
    )


def _view(**changes: Any) -> CalibrationSetupView:
    view = CalibrationSetupView(
        stations=(_station("A", 33, rc=True, fit=True), _station("B", 73, bfi=True)),
        criteria=SetupCriteria(),
        et=None,
        window=Period(start=date(2001, 1, 1), end=date(2001, 12, 31)),
        scales={
            "annual": ScaleSetup(
                own=(_parameter("cn2", -25, 25, change="pctchg"), _parameter("esco", 0.1, 0.9))
            ),
            "monthly": ScaleSetup(own=(_parameter("canmx", 0, 10),), dropped=("esco", "gone")),
            "daily": ScaleSetup(
                own=(_parameter("surlag", 1, 24), _parameter("ovn", 0, 1, active=False))
            ),
        },
    )
    return view.model_copy(update=changes)


def test_the_setup_becomes_three_iterations_with_the_settings_values(tmp_path: Path) -> None:
    method = standard_values()
    config = build_config(
        _view(),
        method,
        txtinout=tmp_path,
        executable=tmp_path / "swat.exe",
        flow_file=tmp_path / "f.csv",
    )
    assert [i.name for i in config.iterations] == ["iteration1", "iteration2", "iteration3"]
    assert [i.step for i in config.iterations] == ["annual", "monthly", "daily"]
    assert [p.key for p in config.parameters] == ["cn2", "esco"]
    monthly, daily = config.iterations[1], config.iterations[2]
    assert [p.key for p in monthly.add_parameters] == ["canmx"]
    assert monthly.drop == ("esco",)  # a key no scale before carries is left out
    assert [p.key for p in daily.add_parameters] == ["surlag"]  # unticked ones are not tested
    assert (monthly.nse_min, monthly.kge_min) == (0.7, 0.7)
    assert config.iterations[0].nse_min is None  # no fit at the annual scale
    assert config.iterations[0].morris is not None
    assert config.iterations[0].morris.trajectories == method.trajectories
    assert (config.gauges.rc, config.gauges.fit, config.gauges.bfi) == ((33,), (33,), (73,))
    assert config.narrowing is not None and config.narrowing["Low importance"] == (0.25, 0.75)

    without = _view(criteria=SetupCriteria(fit=False, bfi=False))
    config = build_config(
        without, method, txtinout=tmp_path, executable=tmp_path / "x", flow_file=tmp_path / "f"
    )
    assert config.iterations[1].nse_min is None and config.gauges.bfi == ()


def test_an_incomplete_setup_is_refused_with_what_to_change(tmp_path: Path) -> None:
    view = _view(stations=(_station("A", 33),))
    with pytest.raises(ValueError, match="water volume"):
        build_config(
            view, standard_values(), txtinout=tmp_path, executable=tmp_path, flow_file=tmp_path
        )


def test_the_plan_has_six_waiting_blocks() -> None:
    plan = plan_view(_view(), standard_values())
    assert [b.id for b in plan.blocks] == [
        "iteration1/morris", "iteration1/runs", "iteration2/morris",
        "iteration2/runs", "iteration3/morris", "iteration3/runs",
    ]  # fmt: skip
    assert {b.status for b in plan.blocks} == {"waiting"}
    assert [p.key for p in plan.blocks[2].parameters] == ["cn2", "canmx"]  # esco dropped
    assert [p.range_from for p in plan.blocks[2].parameters] == ["previous", "initial"]
    CalibrationViewVM.model_validate(plan.model_dump(by_alias=True))


def test_the_steps_that_ran_keep_what_they_used(tmp_path: Path) -> None:
    method = standard_values()
    args = {"txtinout": tmp_path, "executable": tmp_path / "x", "flow_file": tmp_path / "f"}
    stored = build_config(_view(), method, **args)
    more = method.model_copy(update={"runs": 99, "trajectories": 7, "sampling": "random"})
    changed = _view(
        scales={**_view().scales, "monthly": ScaleSetup(own=(_parameter("perco", 0, 1),))}
    )
    new = build_iterations(changed, more)

    kept = keep_started(stored, new, {"iteration1/morris", "iteration1/runs", "iteration2/morris"})
    assert kept.iterations[0] == stored.iterations[0]  # its runs ran: whole
    monthly = kept.iterations[1]
    assert monthly.morris == stored.iterations[1].morris  # screened: same parameters
    assert [p.key for p in monthly.add_parameters] == ["canmx"]
    assert monthly.runs == 99  # its runs did not run yet: Settings now
    assert kept.iterations[2].runs == 99 and kept.iterations[2].morris is not None
    assert kept.iterations[2].morris.trajectories == 7
    assert kept.sampling == stored.sampling  # top-level settings stay once a step ran


# --- through the server -------------------------------------------------------------------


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
    values = standard_values().model_copy(
        update={
            "runs": 12,
            "trajectories": 2,
            "tolerances": Tolerances(rc=500, bfi=500, et=500),
        }
    )
    write_options(
        txtinout,
        CalibrationOptions(standard=False, values=MethodValues.model_validate(values.model_dump())),
    )
    command = (sys.executable, str(FAKE))
    monkeypatch.setattr(run_routes, "_calibration_executable", lambda _: command)
    return txtinout


def _wait(client: TestClient) -> dict[str, Any]:
    for _ in range(600):
        job: dict[str, Any] = client.get("/api/calibration/job").json()
        if job["state"] != "running":
            return job
        time.sleep(0.1)
    raise AssertionError("the block did not end")


def test_the_setup_comes_from_the_project_and_is_saved(project: Path) -> None:
    client = TestClient(server.create_app(project))
    setup = client.get("/api/calibration/setup").json()
    [station] = setup["stations"]
    assert (station["code"], station["channelId"], station["position"]) == ("G1", 1, "outlet")
    assert (station["rc"], station["fit"]) == (True, True)  # the only station does everything
    assert setup["window"] == {"start": "2001-01-01", "end": "2001-12-31"}  # after the warm-up
    annual = [p["key"] for p in setup["scales"]["annual"]["own"]]
    assert annual == ["cn2", "esco", "alpha_bf"]  # the standard set this cal_parms.cal has
    assert setup["scales"]["daily"]["own"] == []
    names = [p["name"] for p in client.get("/api/calibration/parameters").json()]
    assert names == ["cn2", "esco", "alpha"]

    setup["stations"][0]["fit"] = False
    setup["criteria"]["bfi"] = False
    setup["scales"]["annual"]["own"] = setup["scales"]["annual"]["own"][:2]
    saved = client.post("/api/calibration/setup", json=setup, headers=JSON).json()
    assert saved["stations"][0]["fit"] is False and saved["criteria"]["bfi"] is False
    again = TestClient(server.create_app(project)).get("/api/calibration/setup").json()
    assert [p["key"] for p in again["scales"]["annual"]["own"]] == ["cn2", "esco"]

    plan = client.get("/api/calibration").json()  # nothing started: the plan
    assert plan["folder"] == "not started" and len(plan["blocks"]) == 6
    assert plan["blocks"][1]["settings"]["runs"] == 12  # Settings' values


def test_a_start_runs_the_blocks_in_order_to_the_last(project: Path) -> None:
    client = TestClient(server.create_app(project))
    setup = client.get("/api/calibration/setup").json()
    setup["criteria"]["fit"] = False
    setup["scales"]["annual"]["own"] = setup["scales"]["annual"]["own"][:2]  # cn2, esco
    client.post("/api/calibration/setup", json=setup, headers=JSON)

    assert setup["printed"] == {"start": "2001-01-01", "end": "2001-12-31"}
    # The calibration's warm-up is the Run screen's until changed: 1 year here.
    assert (setup["warmupYears"], setup["run"]) == (1, {"start": "2000-01-01", "end": "2001-12-31"})
    outside = setup | {"window": {"start": "2000-01-01", "end": "2001-12-31"}}
    client.post("/api/calibration/setup", json=outside, headers=JSON)
    refused = client.post(
        "/api/calibration/start", json={"block": "iteration1/morris"}, headers=JSON
    )
    assert (
        refused.status_code == 422 and "inside the Run screen's period" in refused.json()["detail"]
    )
    client.post("/api/calibration/setup", json=setup, headers=JSON)

    early = client.post("/api/calibration/start", json={"block": "iteration1/runs"}, headers=JSON)
    assert early.status_code == 422 and "block 1" in early.json()["detail"]

    started = client.post(
        "/api/calibration/start", json={"block": "iteration1/morris"}, headers=JSON
    )
    assert started.status_code == 202
    # Block 1 started: every block runs after it, with the setup of the start.
    job = _wait(client)
    assert (job["state"], job["block"]) == ("done", "iteration3/runs")
    view = client.get("/api/calibration").json()
    assert view["folder"] == "v1"
    assert [b["status"] for b in view["blocks"]] == ["finished"] * 6
    assert all(b["accepted"] >= 2 for b in view["blocks"] if b["id"].endswith("/runs"))
    v1 = project / "swatplus_studio_v1" / "runs" / "calibration" / "v1"
    assert (v1 / "final_ranges.csv").is_file()  # post-processed after the last block
    # Every run simulated the period compared and its warm-up year before it.
    stored = json.loads((v1 / "calibration.json").read_text(encoding="utf-8"))
    assert stored["simulation"] == {"first_year": 2000, "last_year": 2001, "warmup_years": 1}
    record = json.loads(
        (project / "swatplus_studio_v1" / "project.json").read_text(encoding="utf-8")
    )
    kept = [b["block"] for b in record["calibrations"][-1]["blocks"]]
    assert kept == [b["id"] for b in view["blocks"]]  # each block kept as it ended

    again = client.post("/api/calibration/start", json={"block": "iteration1/morris"}, headers=JSON)
    assert again.status_code == 422 and "finished already" in again.json()["detail"]
    assert (
        project / "swatplus_studio_v1" / "runs" / "calibration" / "v1" / "observed_flow.csv"
    ).is_file()

    # A new calibration: the plan again, then a new folder; the first one stays.
    plan = client.post("/api/calibration/new", headers=JSON).json()
    assert plan["folder"] == "not started"
    assert client.get("/api/calibration").json()["folder"] == "not started"
    client.post("/api/calibration/start", json={"block": "iteration1/morris"}, headers=JSON)
    assert client.get("/api/calibration").json()["folder"] == "v2"  # shown at once
    assert _wait(client)["state"] == "done"
    view = client.get("/api/calibration").json()
    assert [b["status"] for b in view["blocks"]] == ["finished"] * 6
    assert (
        project
        / "swatplus_studio_v1"
        / "runs"
        / "calibration"
        / "v1"
        / "iteration1"
        / "runs"
        / "scores.csv"
    ).is_file()

    # Reset all: both calibrations go, with their calibrated models; the setup stays.
    state = project / "swatplus_studio_v1"
    cache = state / "app" / "cache"
    models = list(cache.rglob("calibrated-v*.json"))
    assert {p.stem for p in models} == {"calibrated-v1", "calibrated-v2"}
    validation = state / "runs" / "validation" / "v1"
    validation.mkdir(parents=True)
    (validation / "scores.csv").write_text("run_id\n1\n", encoding="utf-8")
    before = client.get("/api/calibration/setup").json()
    assert client.post("/api/calibration/reset-all").status_code == 415  # JSON only
    plan = client.post("/api/calibration/reset-all", headers=JSON).json()
    assert plan["folder"] == "not started" and len(plan["blocks"]) == 6
    assert not any((state / "runs" / "calibration").iterdir())
    assert not validation.exists()
    assert not list(cache.rglob("*calibrated-v*"))
    assert client.get("/api/calibration/setup").json() == before
    record = json.loads((state / "project.json").read_text(encoding="utf-8"))
    reset = [c for c in record["calibrations"] if c.get("deleted")]
    assert {c["id"] for c in reset} == {"v1", "v2"}
    assert all(
        c["blocks"][-1] == c["blocks"][-1] | {"block": "all", "status": "reset"} for c in reset
    )
    # The next start begins from block 1 in a folder of its own again.
    client.post("/api/calibration/start", json={"block": "iteration1/morris"}, headers=JSON)
    assert _wait(client)["state"] == "done"
    assert client.get("/api/calibration").json()["folder"] == "v1"


def test_reset_all_waits_for_the_block_running(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing is deleted while a block runs: the user stops it first."""
    client = TestClient(server.create_app(project))
    monkeypatch.setattr(CalibrationJob, "running", lambda self: True)
    refused = client.post("/api/calibration/reset-all", headers=JSON)
    assert refused.status_code == 409 and "stop it" in refused.json()["detail"]


def test_a_later_scale_to_fix_refuses_the_start_of_block_1(project: Path) -> None:
    """The blocks run with the setup of the start: a scale still to come is checked at once."""
    client = TestClient(server.create_app(project))
    setup = client.get("/api/calibration/setup").json()
    setup["criteria"]["fit"] = False
    # The monthly scale leaves out every parameter it carries from the annual one.
    annual = [p["key"] for p in setup["scales"]["annual"]["own"] if p["active"]]
    setup["scales"]["monthly"] = {"own": [], "dropped": annual}
    client.post("/api/calibration/setup", json=setup, headers=JSON)
    refused = client.post(
        "/api/calibration/start", json={"block": "iteration1/morris"}, headers=JSON
    )
    assert refused.status_code == 422
    assert refused.json()["detail"] == "block 3: monthly: switch on at least one parameter."
    assert client.get("/api/calibration/job").json()["state"] == "idle"


def test_a_stopped_block_shows_stopped_and_resumes(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = TestClient(server.create_app(project))
    slow = (sys.executable, "-c", "import time; time.sleep(30)")
    monkeypatch.setattr(run_routes, "_calibration_executable", lambda _: slow)
    client.post("/api/calibration/start", json={"block": "iteration1/morris"}, headers=JSON)
    assert (
        client.post(
            "/api/calibration/start", json={"block": "iteration1/morris"}, headers=JSON
        ).status_code
        == 409
    )
    opened = client.post("/api/project/open", json={"path": str(project)}, headers=JSON)
    assert opened.status_code == 409  # no other project while a block runs
    for _ in range(100):  # until the runs are on their way
        blocks = client.get("/api/calibration").json()["blocks"]
        if blocks[0]["status"] == "running":
            break
        time.sleep(0.1)
    assert client.post("/api/calibration/stop", headers=JSON).json()["state"] == "running"
    job = _wait(client)
    assert job["state"] == "stopped", job
    assert client.get("/api/calibration").json()["blocks"][0]["status"] == "stopped"

    # A stopped block can start again from nothing, with the settings as they are now.
    waiting = client.post("/api/calibration/reset", json={"block": "iteration1/runs"}, headers=JSON)
    assert waiting.status_code == 409, "a block that has not run has nothing to reset"
    reset = client.post("/api/calibration/reset", json={"block": "iteration1/morris"}, headers=JSON)
    assert reset.status_code == 200, reset.text
    assert reset.json()["blocks"][0]["status"] == "waiting"
    folder = project / "swatplus_studio_v1" / "runs" / "calibration" / "v1"
    assert not (folder / "iteration1" / "morris").exists()
    assert (folder / "calibration.json").is_file(), "the calibration itself stays"
    record = json.loads(
        (project / "swatplus_studio_v1" / "project.json").read_text(encoding="utf-8")
    )
    blocks = record["calibrations"][-1]["blocks"]
    assert blocks[-1]["status"] == "reset" and blocks[-1]["block"] == "iteration1/morris"


def test_each_station_says_its_drainage_area_and_aquifers(project: Path) -> None:
    client = TestClient(server.create_app(project))
    (station,) = client.get("/api/calibration/setup").json()["stations"]
    assert station["catchmentKm2"] > 0
    assert station["aquifers"] >= 1, "the minimal project's floodplain aquifer drains to channel 1"
