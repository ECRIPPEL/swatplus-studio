"""Observed ET by landscape unit on Home, ``GET /api/et`` and the calibration's ET criterion."""

from __future__ import annotations

import json
import shutil
from datetime import date
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

import swatplus_studio.api.server as server
from swatplus_studio.api.calibration_options import standard_values
from swatplus_studio.api.calibration_setup import (
    Period,
    SetupStation,
    StoredSetup,
    build_config,
    setup_issues,
    setup_view,
)
from swatplus_studio.api.et import (
    clear_et,
    et_comparison,
    import_et,
    observed_et_file,
    read_et_import,
)
from swatplus_studio.parser.outputs.basin_wb_aa import COLUMNS as WB
from swatplus_studio.parser.txtinout import TxtInOutProject
from tests.parser._series_files import Obj, rows_for, write_txt

FIXTURE = Path(__file__).parents[1] / "fixtures" / "txtinout_minimal"  # one LSU, LSUID 1


@pytest.fixture
def project_dir(tmp_path: Path) -> Path:
    return Path(shutil.copytree(FIXTURE, tmp_path / "Basin" / "TxtInOut"))


def _observed(path: Path, months: pd.DatetimeIndex, *, et: float = 50.0) -> Path:
    rows = ["lsu,date,modis_et_mm,modis_valid_fraction,openet_et_mm"]
    rows += [f"1,{m:%Y-%m-%d},{et},0.9,{et + 10}" for m in months]
    rows += [f"rtu0099,{m:%Y-%m-%d},70,1.0," for m in months]  # an LSU the project lacks
    rows += ["1,1999-01-01,10,0.2,"]  # seen over too little of the LSU: left out
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return path


def _simulated(folder: Path, months: list[date]) -> None:
    def value(column: str, obj: Obj, step: int) -> float:
        return 40.0 + 2 * (step % 12) if column == "et" else 1.0

    rows = rows_for(months, (Obj(1, 1, "rtu001"),), WB, value=value)
    write_txt(folder / "lsunit_wb_mon.txt", WB, rows, units=["mm"] * (len(WB) - 7))


def test_import_keeps_one_source_for_the_project_lsus(project_dir: Path, tmp_path: Path) -> None:
    months = pd.date_range("2002-01-01", periods=24, freq="MS")
    path = _observed(tmp_path / "et_by_lsu.csv", months)
    record = import_et(project_dir, path, {1: ("rtu001", 165.0)})
    assert (record.source, record.sources) == ("modis", ("modis", "openet"))
    assert (record.lsus, record.project_lsus, record.unmatched) == (1, 1, (99,))
    assert (record.months, record.first_month, record.last_month) == (
        24,
        "2002-01-01",
        "2003-12-01",
    )
    assert read_et_import(project_dir) == record
    kept = pd.read_csv(observed_et_file(project_dir))  # type: ignore[arg-type]
    assert list(kept.columns) == ["lsu", "date", "et_mm"] and set(kept["et_mm"]) == {50.0}

    openet = import_et(project_dir, path, [1], source="openet")
    assert openet.source == "openet" and openet.coverage_column is None
    with pytest.raises(ValueError, match="has no 'gleam' ET; it has modis, openet"):
        import_et(project_dir, path, [1], source="gleam")
    with pytest.raises(ValueError, match=r"none of the 2 LSUs .* is an LSU of this project"):
        import_et(project_dir, path, [5])
    clear_et(project_dir)
    assert read_et_import(project_dir) is None and observed_et_file(project_dir) is None


def test_the_comparison_by_lsu() -> None:
    months = pd.date_range("2001-01-01", periods=24, freq="MS")
    sim = pd.DataFrame({"lsu": 11, "month": months, "et_mm": 60.0})
    sim = pd.concat([sim, pd.DataFrame({"lsu": 12, "month": months, "et_mm": 30.0})])
    obs = pd.DataFrame({"lsu": 11, "month": months[12:], "et_mm": 50.0})
    obs = pd.concat(
        [
            obs,
            pd.DataFrame({"lsu": 12, "month": months[:6] - pd.DateOffset(years=10), "et_mm": 40.0}),
        ]
    )
    view = et_comparison(
        sim, obs, record=None, listed_in_files_out=True, lsus={11: ("rtu0011", 500.0)}
    )
    first, second = view.lsus
    assert (first.lsu, first.name, first.landscape, first.area_km2) == (
        11,
        "rtu0011",
        "floodplain",
        5.0,
    )
    assert (first.paired_months, first.mean_sim, first.mean_obs, first.bias) == (
        12,
        60.0,
        50.0,
        0.2,
    )
    assert first.seasonal_obs is not None and first.seasonal_obs[0] == 50.0
    # LSU 12 has no month in common: each curve over its own months, no bias
    assert (second.landscape, second.paired_months, second.bias) == ("upslope", 0, None)
    assert second.seasonal_obs is not None and second.seasonal_obs[6] is None  # Jan-Jun only
    assert view.median_abs_bias == 0.2
    assert (view.common_first_month, view.common_last_month) == ("2002-01-01", "2002-12-01")
    alone = et_comparison(sim, None, record=None, listed_in_files_out=None, lsus={})
    assert alone.median_abs_bias is None and alone.lsus[0].seasonal_obs is None


