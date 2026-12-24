"""Optional: read HMSCal's shipped example data when a local checkout is present.

The checkout is ``$SWATPLUS_STUDIO_HMSCAL_DIR`` if set (the same variable
``tests/metrics/test_signatures.py`` reads), else the author's layout,
``SWAT tools R/swatplus-hmscal`` next to this repository; its
``data/obs`` folder is read. The tests skip when it is absent (CI, fresh
clones). The files are only read, never copied into the repository.
"""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from swatplus_studio.observed import check_channels, read_gauge_index
from swatplus_studio.parser import parse_chandeg_con

_REPO = Path(__file__).resolve().parents[2]
_DEFAULT = _REPO.parent / "SWAT tools R" / "swatplus-hmscal"
_URU_CHANDEG = _REPO / "tests" / "fixtures" / "txtinout_uru_min" / "chandeg.con"

# Gauge code -> SWAT+ channel id, from the HMSCal README ("Example data").
_GAUGES = {"74100000": 33, "73350000": 79, "70200000": 194, "71498000": 73}


@pytest.fixture(scope="module")
def hmscal_obs() -> Path:
    folder = Path(os.environ.get("SWATPLUS_STUDIO_HMSCAL_DIR") or _DEFAULT) / "data" / "obs"
    if not (folder / "obs_index.csv").is_file():
        pytest.skip("HMSCal example data not available (optional, local dev only)")
    return folder


def test_all_four_gauges_load(hmscal_obs: Path) -> None:
    index = read_gauge_index(hmscal_obs)
    assert {g.code: g.channel_id for g in index.gauges} == _GAUGES
    assert index.bfi_targets_path == hmscal_obs.parent / "bfi_targets.csv"
    # The outlet (regulated) has no BFI target; the three BFI gauges do.
    assert {g.code for g in index.gauges if g.bfi is not None} == {
        "73350000",
        "70200000",
        "71498000",
    }
    for gauge in index.gauges:
        daily = gauge.read_series("daily")
        monthly = gauge.read_series("monthly")
        assert daily.reordered is False
        assert daily.period == (date(1980, 1, 1), date(2024, 12, 31))
        assert monthly.month_convention == "month_end"
        assert monthly.period[1] == date(2024, 12, 31)


def test_index_period_columns_describe_a_window_not_the_file(hmscal_obs: Path) -> None:
    # first_date / last_date / n_total / n_valid summarise 1985-2024, while
    # every daily file starts in 1980.
    for gauge in read_gauge_index(hmscal_obs).gauges:
        assert gauge.first_date is not None
        assert gauge.last_date is not None
        flow = gauge.read_series("daily").flow
        window = flow[pd.Timestamp(gauge.first_date) : pd.Timestamp(gauge.last_date)]
        assert len(window) == gauge.n_total
        assert int(window.notna().sum()) == gauge.n_valid


def test_gauge_channels_exist_in_the_uru_project(hmscal_obs: Path) -> None:
    if not _URU_CHANDEG.is_file():
        pytest.skip("private URU fixture not available (optional, local dev only)")
    check = check_channels(read_gauge_index(hmscal_obs), parse_chandeg_con(_URU_CHANDEG))
    assert check.ok, check.problems
    assert check.names == {code: f"cha{cid:03d}" for code, cid in _GAUGES.items()}
