"""Tests for pairing observed and simulated flow."""

from __future__ import annotations

import math
from collections.abc import Callable
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from swatplus_studio.metrics import nash_sutcliffe
from swatplus_studio.observed import AlignedPairs, align_series, read_observed_series

WriteCsv = Callable[..., Path]
NA = math.nan


def _daily(start: str, values: list[float]) -> pd.Series:
    return pd.Series(values, index=pd.date_range(start, periods=len(values), freq="D"))


def _check_totals(p: AlignedPairs) -> None:
    assert p.n_steps == p.n_pairs + p.n_obs_missing + p.n_sim_missing + p.n_both_missing
    assert p.n_dropped == p.n_steps - p.n_pairs


# --- daily -------------------------------------------------------------------------


def test_daily_pairs_over_the_common_window_and_counts_gaps() -> None:
    # obs: Jan 1-10, NaN on Jan 6.  sim: Jan 4-15, NaN on Jan 8, no row on Jan 9.
    obs = _daily("2020-01-01", [1, 2, 3, 4, 5, NA, 7, 8, 9, 10])
    sim_index = pd.date_range("2020-01-04", "2020-01-15", freq="D").delete(5)
    sim = pd.Series([4.0, 5, 6, 7, NA, 10, 11, 12, 13, 14, 15], index=sim_index)
    p = align_series(obs, sim, timestep="daily")

    assert p.timestep == "daily"
    assert p.window == (date(2020, 1, 4), date(2020, 1, 10))
    assert p.n_steps == 7
    assert list(p.pairs.index.date) == [
        date(2020, 1, 4),
        date(2020, 1, 5),
        date(2020, 1, 7),
        date(2020, 1, 10),
    ]
    assert list(p.pairs["obs"]) == [4.0, 5.0, 7.0, 10.0]
    assert list(p.pairs["sim"]) == [4.0, 5.0, 7.0, 10.0]
    assert p.n_pairs == 4
    assert p.n_obs_missing == 1  # Jan 6
    assert p.n_sim_missing == 2  # Jan 8 (NaN) and Jan 9 (no row)
    assert p.n_both_missing == 0
    assert p.pairs.index.name == "date"
    assert list(p.pairs.columns) == ["obs", "sim"]
    assert p.pairs.dtypes.tolist() == [np.dtype("float64"), np.dtype("float64")]
    _check_totals(p)


def test_window_starts_at_the_first_valid_values() -> None:
    # Leading NaN rows in obs push the window start; they are not gaps.
    obs = _daily("2020-01-01", [NA, NA, 3, 4, 5])
    sim = _daily("2020-01-01", [1, 2, 3, 4, NA])
    p = align_series(obs, sim, timestep="daily")
    assert p.window == (date(2020, 1, 3), date(2020, 1, 4))
    assert p.n_steps == 2
    assert p.n_dropped == 0


def test_steps_missing_on_both_sides_are_counted() -> None:
    obs = _daily("2020-01-01", [1, NA, NA, 4])
    sim_index = pd.DatetimeIndex(["2020-01-01", "2020-01-02", "2020-01-04"])
    sim = pd.Series([1.0, 2.0, 4.0], index=sim_index)
    p = align_series(obs, sim, timestep="daily")
    assert p.n_steps == 4
    assert p.n_pairs == 2
    assert p.n_obs_missing == 1  # Jan 2
    assert p.n_both_missing == 1  # Jan 3: obs NaN, sim absent
    assert p.n_sim_missing == 0
    _check_totals(p)


def test_observed_series_from_a_file(mini_obs: Path) -> None:
    obs = read_observed_series(mini_obs / "cha002_obs_daily_11110000.csv", "daily")
    p = align_series(obs, obs.flow * 2)
    assert p.timestep == "daily"
    assert p.window == (date(2020, 1, 1), date(2020, 3, 31))
    assert p.n_steps == 91
    assert p.n_pairs == 89
    assert p.n_both_missing == 2  # the two NA rows, NaN in the simulated copy too


def test_pairs_feed_the_metrics(mini_obs: Path) -> None:
    obs = read_observed_series(mini_obs / "cha002_obs_daily_11110000.csv", "daily")
    p = align_series(obs, obs.flow.fillna(0.0))
    assert nash_sutcliffe(p.pairs["obs"], p.pairs["sim"]) == pytest.approx(1.0)


@pytest.mark.parametrize(
    "index",
    [
        ["2020-01-01", "2020-01-02"],
        [date(2020, 1, 1), date(2020, 1, 2)],
        pd.DatetimeIndex(["2020-01-01 12:00", "2020-01-02 12:00"]),
    ],
)
def test_date_like_indexes_are_accepted(index: object) -> None:
    obs = _daily("2020-01-01", [1, 2])
    sim = pd.Series([1.0, 2.0], index=index)
    assert align_series(obs, sim, timestep="daily").n_pairs == 2


# --- monthly -------------------------------------------------------------------------


def test_monthly_month_start_obs_pairs_with_month_end_sim_including_feb_29(
    write_csv: WriteCsv,
) -> None:
    # HMSCal's README dates monthly rows on the 1st; SWAT+ writes month ends.
    path = write_csv("m.csv", "Date,Flow", "2020-01-01,1", "2020-02-01,2", "2020-03-01,3")
    obs = read_observed_series(path, "monthly")
    sim = pd.Series(
        [10.0, 20.0, 30.0],
        index=pd.DatetimeIndex(["2020-01-31", "2020-02-29", "2020-03-31"]),
    )
    p = align_series(obs, sim)
    assert p.timestep == "monthly"
    assert list(p.pairs.index.date) == [date(2020, 1, 31), date(2020, 2, 29), date(2020, 3, 31)]
    assert list(p.pairs["obs"]) == [1.0, 2.0, 3.0]
    assert list(p.pairs["sim"]) == [10.0, 20.0, 30.0]
    assert p.window == (date(2020, 1, 31), date(2020, 3, 31))


