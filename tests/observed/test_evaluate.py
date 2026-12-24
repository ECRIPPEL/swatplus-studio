"""Tests for observed vs simulated fits at the gauges (``swatplus_studio.observed.evaluate``)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from swatplus_studio.observed import (
    ChannelCheck,
    GaugeIndex,
    Timestep,
    check_channels,
    gauge_fits,
    project_gauge_fits,
    read_gauge_index,
)
from swatplus_studio.observed.evaluate import monthly_means
from swatplus_studio.parser import parse_chandeg_con
from swatplus_studio.parser.inputs.chandeg_con import ChandegCon


@pytest.fixture
def index(mini_obs: Path) -> GaugeIndex:
    return read_gauge_index(mini_obs)


@pytest.fixture
def chandeg(mini_dir: Path) -> ChandegCon:
    return parse_chandeg_con(mini_dir / "chandeg.con")


@pytest.fixture
def channels(index: GaugeIndex, chandeg: ChandegCon) -> ChannelCheck:
    return check_channels(index, chandeg)


def _observed_as_simulated(index: GaugeIndex, timestep: Timestep) -> pd.DataFrame:
    """Each gauge's observed flow as a simulated column named after its channel."""
    columns = {
        f"cha{gauge.channel_id:03d}": gauge.read_series(timestep).flow
        for gauge in index.gauges
        if (gauge.daily_file if timestep == "daily" else gauge.monthly_file) is not None
    }
    return pd.DataFrame(columns)


# --- gauge_fits ---------------------------------------------------------------------


def test_perfect_daily_simulation_scores_one(index: GaugeIndex, channels: ChannelCheck) -> None:
    report = gauge_fits(index, channels, _observed_as_simulated(index, "daily"), timestep="daily")
    assert [fit.code for fit in report.gauges] == ["11110000", "22220000"]
    fit = report.gauges[0]
    assert fit.note is None
    assert fit.channel == "cha002"
    assert fit.n_pairs == index.by_code("11110000").read_series("daily").n_valid
    for name in ("NSE", "KGE", "R2"):
        metric = fit.metric(name)
        assert metric is not None
        assert metric.value == pytest.approx(1.0)
    pb = fit.metric("PBIAS")
    assert pb is not None
    assert pb.value == pytest.approx(0.0)
    nse, kge = fit.metric("NSE"), fit.metric("KGE")
    assert nse is not None
    assert nse.rating == "very_good"
    assert kge is not None
    assert kge.rating is None  # Table 9 has no KGE row


def test_overestimation_gives_negative_pbias_rated_unsatisfactory(
    index: GaugeIndex, channels: ChannelCheck
) -> None:
    sim = 1.2 * _observed_as_simulated(index, "daily")
    fit = gauge_fits(index, channels, sim, timestep="daily").gauges[0]
    pb = fit.metric("PBIAS")
    assert pb is not None
    assert pb.value == pytest.approx(-20.0)
    assert pb.rating == "unsatisfactory"


def test_monthly_skips_a_gauge_without_a_monthly_file(
    index: GaugeIndex, channels: ChannelCheck
) -> None:
    sim = _observed_as_simulated(index, "monthly")
    first, second = gauge_fits(index, channels, sim, timestep="monthly").gauges
    assert first.note is None
    assert first.n_pairs == 2  # Feb 2020 is missing in the observed file
    assert first.n_dropped == 1
    nse = first.metric("NSE")
    assert nse is not None
    assert nse.value == pytest.approx(1.0)
    assert second.note == "no monthly observed file"
    assert second.metrics == ()


def test_unresolved_and_unsimulated_channels_get_notes(
    index: GaugeIndex, channels: ChannelCheck
) -> None:
    partial = ChannelCheck(
        source_path=channels.source_path, names={"11110000": "cha002"}, problems=()
    )
    sim = pd.DataFrame({"cha999": [1.0]}, index=pd.DatetimeIndex(["2020-01-01"], name="date"))
    first, second = gauge_fits(index, partial, sim, timestep="daily").gauges
    assert first.note == "cha002 has no simulated flo_in"  # an inlet gauge
    assert second.channel is None
    assert second.note is not None
    assert "does not resolve" in second.note


