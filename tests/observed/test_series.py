"""Tests for reading one HMSCal ``Date,Flow`` gauge file."""

from __future__ import annotations

import math
from collections.abc import Callable
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from swatplus_studio.observed import ObservedDataError, ObservedSeries, read_observed_series

WriteCsv = Callable[..., Path]

# --- happy paths -------------------------------------------------------------


def test_daily_file_reads_values_and_na(mini_obs: Path) -> None:
    s = read_observed_series(mini_obs / "cha002_obs_daily_11110000.csv", "daily")
    assert isinstance(s, ObservedSeries)
    assert s.timestep == "daily"
    assert s.month_convention is None
    assert s.reordered is False
    assert s.flow.name == "flow"
    assert s.flow.index.name == "date"
    assert isinstance(s.flow.index, pd.DatetimeIndex)
    assert s.flow.dtype == "float64"
    assert s.n_values == 91
    assert s.n_missing == 2
    assert s.n_valid == 89
    assert s.period == (date(2020, 1, 1), date(2020, 3, 31))
    assert s.flow[pd.Timestamp("2020-01-02")] == pytest.approx(10.5)
    assert math.isnan(s.flow[pd.Timestamp("2020-01-15")])
    assert math.isnan(s.flow[pd.Timestamp("2020-02-29")])


def test_monthly_file_dated_at_month_end_keeps_feb_29(mini_obs: Path) -> None:
    s = read_observed_series(mini_obs / "cha002_obs_mon_11110000.csv", "monthly")
    assert s.month_convention == "month_end"
    assert list(s.flow.index) == [
        pd.Timestamp("2020-01-31"),
        pd.Timestamp("2020-02-29"),
        pd.Timestamp("2020-03-31"),
    ]
    # The empty field (how the HMSCal monthly files mark a missing month) is NaN.
    assert math.isnan(s.flow[pd.Timestamp("2020-02-29")])
    assert s.n_missing == 1


def test_monthly_file_dated_on_the_first_is_normalised_to_month_end(write_csv: WriteCsv) -> None:
    path = write_csv("m.csv", "Date,Flow", "2020-01-01,1", "2020-02-01,2", "2021-02-01,3")
    s = read_observed_series(path, "monthly")
    assert s.month_convention == "month_start"
    assert list(s.flow.index.date) == [date(2020, 1, 31), date(2020, 2, 29), date(2021, 2, 28)]


def test_monthly_file_with_mid_month_dates_is_other(write_csv: WriteCsv) -> None:
    path = write_csv("m.csv", "Date,Flow", "2020-01-15,1", "2020-02-29,2")
    s = read_observed_series(path, "monthly")
    assert s.month_convention == "other"
    assert list(s.flow.index.date) == [date(2020, 1, 31), date(2020, 2, 29)]


def test_crlf_and_utf8_bom_are_tolerated(write_csv: WriteCsv) -> None:
    path = write_csv(
        "d.csv", "Date,Flow", "2020-01-01,1.5", "2020-01-02,", newline="\r\n", bom=True
    )
    s = read_observed_series(path, "daily")
    assert s.n_values == 2
    assert s.n_missing == 1


@pytest.mark.parametrize("token", ["NA", "", "NaN", " NA "])
def test_missing_value_tokens(write_csv: WriteCsv, token: str) -> None:
    path = write_csv("d.csv", "Date,Flow", "2020-01-01,1", f"2020-01-02,{token}")
    s = read_observed_series(path, "daily")
    assert math.isnan(s.flow.iloc[1])


def test_zero_flow_is_a_value(write_csv: WriteCsv) -> None:
    path = write_csv("d.csv", "Date,Flow", "2020-01-01,0", "2020-01-02,0.0")
    assert read_observed_series(path, "daily").n_missing == 0


def test_extra_columns_and_column_order_are_ignored(write_csv: WriteCsv) -> None:
    path = write_csv("d.csv", "Flow,Quality,Date", "1.5,ok,2020-01-01", "2.5,ok,2020-01-02")
    s = read_observed_series(path, "daily")
    assert list(s.flow) == [1.5, 2.5]


def test_blank_lines_are_skipped(write_csv: WriteCsv) -> None:
    path = write_csv("d.csv", "Date,Flow", "", "2020-01-01,1", "", "2020-01-02,2", "")
    assert read_observed_series(path, "daily").n_values == 2


def test_unsorted_rows_are_sorted_and_flagged(write_csv: WriteCsv) -> None:
    path = write_csv("d.csv", "Date,Flow", "2020-01-03,3", "2020-01-01,1", "2020-01-02,2")
    s = read_observed_series(path, "daily")
    assert s.reordered is True
    assert s.flow.index.is_monotonic_increasing
    assert list(s.flow) == [1.0, 2.0, 3.0]


def test_absent_dates_are_not_filled(write_csv: WriteCsv) -> None:
    path = write_csv("d.csv", "Date,Flow", "2020-01-01,1", "2020-01-05,5")
    s = read_observed_series(path, "daily")
    assert s.n_values == 2
    assert s.n_missing == 0


# --- duplicates ----------------------------------------------------------------


