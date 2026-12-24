"""Tests for ``swatplus_studio.parser.outputs.reservoir_aa``."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from swatplus_studio.parser.outputs.reservoir_aa import parse_reservoir_aa


def test_parse_minimal(minimal_project: Path) -> None:
    df = parse_reservoir_aa(minimal_project / "reservoir_aa.txt")
    assert isinstance(df, pd.DataFrame)
    assert len(df) == 1
    assert len(df.columns) == 65
    # Three null separators deduped to null, null_2, null_3.
    assert "null" in df.columns
    assert "null_2" in df.columns
    assert "null_3" in df.columns
    assert df.iloc[0]["name"] == "res1"


def test_parse_uru(uru_project: Path) -> None:
    df = parse_reservoir_aa(uru_project / "reservoir_aa.txt")
    assert len(df) >= 1
    assert df["flo_in"].notna().all()