def test_no_common_window_gets_a_note(index: GaugeIndex, channels: ChannelCheck) -> None:
    days = pd.date_range("1990-01-01", periods=30, freq="D", name="date")
    sim = pd.DataFrame({"cha002": 1.0, "cha003": 1.0}, index=days)
    for fit in gauge_fits(index, channels, sim, timestep="daily").gauges:
        assert fit.note is not None
        assert fit.metrics == ()


# --- monthly_means ------------------------------------------------------------------


def test_monthly_means_keep_complete_months_only() -> None:
    days = pd.date_range("2020-01-01", "2020-03-10", freq="D", name="date")
    daily = pd.DataFrame({"a": np.arange(len(days), dtype=float), "b": 1.0}, index=days)
    daily.loc["2020-02-15", "b"] = np.nan
    out = monthly_means(daily)
    assert list(out.index) == [
        pd.Timestamp(2020, 1, 31),
        pd.Timestamp(2020, 2, 29),
        pd.Timestamp(2020, 3, 31),
    ]
    assert out.loc["2020-01-31", "a"] == pytest.approx(15.0)  # mean of 0..30
    assert out.loc["2020-02-29", "a"] == pytest.approx(45.0)  # mean of 31..59, Feb 29 counted
    assert np.isnan(out.loc["2020-02-29", "b"])  # one missing day
    assert out["a"].isna().iloc[-1]  # March is partial


# --- project_gauge_fits -------------------------------------------------------------


class _StubSeries:
    """The part of ``OutputSeries`` that ``project_gauge_fits`` uses."""

    def __init__(self, name: str, long: pd.DataFrame) -> None:
        self.path = Path(name)
        self._long = long

    def objects_present(self) -> tuple[str, ...]:
        return tuple(self._long["name"].unique())

    def query(self, *, variables: Sequence[str], objects: Sequence[str]) -> pd.DataFrame:
        rows = self._long[self._long["name"].isin(objects)]
        return rows[["date", "name", "unit", "gis_id", *variables]].reset_index(drop=True)


class _StubAccessor:
    def __init__(self, files: dict[str, _StubSeries]) -> None:
        self._files = files

    def get(self, name: str) -> _StubSeries | None:
        return self._files.get(name)


def _daily_output(index: GaugeIndex) -> _StubSeries:
    wide = _observed_as_simulated(index, "daily")
    long = (
        wide.rename_axis("date").reset_index().melt("date", var_name="name", value_name="flo_out")
    )
    long["unit"] = long["name"].str[3:].astype(int)
    long["gis_id"] = long["unit"] + 100
    long["flo_in"] = long["flo_out"]
    return _StubSeries("channel_sdmorph_day.txt", long.dropna(subset=["flo_out"]))


def test_project_fits_read_daily_flo_out(index: GaugeIndex, chandeg: ChandegCon) -> None:
    accessor = _StubAccessor({"channel_sdmorph_day": _daily_output(index)})
    report = project_gauge_fits(chandeg, index, timestep="daily", series=accessor)  # type: ignore[arg-type]
    assert report.simulated_source == "channel_sdmorph_day.txt"
    nse = report.gauges[0].metric("NSE")
    assert nse is not None
    assert nse.value == pytest.approx(1.0)


def test_project_fits_fall_back_to_monthly_means_of_daily_output(
    index: GaugeIndex, chandeg: ChandegCon
) -> None:
    accessor = _StubAccessor({"channel_sdmorph_day": _daily_output(index)})
    report = project_gauge_fits(chandeg, index, timestep="monthly", series=accessor)  # type: ignore[arg-type]
    assert report.simulated_source == "channel_sdmorph_day.txt (means of complete months)"
    fit = report.gauges[0]
    # Jan and Feb 2020 each miss a simulated day, so only March pairs up.
    assert fit.window == (date(2020, 3, 31), date(2020, 3, 31))
    assert fit.n_pairs == 1
    nse, pb = fit.metric("NSE"), fit.metric("PBIAS")
    assert nse is not None
    assert (nse.value, nse.rating) == (None, None)  # undefined on one pair
    assert pb is not None
    assert pb.value is not None


