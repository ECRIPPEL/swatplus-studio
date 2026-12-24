"""Tests for ``swatplus_studio.parser.outputs.hru_wb_aa``."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from swatplus_studio.parser.outputs.hru_wb_aa import parse_hru_wb_aa


def test_parse_minimal(minimal_project: Path) -> None:
    df = parse_hru_wb_aa(minimal_project / "hru_wb_aa.txt")
    assert isinstance(df, pd.DataFrame)
    assert len(df) == 2
    assert len(df.columns) == 51
    assert df["name"].tolist() == ["hru1", "hru2"]
    assert df["plant_cov"].tolist() == ["agrl", "frst"]


def test_parse_uru(uru_project: Path) -> None:
    df = parse_hru_wb_aa(uru_project / "hru_wb_aa.txt")
    assert len(df) > 10_000
    units = tuple(df.attrs["units"])
    assert "mm" in units
