"""Tests for observed stations from one long CSV, paired with the channels."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import swatplus_studio.api.server as server
from swatplus_studio.observed import read_gauge_index
from swatplus_studio.observed._csv import ObservedDataError
from swatplus_studio.observed.stations import (
    pair_stations,
    read_pairings,
    read_station_flow,
    write_gauge_index,
    write_pairings,
)
from swatplus_studio.parser.inputs.chandeg_con import ChandegCon, ChandegConRow

FIXTURE = Path(__file__).parents[1] / "fixtures" / "txtinout_minimal"

# cha001 of the minimal fixture: -26.62453, -51.93257, 161781.1328 ha (1617.8 km2).
_HEADER = "station_id,station_name,lat,lon,drainage_area_km2,date,flow_m3s,flow_cfs\n"


def _flow_csv(path: Path, rows: list[tuple[str, str, float, float, str, str, str]]) -> Path:
    lines = [_HEADER] + [
        f'"{code}","{name}",{lat},{lon},{area},{day},{flow},0\n'
        for code, name, lat, lon, area, day, flow in rows
    ]
    path.write_text("".join(lines), encoding="utf-8")
    return path


def _two_stations(tmp_path: Path) -> Path:
    return _flow_csv(
        tmp_path / "flow.csv",
        [
            ("USGS-1", "NEAR CHA001", -26.62, -51.93, "1600.0", "2001-01-01", "10.0"),
            ("USGS-1", "NEAR CHA001", -26.62, -51.93, "1600.0", "2001-01-02", "12.0"),
            ("USGS-1", "NEAR CHA001", -26.62, -51.93, "1600.0", "2001-02-01", ""),
            ("USGS-2", "FAR AWAY", -20.0, -50.0, "100.0", "2001-01-01", "1.0"),
        ],
    )


def _channels(*rows: tuple[int, float, float, float]) -> ChandegCon:
    base = {
        "gis_id": 1, "elev": 0.0, "lcha": 1, "wst": "s", "cst": 0, "ovfl": 0, "rule": 0,
        "out_tot": 0, "connections": (),
    }  # fmt: skip
    return ChandegCon.model_construct(
        source_path=Path("chandeg.con"),
        title="",
        rows=tuple(
            ChandegConRow.model_construct(
                id=i, name=f"cha{i:03d}", area=area, lat=lat, lon=lon, **base
            )
            for i, lat, lon, area in rows
        ),
    )


def test_read_the_stations_and_their_days(tmp_path: Path) -> None:
    flow = read_station_flow(_two_stations(tmp_path))
    near, far = flow.stations
    assert (near.code, near.name, near.area_km2) == ("USGS-1", "NEAR CHA001", 1600.0)
    assert (near.first_date.isoformat(), near.last_date.isoformat(), near.n_days) == (
        "2001-01-01",
        "2001-02-01",
        2,  # the empty flow is a day without a value
    )
    assert far.code == "USGS-2"
    assert len(flow.daily) == 4


def test_a_file_without_a_flow_column_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "bad.csv"
    path.write_text("station_id,date,stage_m\nA,2001-01-01,1.0\n", encoding="utf-8")
    with pytest.raises(ObservedDataError, match="no column for flow"):
        read_station_flow(path)


def test_pairing_by_distance_and_drainage_area() -> None:
    flow_area = 500.0  # km2
    channels = _channels(
        (1, 0.0, 0.0, 300.0 * 100),  # nearest, but 300 km2: outside 25 %
        (2, 0.0, 0.01, 510.0 * 100),  # 1.1 km away, 510 km2: the one
        (3, 0.0, 0.05, 500.0 * 100),  # 5.6 km away: beyond 2 km
    )
    from swatplus_studio.observed.stations import Station

    st = Station(
        code="S", name=None, lat=0.0, lon=0.0, area_km2=flow_area,
        first_date="2001-01-01", last_date="2001-01-02", n_days=2,
    )  # fmt: skip
    (pair,) = pair_stations([st], channels)
    assert (pair.channel_id, pair.status) == (2, "area")
    assert pair.area_ratio == pytest.approx(1.02)
    no_area = st.model_copy(update={"area_km2": None})
    (nearest,) = pair_stations([no_area], channels)
    assert (nearest.channel_id, nearest.status) == (1, "distance")
    (by_hand,) = pair_stations([st], channels, manual={"S": 3})
    assert (by_hand.channel_id, by_hand.status) == (3, "manual")
    far = st.model_copy(update={"lat": 10.0})
    (none,) = pair_stations([far], channels)
    assert (none.channel_id, none.status) == (None, "unmatched")


def test_a_gauge_on_a_large_river_pairs_with_a_farther_channel_of_its_area() -> None:
    from swatplus_studio.observed.stations import Station

    st = Station(
        code="S", name=None, lat=0.0, lon=0.0, area_km2=60000.0,
        first_date="2001-01-01", last_date="2001-01-02", n_days=2,
    )  # fmt: skip
    channels = _channels(
        (1, 0.0, 0.005, 200.0 * 100),  # 0.6 km away, a tributary
        (2, 0.0, 0.075, 61000.0 * 100),  # 8.3 km away, the main river: 1.7 % off
        (3, 0.0, 0.12, 60000.0 * 100),  # 13 km away: beyond 10 km
    )
    (pair,) = pair_stations([st], channels)
    assert (pair.channel_id, pair.status) == (2, "area_far")
    assert pair.distance_km == pytest.approx(8.3, abs=0.1)
    loose = _channels((1, 0.0, 0.075, 70000.0 * 100))  # 17 % off: too loose that far
    (none,) = pair_stations([st], loose)
    assert none.status == "unmatched"


def test_the_paired_stations_read_back_as_a_gauge_index(tmp_path: Path) -> None:
    flow = read_station_flow(_two_stations(tmp_path))
    channels = _channels((1, -26.62453, -51.93257, 161781.1328))
    pairs = pair_stations(flow.stations, channels)
    assert [p.status for p in pairs] == ["area", "unmatched"]
    folder = write_gauge_index(tmp_path / "observed", flow, pairs)
    write_pairings(folder, flow, pairs)
    index = read_gauge_index(folder)
    (gauge,) = index.gauges
    assert (gauge.code, gauge.channel_id) == ("USGS-1", 1)
    daily = gauge.read_series("daily")
    assert daily.n_values == 3 and daily.n_missing == 1  # rows, one without a value
    monthly = gauge.read_series("monthly")
    assert list(monthly.flow.dropna()) == [11.0]  # January mean
    source, stations, saved = read_pairings(folder)  # type: ignore[misc]
    assert source == flow.source_path and len(stations) == 2 and saved == pairs


def test_import_pair_and_edit_through_the_api(tmp_path: Path) -> None:
    project = Path(shutil.copytree(FIXTURE, tmp_path / "TxtInOut"))
    client = TestClient(server.create_app(project))
    assert client.get("/api/observed").json() == {"source": None, "stations": []}
    assert client.get("/api/gauges").status_code == 501  # no observed data yet

    res = client.post("/api/observed/import", json={"path": str(_two_stations(tmp_path))})
    assert res.status_code == 200, res.text
    rows = {r["code"]: r for r in res.json()["stations"]}
    assert rows["USGS-1"]["channelName"] == "cha001" and rows["USGS-1"]["match"] == "area"
    assert rows["USGS-2"]["match"] == "unmatched"
    assert (project / "swatplus_studio_v1" / "observed" / "streamflow" / "obs_index.csv").is_file()
    assert client.get("/api/gauges").status_code != 501  # the stations are attached

    edited = client.post("/api/observed/channel", json={"station": "USGS-2", "channelId": 1})
    assert edited.status_code == 200
    rows = {r["code"]: r for r in edited.json()["stations"]}
    # The hand choice takes cha001; the station it held becomes a duplicate.
    assert rows["USGS-2"]["match"] == "manual" and rows["USGS-2"]["channelId"] == 1
    assert rows["USGS-1"]["match"] == "duplicate" and rows["USGS-1"]["channelId"] is None
    bad = client.post("/api/observed/channel", json={"station": "USGS-2", "channelId": 99})
    assert bad.status_code == 422

    # Opening the project again attaches the imported stations.
    again = TestClient(server.create_app(project))
    assert len(again.get("/api/observed").json()["stations"]) == 2
    assert again.get("/api/gauges").status_code != 501


def test_position_and_left_out_stations_through_the_api(tmp_path: Path) -> None:
    project = Path(shutil.copytree(FIXTURE, tmp_path / "TxtInOut"))
    client = TestClient(server.create_app(project))
    client.post("/api/observed/import", json={"path": str(_two_stations(tmp_path))})
    observed = project / "swatplus_studio_v1" / "observed" / "streamflow"

    res = client.post("/api/observed/station", json={"station": "USGS-1", "position": "inlet"})
    assert res.status_code == 200, res.text
    rows = {r["code"]: r for r in res.json()["stations"]}
    assert (rows["USGS-1"]["position"], rows["USGS-1"]["match"]) == ("inlet", "area")
    (gauge,) = read_gauge_index(observed).gauges
    assert gauge.position == "inlet"  # written as channel_position

    left = client.post("/api/observed/station", json={"station": "USGS-1", "included": False})
    rows = {r["code"]: r for r in left.json()["stations"]}
    assert (rows["USGS-1"]["match"], rows["USGS-1"]["channelId"]) == ("excluded", None)
    assert client.get("/api/observed").status_code == 200  # no gauge left: still served

    back = client.post("/api/observed/station", json={"station": "USGS-1", "included": True})
    rows = {r["code"]: r for r in back.json()["stations"]}
    assert (rows["USGS-1"]["match"], rows["USGS-1"]["position"]) == ("area", "inlet")
    unknown = client.post("/api/observed/station", json={"station": "NOPE", "included": False})
    assert unknown.status_code == 404


def test_a_left_out_station_imported_again_comes_back(tmp_path: Path) -> None:
    """Importing a station says it is wanted: it is no longer left out, and keeps its position."""
    project = Path(shutil.copytree(FIXTURE, tmp_path / "TxtInOut"))
    client = TestClient(server.create_app(project))
    path = str(_two_stations(tmp_path))
    client.post("/api/observed/import", json={"path": path})
    client.post("/api/observed/station", json={"station": "USGS-1", "position": "inlet"})
    for code in ("USGS-1", "USGS-2"):
        client.post("/api/observed/station", json={"station": code, "included": False})

    res = client.post("/api/observed/import", json={"path": path})
    assert res.status_code == 200, res.text
    rows = {r["code"]: r for r in res.json()["stations"]}
    assert (rows["USGS-1"]["match"], rows["USGS-1"]["position"]) == ("area", "inlet")
    assert rows["USGS-2"]["match"] != "excluded"
