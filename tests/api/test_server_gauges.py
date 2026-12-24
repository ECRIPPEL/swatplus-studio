"""Tests for the observed-data endpoints: ``/api/gauges`` and ``/api/hydrograph``."""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

import swatplus_studio.api.evaluation_routes as evaluation_routes
import swatplus_studio.api.server as server
from swatplus_studio.cli import app as root_app
from swatplus_studio.metrics import band_factors
from swatplus_studio.observed import (
    GaugeFit,
    GaugeFitReport,
    MetricValue,
    align_series,
)

FIXTURES_DIR = Path(__file__).parent.parent / "fixtures"
MINIMAL = FIXTURES_DIR / "txtinout_minimal"
OBS_DIR = Path(__file__).parent.parent / "observed" / "fixtures" / "hmscal_mini" / "obs"
_ANSI = re.compile(r"\x1b\[[0-9;]*m")


@pytest.fixture
def observed_client() -> TestClient:
    return TestClient(server.create_app(MINIMAL, observed=OBS_DIR))


@pytest.mark.parametrize("path", ["/api/gauges", "/api/hydrograph"])
def test_without_observed_data_the_endpoints_say_how_to_enable_them(path: str) -> None:
    res = TestClient(server.create_app(MINIMAL)).get(path)
    assert res.status_code == 501
    assert "--observed" in res.json()["detail"]


def test_gauges_lists_every_gauge_and_step(observed_client: TestClient) -> None:
    res = observed_client.get("/api/gauges")
    assert res.status_code == 200
    rows = res.json()
    assert [(r["code"], r["timestep"]) for r in rows] == [
        ("11110000", "daily"),
        ("22220000", "daily"),
        ("11110000", "monthly"),
        ("22220000", "monthly"),
    ]
    # The minimal fixture has no channel_sdmorph output: every row says why.
    assert all(r["note"] and r["nse"] is None for r in rows)
    assert set(rows[0]) == {
        "code", "channel", "timestep", "windowStart", "windowEnd",
        "nPairs", "nse", "kge", "pbias", "r2", "note",
        "pFactor", "rFactor", "bandNote",
    }  # fmt: skip
    # The band's factors belong to a calibrated model: none for the last run.
    assert all(r["pFactor"] is None and r["rFactor"] is None for r in rows)


def test_gauges_carry_the_metric_values(
    monkeypatch: pytest.MonkeyPatch, observed_client: TestClient
) -> None:
    fit = GaugeFit(
        code="11110000",
        channel="cha002",
        timestep="daily",
        window=(date(2020, 1, 1), date(2020, 3, 31)),
        n_pairs=89,
        n_dropped=2,
        metrics=tuple(
            MetricValue(metric=name, value=value, rating=None)
            for name, value in (("NSE", 0.7), ("KGE", 0.6), ("PBIAS", -4.0), ("R2", None))
        ),
        note=None,
    )

    def fake(project: Any, gauges: Any, *, timestep: str) -> GaugeFitReport:
        return GaugeFitReport(
            timestep=timestep,  # type: ignore[arg-type]
            simulated_source="channel_sdmorph_day.txt",
            gauges=(fit,) if timestep == "daily" else (),
            problems=(),
        )

    monkeypatch.setattr(evaluation_routes, "project_gauge_fits", fake)
    (row,) = observed_client.get("/api/gauges").json()
    assert row["windowStart"] == "2020-01-01"
    assert (row["nse"], row["kge"], row["pbias"], row["r2"]) == (0.7, 0.6, -4.0, None)
    assert row["nPairs"] == 89