def test_duplicate_daily_date_raises_with_both_lines(write_csv: WriteCsv) -> None:
    path = write_csv("d.csv", "Date,Flow", "2020-01-01,1", "2020-01-02,2", "2020-01-01,3")
    with pytest.raises(ObservedDataError) as info:
        read_observed_series(path, "daily")
    err = info.value
    assert err.path == path
    assert err.line_no == 4
    assert "duplicate date 2020-01-01 (first on line 2)" in err.reason
    assert str(err).startswith(f"{path}:4: ")


def test_two_rows_in_one_month_raise(write_csv: WriteCsv) -> None:
    path = write_csv("m.csv", "Date,Flow", "2020-01-01,1", "2020-01-31,2")
    with pytest.raises(
        ObservedDataError, match=r"second row for month 2020-01 \(first on line 2\)"
    ):
        read_observed_series(path, "monthly")


def test_daily_file_read_as_monthly_raises(mini_obs: Path) -> None:
    with pytest.raises(ObservedDataError, match="is this a daily file"):
        read_observed_series(mini_obs / "cha002_obs_daily_11110000.csv", "monthly")


# --- malformed files --------------------------------------------------------------


@pytest.mark.parametrize(
    "header",
    ["date,flow", "Data,Vazao", "Date", "Date;Flow"],
)
def test_bad_header_raises_on_line_1(write_csv: WriteCsv, header: str) -> None:
    path = write_csv("d.csv", header, "2020-01-01,1")
    with pytest.raises(ObservedDataError) as info:
        read_observed_series(path, "daily")
    assert info.value.line_no == 1
    assert "'Date' and 'Flow'" in info.value.reason


def test_repeated_header_column_raises(write_csv: WriteCsv) -> None:
    path = write_csv("d.csv", "Date,Flow,Flow", "2020-01-01,1,2")
    with pytest.raises(ObservedDataError, match="column 'Flow' appears twice"):
        read_observed_series(path, "daily")


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("01/02/2020", "is not an ISO date"),
        ("2020/01/02", "is not an ISO date"),
        ("20200102", "is not an ISO date"),
        ("2020-1-2", "is not an ISO date"),
        ("2020-01-02 00:00:00", "is not an ISO date"),
        ("2020-02-30", "is not a valid date"),
        ("2019-02-29", "is not a valid date"),
    ],
)
def test_bad_dates_raise_with_line(write_csv: WriteCsv, text: str, reason: str) -> None:
    path = write_csv("d.csv", "Date,Flow", "2020-01-01,1", f"{text},2")
    with pytest.raises(ObservedDataError, match=reason) as info:
        read_observed_series(path, "daily")
    assert info.value.line_no == 3


@pytest.mark.parametrize(
    ("token", "reason"),
    [
        ("abc", "is not a number"),
        ("1,5", "expected 2 comma-separated fields"),
        ("inf", "is not a finite number"),
        ("nan", "is not a finite number"),
    ],
)
def test_bad_flow_values_raise_with_line(write_csv: WriteCsv, token: str, reason: str) -> None:
    path = write_csv("d.csv", "Date,Flow", "2020-01-01,1", "", f"2020-01-02,{token}")
    with pytest.raises(ObservedDataError, match=reason) as info:
        read_observed_series(path, "daily")
    # The blank line 3 is skipped but still counted.
    assert info.value.line_no == 4


def test_a_negative_flow_is_a_missing_value(write_csv: WriteCsv) -> None:
    """-99 (the Weather Extractor's mark), -999 or any negative: no value that day."""
    path = write_csv(
        "d.csv", "Date,Flow", "2020-01-01,-99.0000", "2020-01-02,-999", "2020-01-03,2.5",
        "2020-01-04,-0.5", "2020-01-05,0",
    )  # fmt: skip
    series = read_observed_series(path, "daily")
    assert series.flow.isna().tolist() == [True, True, False, True, False]
    assert (series.n_missing, series.n_valid) == (3, 2)


def test_short_row_raises(write_csv: WriteCsv) -> None:
    path = write_csv("d.csv", "Date,Flow", "2020-01-01")
    with pytest.raises(ObservedDataError, match="got 1") as info:
        read_observed_series(path, "daily")
    assert info.value.line_no == 2


def test_header_only_file_raises(write_csv: WriteCsv) -> None:
    path = write_csv("d.csv", "Date,Flow")
    with pytest.raises(ObservedDataError, match="no data rows") as info:
        read_observed_series(path, "daily")
    assert info.value.line_no == 0
    assert str(info.value) == f"{path}: no data rows after the header"


def test_empty_file_raises(tmp_path: Path) -> None:
    path = tmp_path / "d.csv"
    path.write_bytes(b"")
    with pytest.raises(ObservedDataError, match="empty file"):
        read_observed_series(path, "daily")


def test_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(ObservedDataError, match="file not found") as info:
        read_observed_series(tmp_path / "nope.csv", "daily")
    assert info.value.line_no == 0


def test_unknown_timestep_raises(mini_obs: Path) -> None:
    with pytest.raises(ValueError, match="timestep must be one of"):
        read_observed_series(mini_obs / "cha002_obs_daily_11110000.csv", "weekly")  # type: ignore[arg-type]