def test_et_through_the_api(project_dir: Path, tmp_path: Path) -> None:
    client = TestClient(server.create_app(project_dir))
    res = client.get("/api/et")
    assert res.status_code == 501 and "lsunit_wb monthly" in res.json()["detail"]
    assert client.get("/api/observed/et").json() is None

    _simulated(project_dir, [date(2002, m, 28) for m in range(1, 13)])
    client = TestClient(server.create_app(project_dir))  # a run's outputs: the app is read again
    view = client.get("/api/et").json()
    assert view["observed"] is None and view["medianAbsBias"] is None
    assert (view["simFirstMonth"], view["simLastMonth"]) == ("2002-01-01", "2002-12-01")
    (lsu,) = view["lsus"]
    assert (lsu["lsu"], lsu["name"], lsu["meanObs"]) == (1, "rtu001", None)

    path = _observed(tmp_path / "et.csv", pd.date_range("2002-01-01", periods=24, freq="MS"))
    refused = client.post("/api/observed/et/import", content=json.dumps({"path": str(path)}))
    assert refused.status_code == 415
    bad = client.post("/api/observed/et/import", json={"path": str(tmp_path / "none.csv")})
    assert bad.status_code == 422 and "file not found" in bad.json()["detail"]
    imported = client.post("/api/observed/et/import", json={"path": str(path)})
    assert imported.status_code == 200, imported.text
    assert imported.json()["unmatchedCount"] == 1
    assert client.get("/api/observed/et").json()["source"] == "modis"

    view = client.get("/api/et").json()
    (lsu,) = view["lsus"]
    assert lsu["pairedMonths"] == 12 and lsu["meanObs"] == 50.0
    assert lsu["bias"] == pytest.approx((51.0 - 50.0) / 50.0)  # 40 + 2 * (0..11), mean 51
    assert view["medianAbsBias"] == pytest.approx(0.02)
    series = client.get("/api/et/series", params={"lsus": "1"}).json()["series"]
    points = series[0]["points"]
    assert len(points) == 24 and points[0] == {"date": "2002-01-01", "sim": 40.0, "obs": 50.0}
    assert points[-1]["sim"] is None  # 2003: observed only
    assert client.get("/api/et/series", params={"lsus": "7"}).status_code == 404
    assert client.get("/api/et/series", params={"lsus": "x"}).status_code == 422

    assert client.post("/api/observed/et/clear", json={}).status_code == 200
    assert client.get("/api/observed/et").json() is None


def test_the_calibration_compares_the_imported_et(project_dir: Path, tmp_path: Path) -> None:
    path = _observed(tmp_path / "et.csv", pd.date_range("2002-01-01", periods=24, freq="MS"))
    project = TxtInOutProject.read(project_dir)
    window = Period(start=date(2002, 1, 1), end=date(2002, 12, 31))
    stored = StoredSetup(window=window, criteria={"fit": False, "bfi": False, "et": True})
    view = setup_view(project, project_dir, stored)
    assert view.et is None
    assert "Import the observed ET on Home, or turn ET off." in setup_issues(view)

    import_et(project_dir, path, [1])
    view = setup_view(project, project_dir, stored)
    assert view.et is not None and (view.et.lsus, view.et.source) == (1, "modis")
    assert (view.et.first_date, view.et.last_date) == (date(2002, 1, 1), date(2003, 12, 31))
    assert not any("ET" in issue for issue in setup_issues(view))
    later = Period(start=date(2010, 1, 1), end=date(2010, 12, 31))
    late = setup_view(project, project_dir, stored.model_copy(update={"window": later}))
    assert any("observed ET has no months" in issue for issue in setup_issues(late))

    station = SetupStation(
        code="G1",
        name=None,
        channel_id=1,
        channel_name="cha001",
        position="outlet",
        area_km2=None,
        first_date=date(2002, 1, 1),
        last_date=date(2002, 12, 31),
        subbasin_outlet=True,
        catchment_km2=10.0,
        aquifers=1,
        observed_bfi=None,
        rc=True,
        fit=False,
        bfi=False,
    )
    # The fixture runs 2000-2001; the run must cover 2002 and its warm-up year.
    run = Period(start=date(2001, 1, 1), end=date(2003, 12, 31))
    view = view.model_copy(update={"stations": (station,), "printed": None, "run": run})

    def config(et_on: bool) -> object:
        criteria = view.criteria.model_copy(update={"et": et_on})
        return build_config(
            view.model_copy(update={"criteria": criteria}),
            standard_values(),
            txtinout=project_dir,
            executable=Path("swat.exe"),
            flow_file=tmp_path / "flow.csv",
            et_file=tmp_path / "observed_et.csv",
        )

    assert config(True).observed.et == tmp_path / "observed_et.csv"  # type: ignore[attr-defined]
    assert config(False).observed.et is None  # type: ignore[attr-defined]
