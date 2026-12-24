"""Tests for observed streamflow from a Weather Extractor download folder."""

from __future__ import annotations

import shutil
import sqlite3
import struct
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

import swatplus_studio.api.server as server
from swatplus_studio.observed.weather_extractor import (
    _projection,
    find_downloads,
    read_downloads,
)

FIXTURE = Path(__file__).parents[1] / "fixtures" / "txtinout_minimal"

# EPSG:26916 as Weather Extractor writes it in the geopackage.
_UTM16N = (
    'PROJCS["NAD83 / UTM zone 16N",GEOGCS["NAD83",DATUM["North_American_Datum_1983",'
    'SPHEROID["GRS 1980",6378137,298.257222101,AUTHORITY["EPSG","7019"]],'
    'AUTHORITY["EPSG","6269"]],PRIMEM["Greenwich",0,AUTHORITY["EPSG","8901"]],'
    'UNIT["degree",0.0174532925199433,AUTHORITY["EPSG","9122"]],AUTHORITY["EPSG","4269"]],'
    'PROJECTION["Transverse_Mercator"],PARAMETER["latitude_of_origin",0],'
    'PARAMETER["central_meridian",-87],PARAMETER["scale_factor",0.9996],'
    'PARAMETER["false_easting",500000],PARAMETER["false_northing",0],'
    'UNIT["metre",1,AUTHORITY["EPSG","9001"]],AXIS["Easting",EAST],AXIS["Northing",NORTH],'
    'AUTHORITY["EPSG","26916"]]'
)
_WGS84 = 'GEOGCS["WGS 84",DATUM["WGS_1984",SPHEROID["WGS 84",6378137,298.257223563]]]'

_AVAILABLE = (
    "site_id,site_name,layer,variable,format,parameter_code,statistic,"
    "first_date,last_date,source,selected\n"
)


def _gpkg(
    path: Path,
    srs_id: int,
    definition: str,
    rows: list[tuple[str, str, float | None, float, float]],
) -> None:
    con = sqlite3.connect(path)
    con.executescript(
        """
        create table gpkg_spatial_ref_sys (srs_name text, srs_id integer primary key,
            organization text, organization_coordsys_id integer, definition text,
            description text);
        create table gpkg_geometry_columns (table_name text, column_name text,
            geometry_type_name text, srs_id integer, z integer, m integer);
        create table quantity_stations (fid integer primary key, geom blob, site_id text,
            name text, drain_km2 real);
        """
    )
    con.execute(
        "insert into gpkg_spatial_ref_sys values (?, ?, 'EPSG', ?, ?, '')",
        ("srs", srs_id, srs_id, definition),
    )
    con.execute(
        "insert into gpkg_geometry_columns values ('quantity_stations', 'geom', 'POINT', ?, 0, 0)",
        (srs_id,),
    )
    for site, name, area, x, y in rows:
        # GeoPackage header (magic, version, flags: little endian, no envelope, srs), then WKB.
        blob = b"GP" + bytes([0, 1]) + struct.pack("<i", srs_id) + struct.pack("<BIdd", 1, 1, x, y)
        con.execute(
            "insert into quantity_stations (geom, site_id, name, drain_km2) values (?, ?, ?, ?)",
            (blob, site, name, area),
        )
    con.commit()
    con.close()


