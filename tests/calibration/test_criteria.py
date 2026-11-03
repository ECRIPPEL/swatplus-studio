"""Tests for :mod:`swatplus_ai.calibration.criteria`."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from swatplus_ai.calibration import (
    Criteria,
    efficiencies,
    et_error,
    fit_error,
    flow_volume_error,
    relative_error,
    score_run,
)

DAYS = pd.date_range("2001-01-01", "2002-12-31", freq="D")


def _flow(scale: float = 1.0, *, gaps: bool = False) -> pd.Series:
    values = 10.0 + 5.0 * np.sin(np.arange(len(DAYS)) / 30.0)
    series = pd.Series(values * scale, index=DAYS)
    if gaps:
        series.iloc[::3] = np.nan
    return series


def _et(scale: float = 1.0) -> pd.DataFrame:
    months = pd.date_range("2001-01-01", periods=24, freq="MS")
    rows = [(s, m, (60.0 + 10 * s) * scale) for s in (1, 2, 3) for m in months]
    return pd.DataFrame(rows, columns=["subbasin", "month", "et_mm"])


def test_relative_and_fit_errors() -> None:
    assert relative_error(1.2, 1.0) == pytest.approx(0.2)
    assert relative_error(0.8, 1.0) == pytest.approx(0.2)
    with pytest.raises(ValueError, match="positive"):
        relative_error(1.0, 0.0)
    assert fit_error(0.7) == pytest.approx(0.3)
    assert fit_error(1.0) == 0.0
    assert fit_error(-0.5) == pytest.approx(1.5)


def test_flow_volume_error_uses_paired_days_only() -> None:
    obs = _flow(gaps=True)
    sim = _flow(1.1)
    assert flow_volume_error(obs, sim) == pytest.approx(0.1)
    with pytest.raises(ValueError, match="share no date"):
        flow_volume_error(obs, pd.Series([1.0], index=[pd.Timestamp("1990-01-01")]))


def test_efficiencies_daily_and_monthly() -> None:
    nse, kge = efficiencies(_flow(), _flow(), "daily")
    assert (nse, kge) == (pytest.approx(1.0), pytest.approx(1.0))
    nse_m, _ = efficiencies(_flow(), _flow() * 1.05, "monthly")
    nse_d, _ = efficiencies(_flow(), _flow() * 1.05, "daily")
    assert nse_m < 1.0
    assert nse_m != pytest.approx(nse_d)


def test_et_error_is_the_median_over_subbasins() -> None:
    sim = _et()
    sim.loc[sim["subbasin"] == 1, "et_mm"] *= 1.3  # 30 %
    sim.loc[sim["subbasin"] == 2, "et_mm"] *= 1.1  # 10 %
    sim["month"] = sim["month"].dt.strftime("%Y-%m-%d")  # as stored in runs.sqlite
    assert et_error(_et(), sim) == pytest.approx(0.1)


def test_annual_score_sums_the_relative_errors() -> None:
    score = score_run(
        Criteria(step="annual"),
        flow_obs={33: _flow()},
        flow_sim={33: _flow(1.1)},
        rc_gauges=[33],
        fit_gauges=[33],
        bfi_obs={73: 0.50, 79: 0.52},
        bfi_sim={73: 0.55, 79: 0.52},
        et_obs=_et(),
        et_sim=_et(1.05),
    )
    assert score.e_rc == pytest.approx(0.1)
    assert score.e_bfi == pytest.approx(0.05)  # median of 0.10 and 0
    assert score.e_et == pytest.approx(0.05)
    assert score.nse is None  # no fit terms in the annual iteration
    assert score.e_agg == pytest.approx(0.2)
    assert score.accepted
    assert score.as_row()["failed"] == ""


def test_monthly_score_adds_nse_and_kge_and_applies_the_limits() -> None:
    score = score_run(
        Criteria(step="monthly", rc_tolerance_pct=5, nse_min=0.7, kge_min=0.7),
        flow_obs={33: _flow()},
        flow_sim={33: _flow(1.1)},
        rc_gauges=[33],
        fit_gauges=[33],
    )
    assert score.e_bfi is None
    assert score.e_et is None
    assert score.nse is not None
    assert score.kge is not None
    assert score.e_agg == pytest.approx(0.1 + fit_error(score.nse) + fit_error(score.kge))
    assert "rc" in score.failed  # 10 % against a 5 % tolerance
    assert not score.accepted


def test_bfi_needs_every_gauge() -> None:
    with pytest.raises(ValueError, match="every gauge"):
        score_run(
            Criteria(),
            flow_obs={33: _flow()},
            flow_sim={33: _flow()},
            rc_gauges=[33],
            bfi_obs={73: 0.5},
            bfi_sim={},
        )
