"""Query contract of :class:`OutputSeries` and :func:`pivot_objects`."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import pandas as pd
import pytest

from swatplus_studio.parser.outputs import OutputSeries, SeriesAccessor, pivot_objects
from tests.parser._series_files import (
    AQUIFER,
    SDMORPH,
    Obj,
    daily_dates,
    rows_for,
    unit_label,
    write_txt,
)

GAUGES = ["cha033", "cha073", "cha079", "cha194"]
_CHANNELS = tuple(Obj(i, 100 + i, f"cha{i:03d}") for i in range(1, 201))


@pytest.fixture
def series(tmp_path: Path) -> OutputSeries:
    """200 channels x 10 days from 1980-02-25 (crosses Feb 29)."""
    rows = rows_for(daily_dates(date(1980, 2, 25), 10), _CHANNELS, SDMORPH)
    write_txt(tmp_path / "channel_sdmorph_day.txt", SDMORPH, rows)
    accessor = SeriesAccessor(tmp_path, csvout=False, cache_dir=tmp_path / "cache")
    result = accessor.get("channel_sdmorph_day")
    assert result is not None
    return result


def test_objects_only(series: OutputSeries) -> None:
    df = series.query(variables=["flo_out"], objects=["cha002"])
    assert list(df.columns) == ["date", "name", "unit", "gis_id", "flo_out"]
    assert len(df) == 10
    assert pd.api.types.is_datetime64_dtype(df["date"])
    assert set(df["name"]) == {"cha002"}
    assert df["unit"].tolist() == [2] * 10
    assert df["gis_id"].tolist() == [102] * 10
    assert df["flo_out"].tolist() == [20.0 + k for k in range(10)]


def test_date_range_only_is_inclusive(series: OutputSeries) -> None:
    df = series.query(variables=["flo_out"], date_range=(date(1980, 2, 28), date(1980, 3, 1)))
    assert sorted({d.date() for d in df["date"]}) == [
        date(1980, 2, 28),
        date(1980, 2, 29),
        date(1980, 3, 1),
    ]
    assert len(df) == 3 * 200


def test_objects_and_date_range(series: OutputSeries) -> None:
    df = series.query(
        variables=["flo_out", "width"],
        objects=["cha010", "cha001"],
        date_range=(datetime(1980, 3, 1, 12), date(1980, 3, 5)),
    )
    assert list(df.columns) == ["date", "name", "unit", "gis_id", "flo_out", "width"]
    assert df["name"].tolist() == ["cha001"] * 5 + ["cha010"] * 5
    assert df["date"].min() == pd.Timestamp(1980, 3, 1)


def test_four_gauges_in_one_call_sorted_by_name_then_date(series: OutputSeries) -> None:
    df = series.query(variables=["flo_out"], objects=list(reversed(GAUGES)))
    assert sorted(set(df["name"])) == GAUGES
    assert df.groupby("name").size().to_dict() == dict.fromkeys(GAUGES, 10)
    expected = df.sort_values(["name", "date"], ignore_index=True)
    pd.testing.assert_frame_equal(df, expected)
    cha073 = df[df["name"] == "cha073"]
    assert cha073["flo_out"].tolist() == [730.0 + k for k in range(10)]


def test_pivot_objects(series: OutputSeries) -> None:
    df = series.query(variables=["flo_out", "width"], objects=GAUGES)
    wide = pivot_objects(df, "flo_out")
    assert list(wide.columns) == GAUGES
    assert wide.index.name == "date"
    assert len(wide) == 10
    assert wide.loc[pd.Timestamp(1980, 2, 29), "cha194"] == 1944.0
    assert wide.attrs["units"] == {"flo_out": unit_label("flo_out")}
    assert wide.attrs["source_path"] == df.attrs["source_path"]
    with pytest.raises(ValueError, match="not a variable of this frame"):
        pivot_objects(df, "name")
    with pytest.raises(ValueError, match="not a variable of this frame"):
        pivot_objects(df, "peakr")


def test_attrs(series: OutputSeries) -> None:
    df = series.query(variables=["width", "flo_out"], objects=["cha001"])
    assert df.attrs["source_path"] == str(series.path)
    assert df.attrs["title"] == series.title
    assert df.attrs["units"] == {"width": unit_label("width"), "flo_out": unit_label("flo_out")}


@pytest.mark.parametrize("variables", [[], ()])
def test_variables_required(series: OutputSeries, variables: list[str]) -> None:
    with pytest.raises(ValueError, match="at least one variable"):
        series.query(variables=variables, objects=["cha001"])


def test_variables_missing_keyword_is_a_type_error(series: OutputSeries) -> None:
    with pytest.raises(TypeError):
        series.query(objects=["cha001"])  # type: ignore[call-arg]


def test_a_bare_string_is_not_a_list(series: OutputSeries) -> None:
    with pytest.raises(TypeError, match="not a string"):
        series.query(variables="flo_out", objects=["cha001"])
    with pytest.raises(TypeError, match="not a string"):
        series.query(variables=["flo_out"], objects="cha001")


def test_neither_filter_raises(series: OutputSeries) -> None:
    with pytest.raises(
        ValueError, match="query needs objects or date_range in addition to variables"
    ):
        series.query(variables=["flo_out"])


def test_unknown_variable_lists_available(series: OutputSeries) -> None:
    with pytest.raises(ValueError, match=r"unknown variable\(s\) \['flow'\].*available: .*flo_out"):
        series.query(variables=["flo_out", "flow"], objects=["cha001"])


def test_key_columns_and_repeats_are_rejected(series: OutputSeries) -> None:
    with pytest.raises(ValueError, match="always returned"):
        series.query(variables=["name"], objects=["cha001"])
    with pytest.raises(ValueError, match="repeat"):
        series.query(variables=["flo_out", "flo_out"], objects=["cha001"])


def test_unknown_object_raises_naming_it(series: OutputSeries) -> None:
    with pytest.raises(ValueError, match=r"unknown object\(s\) \['cha999', 'CHA001'\]"):
        series.query(variables=["flo_out"], objects=["cha001", "cha999", "CHA001"])
    with pytest.raises(ValueError, match="objects is empty"):
        series.query(variables=["flo_out"], objects=[])


def test_reversed_date_range_raises(series: OutputSeries) -> None:
    with pytest.raises(ValueError, match="starts after it ends"):
        series.query(variables=["flo_out"], date_range=(date(1980, 3, 2), date(1980, 3, 1)))


def test_objects_present_and_date_span(series: OutputSeries) -> None:
    assert series.objects_present() == tuple(c.name for c in _CHANNELS)
    assert series.date_span() == (date(1980, 2, 25), date(1980, 3, 5))


def test_aquifer_flo_cha_for_two_aquifers_over_a_window(tmp_path: Path) -> None:
    aquifers = (Obj(1, 11, "aqu0011"), Obj(2, 12, "aqu0012"), Obj(3, 13, "aqu0013"))
    rows = rows_for(daily_dates(date(1990, 12, 28), 8), aquifers, AQUIFER)
    write_txt(tmp_path / "aquifer_day.txt", AQUIFER, rows)
    accessor = SeriesAccessor(tmp_path, csvout=False, cache_dir=tmp_path / "cache")
    aquifer = accessor.get("aquifer_day")
    assert aquifer is not None
    df = aquifer.query(
        variables=["flo_cha", "flo"],
        objects=["aqu0013", "aqu0011"],
        date_range=(date(1990, 12, 30), date(1991, 1, 2)),
    )
    assert df["name"].tolist() == ["aqu0011"] * 4 + ["aqu0013"] * 4
    assert df["flo_cha"].tolist() == [12.0, 13.0, 14.0, 15.0, 32.0, 33.0, 34.0, 35.0]
    assert df["gis_id"].tolist() == [11] * 4 + [13] * 4
    assert pivot_objects(df, "flo_cha").columns.tolist() == ["aqu0011", "aqu0013"]
