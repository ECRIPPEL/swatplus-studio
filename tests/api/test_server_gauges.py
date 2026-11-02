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

import swatplus_ai.api.server as server
from swatplus_ai.cli import app as root_app
from swatplus_ai.observed import (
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
    }  # fmt: skip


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

    monkeypatch.setattr(server, "project_gauge_fits", fake)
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

    monkeypatch.setattr(server, "project_gauge_pairs", fake)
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