def _download(root: Path) -> Path:
    """A download with three stations near the fixture's cha001 (-26.62453, -51.93257)."""
    folder = root / "usgs_water_data"
    (folder / "quantity" / "daily").mkdir(parents=True)
    (folder / "quantity" / "continuous").mkdir(parents=True)
    (folder / "README.txt").write_text(
        "Data accessed: 2026-11-06\nPeriod: 2001-01-01 through 2001-12-31\n", encoding="utf-8"
    )
    (folder / "available_data.csv").write_text(
        _AVAILABLE
        + "USGS-1,DAILY ONE,quantity,streamflow,daily,00060,00003,1990-01-01,2026-01-01,usgs,True\n"
        + "USGS-1,DAILY ONE,quantity,streamflow,continuous,00060,00011,1990-01-01,2026-01-01,usgs,True\n"
        + "USGS-2,CONT TWO,quantity,streamflow,continuous,00060,00011,1990-01-01,2026-01-01,usgs,True\n"
        + "USGS-3,MAX THREE,quantity,streamflow,daily,00060,00001,1990-01-01,2026-01-01,usgs,True\n"
        + "USGS-4,NOT KEPT,quantity,streamflow,daily,00060,00003,1990-01-01,2026-01-01,usgs,False\n"
        + "USGS-1,DAILY ONE,quality,ph,samples,,,1990-01-01,2026-01-01,usgs,True\n",
        encoding="utf-8",
    )
    (folder / "quantity" / "daily" / "usgs_1_daily.csv").write_text(
        "date,streamflow_cfs,streamflow_m3s,streamflow_status,streamflow_qualifier,site_id\n"
        "2001-01-01,353.1,10.0,Approved,,USGS-1\n"
        "2001-01-02,,,,,USGS-1\n"
        "2001-01-03,423.8,12.0,Provisional,,USGS-1\n",
        encoding="utf-8",
    )
    (folder / "quantity" / "daily" / "usgs_3_daily.csv").write_text(
        "date,streamflow_max_cfs,streamflow_max_m3s,streamflow_max_status,"
        "streamflow_max_qualifier,site_id\n2001-01-01,35.3,1.0,Approved,,USGS-3\n",
        encoding="utf-8",
    )
    header = "site_id,datetime_utc,value,unit,value_metric,unit_metric,status,qualifier\n"
    (folder / "quantity" / "continuous" / "usgs_1_streamflow.csv").write_text(
        header + "USGS-1,2001-01-01T12:00:00Z,35.3,cfs,99.0,m3s,Approved,\n", encoding="utf-8"
    )
    # Longitude -51.9: local standard time is UTC-3, so 02:00Z on Jan 2 is Jan 1.
    (folder / "quantity" / "continuous" / "usgs_2_streamflow.csv").write_text(
        header
        + "USGS-2,2001-01-01T12:00:00Z,0,cfs,4.0,m3s,Approved,\n"
        + "USGS-2,2001-01-02T02:00:00Z,0,cfs,6.0,m3s,Approved,\n"
        + "USGS-2,2001-01-02T02:00:00Z,0,cfs,6.0,m3s,Approved,\n"
        + "USGS-2,2001-01-02T12:00:00Z,0,cfs,8.0,m3s,Provisional,\n",
        encoding="utf-8",
    )
    _gpkg(
        folder / "usgs_flow.gpkg",
        4326,
        _WGS84,
        [
            ("USGS-1", "DAILY ONE", 1600.0, -51.93, -26.62),
            ("USGS-2", "CONT TWO", None, -51.931, -26.621),
            ("USGS-3", "MAX THREE", 10.0, -51.0, -26.0),
        ],
    )
    return folder


def test_utm_coordinates_become_longitude_and_latitude() -> None:
    to_lonlat = _projection(_UTM16N, 26916)
    assert to_lonlat is not None
    lon, lat = to_lonlat(429215.14454, 3364070.25431)  # USGS-02378300, Magnolia River
    assert lat == pytest.approx(30.4065866871175, abs=1e-6)
    assert lon == pytest.approx(-87.7369323301925, abs=1e-6)
    assert _projection('PROJCS["x",PROJECTION["Lambert_Conformal_Conic_2SP"]]', 1) is None


def test_the_download_lists_its_flow_datasets(tmp_path: Path) -> None:
    _download(tmp_path)
    (download,) = find_downloads(tmp_path)
    assert (download.accessed, download.period) == ("2026-11-06", "2001-01-01 through 2001-12-31")
    rows = [(d.key, len(d.stations), d.comparable) for d in download.datasets]
    assert rows == [
        ("streamflow:daily:00003", 1, True),  # the unselected USGS-4 is not counted
        ("streamflow:continuous:00011", 2, True),
        ("streamflow:daily:00001", 1, False),
    ]
    assert download.datasets[1].label == "Streamflow (00060), continuous, averaged by day"
    assert find_downloads(tmp_path / "missing") == ()


