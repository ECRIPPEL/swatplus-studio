"""Tests for :mod:`swatplus_studio.observed.et`: observed monthly ET by landscape unit."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from swatplus_studio.observed import ObservedDataError
from swatplus_studio.observed.et import EtSource, et_sources, read_et_lsu

_WEATHER_EXTRACTOR = (
    "lsu,date,modis_et_mm,modis_pet_mm,modis_valid_fraction,openet_et_mm,openet_valid_fraction\n"
    "11,2003-01-01,95.2,140.1,0.98,,\n"
    "12,2003-01-01,88.7,138.4,1.00,90.0,1.0\n"
    "11,2003-02-01,70.0,120.0,0.30,,\n"
    "12,2003-02-01,,120.0,0.90,80.0,0.9\n"
)


def test_sources_come_from_the_header(tmp_path: Path) -> None:
    path = tmp_path / "et.csv"
    path.write_text(_WEATHER_EXTRACTOR)
    assert et_sources(path) == (
        EtSource("modis", "modis_et_mm", "modis_valid_fraction"),
        EtSource("openet", "openet_et_mm", "openet_valid_fraction"),
    )
    path.write_text("LSUID,date,openet_et_mm,et_mm\n11,2003-01-01,1,2\n")
    assert [s.name for s in et_sources(path)] == ["et", "openet"]  # a plain et_mm first


def test_months_seen_over_less_than_half_of_the_lsu_are_left_out(tmp_path: Path) -> None:
    path = tmp_path / "et.csv"
    path.write_text(_WEATHER_EXTRACTOR)
    modis = read_et_lsu(path, value="modis_et_mm", coverage="modis_valid_fraction")
    assert modis.to_dict("records") == [
        {"lsu": 11, "month": pd.Timestamp("2003-01-01"), "et_mm": 95.2},
        {"lsu": 12, "month": pd.Timestamp("2003-01-01"), "et_mm": 88.7},
    ]
    assert len(read_et_lsu(path, value="modis_et_mm")) == 3  # without coverage, only the gap goes
    openet = read_et_lsu(path, value="openet_et_mm", coverage="openet_valid_fraction")
    assert list(openet["et_mm"]) == [90.0, 80.0]


def test_lsu_names_months_and_year_month_columns(tmp_path: Path) -> None:
    path = tmp_path / "et.csv"
    path.write_text("lsu_id,date,et_mm\nrtu0011,2003-01,50\nRTU012,2003-01-15,60\n")
    et = read_et_lsu(path)
    assert list(et["lsu"]) == [11, 12]
    assert list(et["month"]) == [pd.Timestamp("2003-01-01")] * 2
    path.write_text("lsu,year,month,et_mm\n11,2003,2,40\n")
    assert read_et_lsu(path)["month"].tolist() == [pd.Timestamp("2003-02-01")]


@pytest.mark.parametrize(
    ("text", "match"),
    [
        ("subbasin,date,et_mm\n1,2003-01-01,1\n", "no lsu column"),
        ("lsu,et_mm\n11,1\n", "no date column"),
        ("lsu,date,pet_mm\n11,2003-01-01,1\n", "no ET column"),
        ("lsu,date,et_mm\ncha011,2003-01-01,1\n", "not an LSUID"),
        ("lsu,date,et_mm\n11,2003-13-01,1\n", "not a date"),
        ("lsu,date,et_mm\n11,03/01/2003,1\n", "not a month"),
        ("lsu,date,et_mm\n11,2003-01-01,1\n11,2003-01-20,2\n", "already on line 2"),
        ("lsu,date,et_mm\n11,2003-01-01,-1\n", "negative et_mm"),
        ("lsu,date,et_mm\n11,2003-01-01,\n", "no months with a et_mm value"),
    ],
)
def test_bad_files_say_what_is_wrong(tmp_path: Path, text: str, match: str) -> None:
    path = tmp_path / "et.csv"
    path.write_text(text)
    with pytest.raises(ObservedDataError, match=match):
        read_et_lsu(path)


def test_a_missing_value_column_is_named(tmp_path: Path) -> None:
    path = tmp_path / "et.csv"
    path.write_text(_WEATHER_EXTRACTOR)
    with pytest.raises(ObservedDataError, match="no column 'et_mm'"):
        read_et_lsu(path)