def test_project_fits_without_outputs(index: GaugeIndex, chandeg: ChandegCon) -> None:
    report = project_gauge_fits(chandeg, index, timestep="daily", series=_StubAccessor({}))  # type: ignore[arg-type]
    assert report.simulated_source is None
    assert [fit.note for fit in report.gauges] == [
        "cha002 has no simulated flo_in",  # inlet
        "cha003 has no simulated flo_out",  # outlet
    ]


def test_project_gauge_pairs_for_one_gauge(index: GaugeIndex, chandeg: ChandegCon) -> None:
    from swatplus_studio.observed import project_gauge_pairs

    accessor = _StubAccessor({"channel_sdmorph_day": _daily_output(index)})
    gauge = index.by_code("11110000")
    pairs = project_gauge_pairs(chandeg, gauge, timestep="daily", series=accessor)  # type: ignore[arg-type]
    assert pairs is not None
    assert pairs.n_pairs == gauge.read_series("daily").n_valid
    assert (pairs.pairs["obs"] == pairs.pairs["sim"]).all()
    other = index.by_code("22220000")
    # No monthly observed file, then no simulated output at all.
    assert project_gauge_pairs(chandeg, other, timestep="monthly", series=accessor) is None  # type: ignore[arg-type]
    assert project_gauge_pairs(chandeg, gauge, timestep="daily", series=_StubAccessor({})) is None  # type: ignore[arg-type]


def test_project_gauge_simulated_is_the_flow_at_the_gauge(
    index: GaugeIndex, chandeg: ChandegCon
) -> None:
    from swatplus_studio.observed import project_gauge_pairs, project_gauge_simulated

    output = _daily_output(index)
    accessor = _StubAccessor({"channel_sdmorph_day": output})
    gauge = index.by_code("11110000")
    flow = project_gauge_simulated(chandeg, gauge, timestep="daily", series=accessor)  # type: ignore[arg-type]
    pairs = project_gauge_pairs(chandeg, gauge, timestep="daily", series=accessor)  # type: ignore[arg-type]
    assert flow is not None and pairs is not None
    # The same flow the gauge is scored on, over every date the run printed.
    assert flow.reindex(pairs.pairs.index).tolist() == pairs.pairs["sim"].tolist()
    # Another gauge, at its own channel and position.
    other = index.by_code("22220000")
    assert project_gauge_simulated(chandeg, other, timestep="daily", series=accessor) is not None  # type: ignore[arg-type]
    assert (
        project_gauge_simulated(chandeg, gauge, timestep="daily", series=_StubAccessor({})) is None
    )  # type: ignore[arg-type]


def test_the_gauge_position_sets_the_simulated_flow(index: GaugeIndex, chandeg: ChandegCon) -> None:
    """flo_in at the start of the channel, the mean in its middle, flo_out at its end."""
    from swatplus_studio.observed import project_gauge_pairs

    output = _daily_output(index)
    output._long["flo_in"] = output._long["flo_out"] * 3
    accessor = _StubAccessor({"channel_sdmorph_day": output})
    inlet = index.by_code("11110000")
    assert inlet.position == "inlet"
    sims = {}
    for value in ("inlet", "meio", "outlet", None):
        gauge = inlet.model_copy(update={"channel_position": value})
        pairs = project_gauge_pairs(chandeg, gauge, timestep="daily", series=accessor)  # type: ignore[arg-type]
        assert pairs is not None
        sims[value] = (pairs.pairs["sim"] / pairs.pairs["obs"]).round(6).unique().tolist()
    assert sims == {"inlet": [3.0], "meio": [2.0], "outlet": [1.0], None: [1.0]}
