"""Tests for ``swatplus_studio.parser.outputs.hru_ls_aa``."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from swatplus_studio.parser.outputs.hru_ls_aa import parse_hru_ls_aa


def test_parse_minimal(minimal_project: Path) -> None:
    df = parse_hru_ls_aa(minimal_project / "hru_ls_aa.txt")
    assert isinstance(df, pd.DataFrame)
    assert len(df) == 2
    assert len(df.columns) == 22


def test_parse_uru(uru_project: Path) -> None:
    df = parse_hru_ls_aa(uru_project / "hru_ls_aa.txt")
    assert len(df) > 10_000
    assert df["sedyld"].notna().all()
