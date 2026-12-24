"""Streamflow at gauges end to end: the real API on a synthetic project.

The gauge rows (``/api/gauges``) and the plot (``/api/hydrograph``) of a
calibrated model must describe the same window: the pairs a row counts are
the plot's points with both values, the monthly points are month ends, and
the band's factors are those of the plotted pairs. Also checks that the
mock UI's fixture (``ui/src/mock/evaluation.json``) is what
``scripts/mock_evaluation.py`` writes from the app's own code.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

import swatplus_studio.api.server as server
from swatplus_studio.metrics import band_factors
from swatplus_studio.observed import check_channels, read_gauge_index
from swatplus_studio.observed.evaluate import monthly_means
from swatplus_studio.parser.outputs.series import series_cache_dir
from swatplus_studio.parser.txtinout import TxtInOutProject

FIXTURES_DIR = Path(__file__).parent.parent / "fixtures"
MINIMAL = FIXTURES_DIR / "txtinout_minimal"
REPO_ROOT = Path(__file__).parent.parent.parent
CODE = "SYN00001"


@pytest.fixture
def synthetic(tmp_path: Path) -> tuple[TestClient, pd.Series]:
    """A copy of the minimal project, one synthetic gauge with a gap, a calibrated model."""
    project = Path(shutil.copytree(MINIMAL, tmp_path / "TxtInOut"))
    obs = tmp_path / "obs"
    obs.mkdir()
    days = pd.date_range("2024-01-01", "2024-06-30", freq="D", name="Date")  # a leap year
    observed = pd.Series(range(1, len(days) + 1), index=days, dtype=float, name="Flow")
    observed["2024-03-05":"2024-03-20"] = float("nan")
    observed.to_csv(obs / f"cha001_obs_daily_{CODE}.csv", date_format="%Y-%m-%d")
    monthly_means(observed.to_frame())["Flow"].to_csv(
        obs / f"cha001_obs_mon_{CODE}.csv", date_format="%Y-%m-%d"
    )
    (obs / "obs_index.csv").write_text(
        "source,code,channel_id,channel_position,obs_file_daily,obs_file_monthly\n"
        f"synthetic,{CODE},1,outlet,cha001_obs_daily_{CODE}.csv,cha001_obs_mon_{CODE}.csv\n",
        encoding="utf-8",
    )
    index = read_gauge_index(obs)
    channel = check_channels(index.gauges, TxtInOutProject.read(project)).names[CODE]
    cache = series_cache_dir(project)
    cache.mkdir(parents=True)
    simulated = pd.Series(range(1, len(days) + 1), index=days, dtype=float) * 1.1
    for step, flow in (("day", simulated), ("mon", monthly_means(simulated.to_frame("v"))["v"])):
        pd.DataFrame(
            {
                "date": flow.index,
                "unit": 1,
                "name": channel,
                "flo_out": flow.to_numpy(),
                "flo_out_p025": flow.to_numpy() * 0.7,
                "flo_out_p975": flow.to_numpy() * 1.3,
            }
        ).to_parquet(cache / f"channel_sdmorph_{step}.calibrated-v1.parquet", index=False)
    meta = {"id": "calibrated-v1", "label": "Calibrated model v1 (3 accepted runs)",
            "calibration": "v1", "accepted": 3}  # fmt: skip
    (cache / "calibrated-v1.json").write_text(json.dumps(meta), encoding="utf-8")
    return TestClient(server.create_app(project, observed=obs)), observed


@pytest.mark.parametrize("timestep", ["daily", "monthly"])
def test_gauge_rows_and_plot_describe_the_same_window(
    synthetic: tuple[TestClient, pd.Series], timestep: str
) -> None:
    client, _ = synthetic
    params = {"source": "calibrated-v1"}
    rows = client.get("/api/gauges", params=params).json()
    row = next(r for r in rows if r["code"] == CODE and r["timestep"] == timestep)
    assert row["note"] is None
    points = client.get(
        "/api/hydrograph", params={**params, "gauge": CODE, "timestep": timestep}
    ).json()
    paired = [p for p in points if p["observed"] is not None and p["simulated"] is not None]
    assert row["nPairs"] == len(paired)
    assert (row["windowStart"], row["windowEnd"]) == (points[0]["date"], points[-1]["date"])
    dates = pd.DatetimeIndex([p["date"] for p in points])
    if timestep == "monthly":
        assert dates.is_month_end.all()
        assert len(points) == 6 and len(paired) == 5  # March has a gap: no monthly mean
    else:
        assert len(points) == 182 and len(paired) == 166  # Feb 29 counted, 16 days missing
        assert (dates[1:] - dates[:-1]).days.max() == 1  # every day, gaps as nulls
    expected = band_factors(
        [p["observed"] for p in paired],
        [p["low"] for p in paired],
        [p["high"] for p in paired],
    )
    assert row["pFactor"] == pytest.approx(expected.p_factor)
    assert row["rFactor"] == pytest.approx(expected.r_factor)


def test_the_mock_fixture_is_what_the_script_writes() -> None:
    script = REPO_ROOT / "scripts" / "mock_evaluation.py"
    spec = importlib.util.spec_from_file_location("mock_evaluation", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    committed = (REPO_ROOT / "ui" / "src" / "mock" / "evaluation.json").read_text(encoding="utf-8")
    assert committed == module.render(), "run: uv run python scripts/mock_evaluation.py"
