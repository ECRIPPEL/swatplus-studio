"""Tests for the ``basin_sd_cha_aa.txt`` and ``recall_aa.txt`` readers."""

from __future__ import annotations

from pathlib import Path

import pytest

from swatplus_studio.parser.outputs import parse_basin_sd_cha_aa, parse_recall_aa
from swatplus_studio.parser.outputs._base import OutputParseError
from swatplus_studio.parser.outputs.basin_sd_cha_aa import COLUMNS

TITLE = " TestBasin SWAT+ 2026-01-16 MODULAR Rev 2026.61.0.2.61"
RECALL_HEADER = "jday mon day yr name type flo sed orgn sedp no3 solp chla nh3 no2"


def test_basin_channels_read_the_channel_header_without_water_temp(tmp_path: Path) -> None:
    header = " ".join(COLUMNS)
    values = " ".join(["365", "12", "31", "2001", "1", "1", "basin"] + ["1.5"] * (len(COLUMNS) - 7))
    path = tmp_path / "basin_sd_cha_aa.txt"
    path.write_text(f"{TITLE}\n{header}\nunits\n{values}\n", encoding="utf-8")
    frame = parse_basin_sd_cha_aa(path)
    assert len(frame) == 1
    assert frame.loc[0, "sed_out"] == 1.5
    assert "water_temp" not in frame.columns


def test_recall_with_no_object_is_an_empty_frame(tmp_path: Path) -> None:
    path = tmp_path / "recall_aa.txt"
    path.write_text(f"{TITLE}\n{RECALL_HEADER}\nunits\n", encoding="utf-8")
    frame = parse_recall_aa(path)
    assert frame.empty
    assert list(frame.columns) == RECALL_HEADER.split()


def test_recall_rows_are_read_by_header_name(tmp_path: Path) -> None:
    rows = "365 12 31 2001 pt001 pt 0.5 10 2 1 3 0.5 0 0.1 0.2\n365 12 31 2001 inlet1 inlet 1 0 0 0 0 0 0 0 0\n"
    path = tmp_path / "recall_aa.txt"
    path.write_text(f"{TITLE}\n{RECALL_HEADER}\nunits\n{rows}", encoding="utf-8")
    frame = parse_recall_aa(path)
    assert list(frame["name"]) == ["pt001", "inlet1"]
    assert frame["flo"].sum() == 1.5
    assert frame.loc[0, "no2"] == 0.2


def test_a_recall_row_of_another_width_is_an_error(tmp_path: Path) -> None:
    path = tmp_path / "recall_aa.txt"
    path.write_text(
        f"{TITLE}\n{RECALL_HEADER}\nunits\n365 12 31 2001 pt001 pt 0.5\n", encoding="utf-8"
    )
    with pytest.raises(OutputParseError, match="7 values for the 15 header columns"):
        parse_recall_aa(path)