def test_hydrograph_returns_the_paired_flows(
    monkeypatch: pytest.MonkeyPatch, observed_client: TestClient
) -> None:
    days = pd.date_range("2020-01-01", periods=3, freq="D", name="date")
    pairs = align_series(
        pd.Series([1.0, 2.0, 3.0], index=days),
        pd.Series([1.5, 2.5, 2.0], index=days),
        timestep="daily",
    )
    seen: list[tuple[str, str]] = []

    def fake(project: Any, gauge: Any, *, timestep: str) -> Any:
        seen.append((gauge.code, timestep))
        return pairs

    monkeypatch.setattr(evaluation_routes, "project_gauge_pairs", fake)
    res = observed_client.get("/api/hydrograph", params={"gauge": "22220000", "timestep": "daily"})
    assert res.status_code == 200
    assert res.json() == [
        {"date": "2020-01-01", "observed": 1.0, "simulated": 1.5},
        {"date": "2020-01-02", "observed": 2.0, "simulated": 2.5},
        {"date": "2020-01-03", "observed": 3.0, "simulated": 2.0},
    ]
    assert seen == [("22220000", "daily")]
    # Default: the first gauge that pairs, monthly.
    observed_client.get("/api/hydrograph")
    assert seen[-1] == ("11110000", "monthly")


def test_hydrograph_of_a_gauge_outside_the_run_period_is_the_simulated_alone(
    monkeypatch: pytest.MonkeyPatch, observed_client: TestClient
) -> None:
    months = pd.date_range("1980-01-31", periods=2, freq="ME", name="date")
    asked: list[str] = []

    def simulated(project: Any, gauge: Any, *, timestep: str) -> Any:
        asked.append(gauge.code)
        return pd.Series([4.0, float("nan")], index=months).dropna()

    monkeypatch.setattr(evaluation_routes, "project_gauge_pairs", lambda *a, **k: None)
    monkeypatch.setattr(evaluation_routes, "project_gauge_simulated", simulated)
    res = observed_client.get("/api/hydrograph", params={"gauge": "22220000"})
    assert res.status_code == 200
    assert res.json() == [{"date": "1980-01-31", "observed": None, "simulated": 4.0}]
    assert asked == ["22220000"]
    # Without a gauge named, no simulated flow stands in for a pair.
    assert observed_client.get("/api/hydrograph").status_code == 404
    assert asked == ["22220000"]


def test_hydrograph_errors(observed_client: TestClient) -> None:
    assert observed_client.get("/api/hydrograph", params={"gauge": "999"}).status_code == 404
    assert observed_client.get("/api/hydrograph", params={"timestep": "yearly"}).status_code == 422
    # No channel_sdmorph output in the minimal fixture: nothing to pair.
    res = observed_client.get("/api/hydrograph")
    assert res.status_code == 404
    assert "no monthly observed and simulated flow" in res.json()["detail"]


def test_serve_help_lists_observed() -> None:
    result = CliRunner().invoke(root_app, ["serve", "--help"])
    assert result.exit_code == 0
    assert "--observed" in _ANSI.sub("", result.stdout)


