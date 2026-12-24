"""Tests for ``swatplus_studio.parser.outputs.channel_sd_aa``."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from swatplus_studio.parser.outputs._base import OutputParseError
from swatplus_studio.parser.outputs.channel_sd_aa import parse_channel_sd_aa


def test_parse_minimal(minimal_project: Path) -> None:
    df = parse_channel_sd_aa(minimal_project / "channel_sd_aa.txt")
    assert isinstance(df, pd.DataFrame)
    assert len(df) == 1
    # 66 columns with three null separators deduped to null, null_2, null_3
    assert len(df.columns) == 66
    assert "null" in df.columns
    assert "null_2" in df.columns
    assert "null_3" in df.columns
    assert df.iloc[0]["flo_out"] == pytest.approx(480.0)


def test_parse_uru(uru_project: Path) -> None:
    df = parse_channel_sd_aa(uru_project / "channel_sd_aa.txt")
    assert len(df) > 100
    assert df["flo_in"].notna().all()
    assert df["flo_out"].notna().all()


@pytest.mark.parametrize("extra", [-1, 1, 3])
def test_row_width_differing_from_header_raises(tmp_path: Path, extra: int) -> None:
    # ``sd_channel_output.f90`` writes one token per header column and
    # nothing after them, so any other width is a malformed row: raise
    # with path and line instead of padding or dropping values.
    from swatplus_studio.parser.outputs.channel_sd_aa import COLUMNS

    p = tmp_path / "channel_sd_aa.txt"
    good_row = " ".join(["0"] * len(COLUMNS))
    bad_row = " ".join(["0"] * (len(COLUMNS) + extra))
    content = (
        "title line\n"
        + " ".join(COLUMNS)
        + "\n"
        + " ".join(["-"] * len(COLUMNS))
        + "\n"
        + good_row
        + "\n"
        + bad_row
        + "\n"
    )
    p.write_text(content)
    width = len(COLUMNS) + extra
    with pytest.raises(
        OutputParseError, match=rf"row has {width} token\(s\); expected 66 "
    ) as info:
        parse_channel_sd_aa(p)
    assert info.value.path == p
    assert info.value.line_no == 5