def test_downloads_are_found_up_to_three_levels_below_the_folder(tmp_path: Path) -> None:
    _download(tmp_path / "results" / "flow")  # results/flow/usgs_water_data: 3 levels
    _download(tmp_path / "a" / "b" / "c")  # a/b/c/usgs_water_data: 4 levels, not searched
    (download,) = find_downloads(tmp_path)
    assert download.path == tmp_path / "results" / "flow" / "usgs_water_data"
    assert [d.path for d in find_downloads(tmp_path / "a")] == [
        tmp_path / "a" / "b" / "c" / "usgs_water_data"
    ]


def test_a_folder_outside_the_project_is_searched_and_remembered(tmp_path: Path) -> None:
    project = Path(shutil.copytree(FIXTURE, tmp_path / "TxtInOut"))
    folder = _download(tmp_path / "downloads" / "uru")
    client = TestClient(server.create_app(project))
    # Pasted from Explorer's "Copy as path", with quotes and a trailing blank.
    found = client.post("/api/observed/find", json={"folder": f'"{tmp_path / "downloads"}" '})
    assert found.status_code == 200, found.text
    assert found.json()["folder"] == str((tmp_path / "downloads").resolve())
    assert [d["path"] for d in found.json()["downloads"]] == [str(folder)]
    assert found.json()["projectFolder"] == str(project / "swatplus_studio_v1" / "observed")
    # A file names its folder.
    by_file = client.post("/api/observed/find", json={"folder": str(folder / "README.txt")})
    assert by_file.json()["folder"] == str(folder.resolve())
    # Next time the dialog opens on the folder searched last.
    assert client.post("/api/observed/find", json={}).json()["folder"] == str(folder.resolve())
    missing = client.post("/api/observed/find", json={"folder": str(tmp_path / "nowhere")})
    assert missing.status_code == 422 and "no folder" in missing.json()["detail"]
    keep = ["streamflow:daily:00003"]
    res = client.post(
        "/api/observed/import", json={"downloads": [{"path": str(folder), "datasets": keep}]}
    )
    assert res.status_code == 200, res.text
    assert [s["code"] for s in res.json()["stations"]] == ["USGS-1"]


def test_the_kept_datasets_give_one_daily_series_per_station(tmp_path: Path) -> None:
    folder = _download(tmp_path)
    flow = read_downloads([(folder, ["streamflow:daily:00003", "streamflow:continuous:00011"])])
    one, two = flow.stations
    # USGS-1 has a daily mean and readings: the daily mean wins.
    assert (one.code, one.series, one.n_days, one.area_km2) == (
        "USGS-1",
        "Streamflow (00060), daily mean",
        2,
        1600.0,
    )
    assert (one.lat, one.lon) == (-26.62, -51.93)
    # USGS-2: readings averaged by local day (UTC-3), the repeated reading once.
    assert two.series == "Streamflow (00060), continuous, averaged by day"
    values = flow.daily[flow.daily["station"] == "USGS-2"].set_index("date")["flow"]
    assert values.to_dict() == {
        pd.Timestamp("2001-01-01"): 5.0,
        pd.Timestamp("2001-01-02"): 8.0,
    }
    only_max = read_downloads([(folder, ["streamflow:daily:00001"])])
    assert [s.code for s in only_max.stations] == ["USGS-3"]
    with pytest.raises(ValueError, match="no dataset"):
        read_downloads([(folder, ["streamflow:daily:00002"])])