def test_a_calibrated_model_scores_its_mean_and_draws_its_band(tmp_path: Path) -> None:
    import json
    import shutil

    from swatplus_studio.observed import check_channels, read_gauge_index
    from swatplus_studio.parser.outputs.series import series_cache_dir
    from swatplus_studio.parser.txtinout import TxtInOutProject

    project = Path(shutil.copytree(MINIMAL, tmp_path / "TxtInOut"))
    obs = Path(shutil.copytree(OBS_DIR, tmp_path / "obs"))
    for name in ("cha002_obs_daily_11110000.csv", "cha002_obs_mon_11110000.csv"):
        (obs / name).rename(obs / name.replace("cha002", "cha001"))
    listing = (obs / "obs_index.csv").read_text(encoding="utf-8")
    listing = listing.replace("TEST,11110000,2,inlet", "TEST,11110000,1,outlet")
    listing = listing.replace("cha002_obs_", "cha001_obs_")
    (obs / "obs_index.csv").write_text(listing, encoding="utf-8")  # on the one channel
    index = read_gauge_index(obs)
    gauge = index.gauges[0]
    channel = check_channels(index.gauges, TxtInOutProject.read(project)).names[gauge.code]
    observed = gauge.read_series("daily").flow.dropna()
    days = observed.index[:30]
    cache = series_cache_dir(project)
    cache.mkdir(parents=True)
    pd.DataFrame(
        {
            "date": days,
            "unit": 1,
            "name": channel,
            "flo_out": observed.loc[days].to_numpy() * 1.1,
            "flo_out_p025": observed.loc[days].to_numpy() * 0.5,
            "flo_out_p975": observed.loc[days].to_numpy() * 2.0,
        }
    ).to_parquet(cache / "channel_sdmorph_day.calibrated-v1.parquet", index=False)
    meta = {"id": "calibrated-v1", "label": "Calibrated model v1 (2 accepted runs)",
            "calibration": "v1", "accepted": 2}  # fmt: skip
    (cache / "calibrated-v1.json").write_text(json.dumps(meta), encoding="utf-8")

    client = TestClient(server.create_app(project, observed=obs))
    sources = client.get("/api/evaluation/sources").json()
    assert [s["label"] for s in sources] == [
        "Last run (Run SWAT+)",
        "Calibrated model v1 (2 accepted runs)",
    ]
    res = client.get(
        "/api/hydrograph",
        params={"gauge": gauge.code, "timestep": "daily", "source": "calibrated-v1"},
    )
    assert res.status_code == 200, res.text
    points = res.json()
    # Every day of the common window: the 30 days of the band, and the day
    # inside it with no observed value (null, not left out).
    calendar = pd.date_range(days[0], days[-1], freq="D")
    assert [p["date"] for p in points] == [d.date().isoformat() for d in calendar]
    gaps = [p for p in points if p["observed"] is None]
    assert len(points) - len(gaps) == 30
    assert all(p["simulated"] is None and p["low"] is None for p in gaps)
    first = points[0]
    assert first["simulated"] == pytest.approx(first["observed"] * 1.1)
    assert first["low"] <= first["observed"] <= first["high"]
    fits = client.get("/api/gauges", params={"source": "calibrated-v1"}).json()
    scored = next(f for f in fits if f["code"] == gauge.code and f["timestep"] == "daily")
    assert scored["nPairs"] == 30 and scored["pbias"] == pytest.approx(-10.0, abs=0.01)
    # The band's factors, computed by the server over the 30 pairs.
    obs = observed.loc[days].to_numpy()
    expected = band_factors(obs, obs * 0.5, obs * 2.0)
    assert scored["pFactor"] == pytest.approx(expected.p_factor)
    assert scored["rFactor"] == pytest.approx(expected.r_factor)
    assert scored["bandNote"] is None
    monthly = next(f for f in fits if f["code"] == gauge.code and f["timestep"] == "monthly")
    assert monthly["pFactor"] is None
    assert monthly["bandNote"] == "the calibrated model has no monthly flow"
    missing = client.get("/api/hydrograph", params={"source": "calibrated-v9"})
    assert missing.status_code == 404


def test_hydrograph_keeps_the_calendar_across_a_gap(
    monkeypatch: pytest.MonkeyPatch, observed_client: TestClient
) -> None:
    # 395 days from 2025-01-01, a constant simulated flow, and no observed
    # value from 2025-03-02 to 2025-03-31: 365 pairs over 395 days.
    days = pd.date_range("2025-01-01", periods=395, freq="D", name="date")
    observed = pd.Series(1.0, index=days)
    observed["2025-03-02":"2025-03-31"] = float("nan")
    pairs = align_series(observed, pd.Series(2.0, index=days), timestep="daily")
    assert pairs.n_pairs == 365

    monkeypatch.setattr(evaluation_routes, "project_gauge_pairs", lambda *a, **k: pairs)
    res = observed_client.get("/api/hydrograph", params={"gauge": "11110000", "timestep": "daily"})
    assert res.status_code == 200
    points = res.json()
    assert len(points) == 395
    assert points[0]["date"] == "2025-01-01" and points[-1]["date"] == "2026-01-30"
    march = [p for p in points if "2025-03-02" <= p["date"] <= "2025-03-31"]
    assert len(march) == 30
    assert all(p["observed"] is None and p["simulated"] == 2.0 for p in march)
    assert "low" not in points[0]  # the last run has no band
    # The last 365 calendar days hold 335 pairs.
    last_year = [p for p in points if p["date"] >= "2025-01-31"]
    assert len(last_year) == 365
    assert sum(p["observed"] is not None for p in last_year) == 335