def test_monthly_plain_series_month_end_vs_month_start() -> None:
    obs = pd.Series(
        [1.0, 2.0, 3.0], index=pd.DatetimeIndex(["2019-12-31", "2020-01-31", "2020-02-29"])
    )
    sim = pd.Series(
        [5.0, 6.0, 7.0], index=pd.DatetimeIndex(["2020-01-01", "2020-02-01", "2020-03-01"])
    )
    p = align_series(obs, sim, timestep="monthly")
    assert p.window == (date(2020, 1, 31), date(2020, 2, 29))
    assert list(p.pairs["obs"]) == [2.0, 3.0]
    assert list(p.pairs["sim"]) == [5.0, 6.0]


def test_monthly_gaps_count_absent_months(mini_obs: Path) -> None:
    obs = read_observed_series(mini_obs / "cha002_obs_mon_11110000.csv", "monthly")
    # Jan and Mar observed, Feb empty in the file; sim lacks March 2020 entirely.
    sim = pd.Series(
        [1.0, 2.0, 4.0], index=pd.DatetimeIndex(["2020-01-31", "2020-02-29", "2020-04-30"])
    )
    p = align_series(obs, sim, timestep="monthly")
    assert p.window == (date(2020, 1, 31), date(2020, 3, 31))
    assert p.n_steps == 3
    assert p.n_pairs == 1
    assert p.n_obs_missing == 1  # Feb
    assert p.n_sim_missing == 1  # Mar
    _check_totals(p)


def test_daily_values_passed_as_monthly_raise() -> None:
    obs = pd.Series([1.0], index=pd.DatetimeIndex(["2020-01-31"]))
    sim = _daily("2020-01-01", [1.0] * 31)
    with pytest.raises(ValueError, match=r"sim series has 31 values in 2020-01; .*aggregate"):
        align_series(obs, sim, timestep="monthly")


# --- errors --------------------------------------------------------------------------


def test_no_overlap_raises() -> None:
    obs = _daily("2020-01-01", [1, 2])
    sim = _daily("2021-01-01", [1, 2])
    with pytest.raises(ValueError, match="do not overlap"):
        align_series(obs, sim, timestep="daily")


def test_all_nan_series_raises() -> None:
    obs = _daily("2020-01-01", [NA, NA])
    sim = _daily("2020-01-01", [1, 2])
    with pytest.raises(ValueError, match="obs series has no valid values"):
        align_series(obs, sim, timestep="daily")


def test_duplicate_daily_dates_raise() -> None:
    obs = _daily("2020-01-01", [1, 2])
    sim = pd.Series([1.0, 2.0], index=pd.DatetimeIndex(["2020-01-01", "2020-01-01"]))
    with pytest.raises(ValueError, match="sim series has more than one value on 2020-01-01"):
        align_series(obs, sim, timestep="daily")


def test_infinite_values_raise() -> None:
    obs = _daily("2020-01-01", [1, 2])
    sim = _daily("2020-01-01", [1, math.inf])
    with pytest.raises(ValueError, match="infinite"):
        align_series(obs, sim, timestep="daily")


@pytest.mark.parametrize(
    ("index", "reason"),
    [
        (pd.RangeIndex(2), "holds numbers, not dates"),
        (pd.Index(["a", "b"]), "does not hold dates"),
        (pd.Index(["01/02/2020", "01/03/2020"]), "does not hold dates"),
        (pd.DatetimeIndex(["2020-01-01", None]), "missing dates"),
        (pd.date_range("2020-01-01", periods=2, tz="UTC"), "time zone"),
    ],
)
def test_bad_indexes_raise(index: pd.Index, reason: str) -> None:
    obs = _daily("2020-01-01", [1, 2])
    with pytest.raises(ValueError, match=reason):
        align_series(obs, pd.Series([1.0, 2.0], index=index), timestep="daily")


def test_non_numeric_values_raise() -> None:
    obs = _daily("2020-01-01", [1, 2])
    sim = pd.Series(["x", "y"], index=obs.index)
    with pytest.raises(ValueError, match="not numeric"):
        align_series(obs, sim, timestep="daily")


def test_non_series_raises() -> None:
    with pytest.raises(TypeError, match="sim must be a pandas Series"):
        align_series(_daily("2020-01-01", [1]), [1.0], timestep="daily")  # type: ignore[arg-type]


def test_timestep_rules(mini_obs: Path) -> None:
    plain = _daily("2020-01-01", [1, 2])
    with pytest.raises(ValueError, match="timestep is required"):
        align_series(plain, plain)
    with pytest.raises(ValueError, match="timestep must be one of"):
        align_series(plain, plain, timestep="weekly")  # type: ignore[arg-type]
    obs = read_observed_series(mini_obs / "cha002_obs_daily_11110000.csv", "daily")
    with pytest.raises(ValueError, match="differs from the observed series' 'daily'"):
        align_series(obs, plain, timestep="monthly")
    assert align_series(obs, obs.flow, timestep="daily").timestep == "daily"