def test_find_import_and_edit_through_the_api(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = Path(shutil.copytree(FIXTURE, tmp_path / "TxtInOut"))
    client = TestClient(server.create_app(project))
    observed = project / "swatplus_studio_v1" / "observed"
    assert observed.is_dir()  # made on opening, for the user to put the download in
    found = client.post("/api/observed/find", json={}).json()
    assert found == {"folder": str(observed), "projectFolder": str(observed), "downloads": []}

    folder = _download(observed)
    (download,) = client.post("/api/observed/find", json={}).json()["downloads"]
    assert download["name"] == "usgs_water_data"
    assert [d["stations"] for d in download["datasets"]] == [1, 2, 1]

    keep = ["streamflow:daily:00003", "streamflow:continuous:00011"]
    res = client.post(
        "/api/observed/import", json={"downloads": [{"path": str(folder), "datasets": keep}]}
    )
    assert res.status_code == 200, res.text
    rows = {r["code"]: r for r in res.json()["stations"]}
    assert rows["USGS-1"]["match"] == "area" and rows["USGS-1"]["channelName"] == "cha001"
    assert rows["USGS-2"]["match"] == "duplicate"  # cha001 went to USGS-1
    assert rows["USGS-2"]["series"] == "Streamflow (00060), continuous, averaged by day"
    assert client.get("/api/gauges").status_code != 501

    # A hand pairing is written again from the kept flows, without the download.
    shutil.rmtree(folder)
    edited = client.post("/api/observed/channel", json={"station": "USGS-2", "channelId": 1})
    assert edited.status_code == 200, edited.text
    rows = {r["code"]: r for r in edited.json()["stations"]}
    assert rows["USGS-2"]["match"] == "manual" and rows["USGS-1"]["match"] == "duplicate"

    bad = client.post(
        "/api/observed/import", json={"downloads": [{"path": str(folder), "datasets": keep}]}
    )
    assert bad.status_code == 422

    opened: list[Path] = []
    monkeypatch.setattr(server, "_reveal", opened.append)
    assert client.post("/api/observed/reveal", json={}).json() == {"folder": str(observed)}
    assert opened == [observed]


def test_an_api_key_given_in_the_app_is_kept_and_used(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from swatplus_ai.llm import credentials
    from swatplus_ai.llm.tokens import MemoryTokenStore

    store = MemoryTokenStore()
    monkeypatch.setattr(credentials, "default_store", lambda: store)
    project = Path(shutil.copytree(FIXTURE, tmp_path / "TxtInOut"))
    client = TestClient(server.create_app(project))
    assert client.get("/api/assistant").json()["connected"] is False

    res = client.post(
        "/api/assistant/key", json={"provider": "anthropic", "key": "sk-ant-test-key"}
    )
    assert res.status_code == 200, res.text
    assert res.json()["provider"] == "anthropic"
    assert store.get("anthropic_api_key") == "sk-ant-test-key"
    # The open project's routes use it too.
    assert client.get("/api/assistant").json() == res.json()

    removed = client.post("/api/assistant/key", json={"provider": "anthropic", "key": None})
    assert removed.json()["connected"] is False
    assert store.get("anthropic_api_key") is None
    assert (
        client.post("/api/assistant/key", json={"provider": "other", "key": "x" * 20}).status_code
        == 422
    )


# --- ANA HidroWeb downloads ------------------------------------------------------------------

_HIDROWEB_INDEX = (
    "site_id,code,name,station_type,latitude,longitude,altitude_m,drainage_km2,river,"
    "municipality,state,sub_basin,operator,responsible,operating,discharge_days,"
    "stage_days,precipitation_days,first_date,last_date\n"
    "ANA-100,100,PASSO PERTO,Discharge,-26.66,-51.93,600,1650,RIO A,X,SC,71,ANA,ANA,yes,9,0,0,"
    "1/1/2001,1/10/2001\n"
    "ANA-200,200,LONGE,Discharge,-20.0,-45.0,600,1600,RIO B,Y,MG,40,ANA,ANA,yes,10,0,0,"
    "1/1/2001,1/10/2001\n"
    "ANA-300,300,CHUVA,Precitpitation,-26.6,-51.9,600,,,X,SC,71,ANA,ANA,yes,0,0,10,"
    "1/1/2001,1/10/2001\n"
)


def _hidroweb(root: Path) -> Path:
    """An ANA HidroWeb download: a gauge about 4 km from cha001, one far away, a rain gauge."""
    folder = root / "hidroweb_data"
    (folder / "daily").mkdir(parents=True)
    (folder / "README.txt").write_text(
        "HidroWeb data (ANA) retrieved with Weather Extractor\n"
        "Data accessed: 2026-11-11\nPeriod: 2001-01-01 through 2001-01-10\n",
        encoding="utf-8",
    )
    (folder / "available_data.csv").write_text(
        "site_id,code,site_name,station_type,variable,first_date,last_date,selected\n"
        "ANA-100,100,NEAR,Streamflow station,discharge,2001-01-01,,True\n"
        "ANA-200,200,FAR,Streamflow station,discharge,2001-01-01,,True\n"
        "ANA-300,300,RAIN,Rain gauge,precipitation,2001-01-01,,True\n",
        encoding="utf-8",
    )
    (folder / "hidroweb_index.csv").write_text(_HIDROWEB_INDEX, encoding="utf-8")
    days = pd.date_range("2001-01-01", periods=10, freq="D").strftime("%Y-%m-%d")
    flows = [10.0, 11.0, -99, 12.0, 13.0, 14.0, 15.0, 16.0, 17.0, 18.0]
    pd.DataFrame({"date": days, "discharge_m3s": flows}).to_csv(
        folder / "daily" / "ana_100_discharge.csv", index=False
    )
    pd.DataFrame({"date": days, "discharge_m3s": 5.0}).to_csv(
        folder / "daily" / "ana_200_discharge.csv", index=False
    )
    pd.DataFrame({"date": days, "precipitation_mm": 1.0}).to_csv(
        folder / "daily" / "ana_300_precipitation.csv", index=False
    )
    return folder


def test_an_ana_download_lists_its_daily_discharge(tmp_path: Path) -> None:
    folder = _hidroweb(tmp_path)
    (download,) = find_downloads(tmp_path)
    assert download.path == folder and download.source == "ana"
    assert (download.accessed, download.period) == ("2026-11-11", "2001-01-01 through 2001-01-10")
    (dataset,) = download.datasets  # the rain gauge is not streamflow
    assert dataset.key == "discharge:daily:mean" and dataset.comparable
    assert dataset.label == "Discharge (ANA HidroWeb), daily"
    assert dataset.stations == ("ANA-100", "ANA-200")


def test_an_ana_download_reads_the_stations_near_the_basin(tmp_path: Path) -> None:
    folder = _hidroweb(tmp_path)
    choice: list[tuple[Path, list[str]]] = [(folder, ["discharge:daily:mean"])]
    both = read_downloads(choice)
    assert [s.code for s in both.stations] == ["ANA-100", "ANA-200"]
    near = both.stations[0]
    assert (near.name, near.lat, near.lon, near.area_km2) == ("PASSO PERTO", -26.66, -51.93, 1650.0)
    assert near.n_days == 9  # -99 is a day without a value
    flow = both.daily[both.daily["station"] == "ANA-100"]["flow"]
    assert flow.min() == 10.0 and len(flow) == 9
    only = read_downloads(choice, keep=lambda lat, lon: lat is None or lat < -25)
    assert [s.code for s in only.stations] == ["ANA-100"]


def test_an_ana_download_is_found_and_imported_through_the_api(tmp_path: Path) -> None:
    project = Path(shutil.copytree(FIXTURE, tmp_path / "TxtInOut"))
    folder = _hidroweb(tmp_path / "downloads")
    client = TestClient(server.create_app(project))
    found = client.post("/api/observed/find", json={"folder": str(tmp_path / "downloads")})
    (download,) = found.json()["downloads"]
    assert download["source"] == "ana"
    assert [(d["stations"], d["near"]) for d in download["datasets"]] == [(2, 1)]
    res = client.post(
        "/api/observed/import",
        json={"downloads": [{"path": str(folder), "datasets": ["discharge:daily:mean"]}]},
    )
    assert res.status_code == 200, res.text
    (station,) = res.json()["stations"]  # the far one is not read
    assert station["code"] == "ANA-100" and station["channelName"] == "cha001"
    assert station["match"] == "area_far"  # 4 km from cha001's centroid, 2 % off its area


def test_a_usgs_daily_value_of_minus_99_is_no_value(tmp_path: Path) -> None:
    """The Weather Extractor marks a day without a value with -99: it is not a flow."""
    from swatplus_studio.observed.weather_extractor import FlowDataset, _read_daily

    file = tmp_path / "USGS-1_daily.csv"
    file.write_text(
        "date,streamflow_m3s\n2020-01-01,-99.0000\n2020-01-02,4.2\n2020-01-03,-0.5\n",
        encoding="utf-8",
    )
    dataset = FlowDataset(
        key="streamflow:daily:00003",
        variable="streamflow",
        format="daily",
        statistic="00003",
        label="Streamflow (00060), daily mean",
        stations=("USGS-1",),
        comparable=True,
    )
    series = _read_daily(file, dataset)
    assert series is not None
    assert [d.date().isoformat() for d in series.index] == ["2020-01-02"]
    assert series.tolist() == [4.2]
