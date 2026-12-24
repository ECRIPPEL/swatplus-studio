"""One station's Date,Flow CSV, daily or monthly, imported on a channel chosen by hand."""

from __future__ import annotations

import csv
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import swatplus_studio.api.server as server
from swatplus_studio.observed import read_gauge_index
from swatplus_studio.observed._csv import ObservedDataError
from swatplus_studio.observed.stations import peek_flow_csv, read_flow_series, read_saved_flow

FIXTURE = Path(__file__).parents[1] / "fixtures" / "txtinout_minimal"


def _csv(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def test_a_monthly_series_as_the_robit_example_writes_it(tmp_path: Path) -> None:
    # The Robit example dataset of SWAT+: "year/month", flow in m3/s.
    path = _csv(
        tmp_path / "observedFlow.csv",
        "Date,Flow\r\n1993/1,0.0216\r\n1993/2,-99\r\n1993/3,0.0056\r\n",
    )
    assert peek_flow_csv(path) == {
        "kind": "series",
        "columns": ["Date", "Flow"],
        "rows": 3,
        "first": "1993-01-01",
        "last": "1993-03-01",
        "timestep": "monthly",
    }
    flow = read_flow_series(path, timestep="monthly")
    (station,) = flow.stations
    assert (station.code, station.n_days, flow.timestep) == ("observedFlow", 2, "monthly")
    assert [d.date().isoformat() for d in flow.daily["date"]] == [
        "1993-01-31",
        "1993-02-28",
        "1993-03-31",
    ], "monthly values are dated at the month's end"
    assert flow.daily["flow"].isna().tolist() == [False, True, False], "-99 is missing"


def test_daily_dates_year_first_or_day_first(tmp_path: Path) -> None:
    iso = _csv(tmp_path / "iso.csv", "date,flow\n2001-01-01,1.5\n2001-01-02,2.5\n")
    assert peek_flow_csv(iso)["timestep"] == "daily"
    assert read_flow_series(iso, timestep="daily").daily["flow"].tolist() == [1.5, 2.5]
    brazil = _csv(tmp_path / "br.csv", "Data,Vazao\n31/01/2001,3.0\n01/02/2001,4.0\n")
    flow = read_flow_series(brazil, timestep="daily")
    assert [d.date().isoformat() for d in flow.daily["date"]] == ["2001-01-31", "2001-02-01"]


def test_the_kind_of_file_is_told_apart(tmp_path: Path) -> None:
    long = _csv(tmp_path / "long.csv", "station_id,date,flow_m3s\nA,2001-01-01,1\n")
    assert peek_flow_csv(long)["kind"] == "stations"
    three = _csv(tmp_path / "three.csv", "a,b,c\n1,2,3\n")
    with pytest.raises(ObservedDataError, match="Date and Flow"):
        peek_flow_csv(three)


def test_a_month_given_twice_says_to_check_the_time_step(tmp_path: Path) -> None:
    daily = _csv(tmp_path / "daily.csv", "Date,Flow\n2001-01-01,1\n2001-01-02,2\n")
    with pytest.raises(ObservedDataError, match="given twice: is the time step right"):
        read_flow_series(daily, timestep="monthly")


def test_a_monthly_series_through_the_api(tmp_path: Path) -> None:
    project = Path(shutil.copytree(FIXTURE, tmp_path / "TxtInOut"))
    path = _csv(tmp_path / "observedFlow.csv", "Date,Flow\n2000/1,1.0\n2000/2,2.0\n2000/3,3.0\n")
    client = TestClient(server.create_app(project))

    peek = client.post("/api/observed/peek", json={"path": str(path)})
    assert peek.status_code == 200, peek.text
    seen = peek.json()
    assert (seen["kind"], seen["timestep"], seen["rows"]) == ("series", "monthly", 3)
    assert seen["channels"][0] == {"id": 1, "name": "cha001", "areaKm2": 1617.8}

    no_channel = client.post(
        "/api/observed/import", json={"path": str(path), "timestep": "monthly"}
    )
    assert no_channel.status_code == 422 and "channel" in no_channel.json()["detail"]

    res = client.post(
        "/api/observed/import", json={"path": str(path), "timestep": "monthly", "channelId": 1}
    )
    assert res.status_code == 200, res.text
    (row,) = res.json()["stations"]
    assert (row["code"], row["channelId"], row["match"]) == ("observedFlow", 1, "manual")
    folder = project / "swatplus_studio_v1" / "observed" / "streamflow"
    with (folder / "obs_index.csv").open(encoding="utf-8") as fh:
        (entry,) = list(csv.DictReader(fh))
    assert entry["obs_file_daily"] == "" and entry["obs_file_monthly"].startswith("cha001_obs_mon_")
    assert not list(folder.glob("cha*_obs_daily_*.csv")), "a monthly series has no daily file"
    (gauge,) = read_gauge_index(folder / "obs_index.csv").gauges
    assert gauge.daily_file is None
    assert gauge.read_series("monthly").flow.dropna().tolist() == [1.0, 2.0, 3.0]
    assert client.get("/api/gauges").status_code != 501, "the station is attached"

    # Changed by hand later, it is written again from what was kept: still monthly.
    saved = read_saved_flow(folder)
    assert saved is not None and saved.is_monthly(saved.stations[0])
    moved = client.post(
        "/api/observed/station", json={"station": "observedFlow", "position": "middle"}
    )
    assert moved.status_code == 200, moved.text
    assert not list(folder.glob("cha*_obs_daily_*.csv"))


def test_a_second_csv_adds_its_station_and_keeps_the_first(tmp_path: Path) -> None:
    """An import adds to the stations there: the first CSV stays, with the choices made for it."""
    project = Path(shutil.copytree(FIXTURE, tmp_path / "TxtInOut"))
    first = _csv(tmp_path / "upper.csv", "Date,Flow\n2000/1,1.0\n2000/2,2.0\n")
    second = _csv(tmp_path / "lower.csv", "Date,Flow\n2000-01-01,5.0\n2000-01-02,6.0\n")
    client = TestClient(server.create_app(project))
    ask = {"path": str(first), "timestep": "monthly", "channelId": 1}
    assert client.post("/api/observed/import", json=ask).status_code == 200
    # Left out by the user, then a second station imported.
    off = client.post("/api/observed/station", json={"station": "upper", "included": False})
    assert off.status_code == 200, off.text
    ask = {"path": str(second), "timestep": "daily", "channelId": 1}
    res = client.post("/api/observed/import", json=ask)
    assert res.status_code == 200, res.text
    rows = {r["code"]: r for r in res.json()["stations"]}
    assert set(rows) == {"upper", "lower"}
    assert rows["upper"]["match"] == "excluded"  # still left out
    assert (rows["lower"]["channelId"], rows["lower"]["match"]) == (1, "manual")
    # Each keeps its own step: the monthly one has no daily file, the daily one has.
    folder = project / "swatplus_studio_v1" / "observed" / "streamflow"
    saved = read_saved_flow(folder)
    assert saved is not None
    steps = {s.code: saved.is_monthly(s) for s in saved.stations}
    assert steps == {"upper": True, "lower": False}
    (gauge,) = read_gauge_index(folder / "obs_index.csv").gauges  # the one kept
    assert gauge.code == "lower" and gauge.daily_file is not None

    # The first one imported again on a channel picked for it: read anew, once, and back in.
    again = _csv(first, "Date,Flow\n2000/1,1.5\n2000/2,2.5\n2000/3,3.5\n")
    res = client.post(
        "/api/observed/import", json={"path": str(again), "timestep": "monthly", "channelId": 1}
    )
    assert res.status_code == 200, res.text
    codes = [r["code"] for r in res.json()["stations"]]
    assert sorted(codes) == ["lower", "upper"]
    saved = read_saved_flow(folder)
    assert saved is not None
    upper = saved.daily[saved.daily["station"] == "upper"]["flow"].tolist()
    assert upper == [1.5, 2.5, 3.5]
