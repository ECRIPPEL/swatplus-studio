"""Unit tests for :func:`swatplus_studio.parser._base.expect_tokens`."""

from __future__ import annotations

from pathlib import Path

import pytest

from swatplus_studio.parser._base import Line, ParseError, expect_tokens

_EXPECTED = ("id", "name", "gis_id", "area", "lat", "lon", "elev")


def _line(header: str) -> Line:
    return Line(line_no=2, text=header, tokens=tuple(header.split()))


def test_header_match_ignores_case() -> None:
    expect_tokens(_line("ID Name gis_id AREA lat lon elev"), _EXPECTED, path=Path("dummy"))


def test_a_renamed_column_is_named_by_position() -> None:
    with pytest.raises(ParseError) as exc:
        expect_tokens(_line("id name gis_id area lat long elev"), _EXPECTED, path=Path("dummy"))
    message = str(exc.value)
    assert "expected header of 7 columns, got 7; column 6: expected 'lon', got 'long'" in message
    assert "'gis_id'" not in message  # matching columns are not listed


def test_a_missing_column_lists_the_first_differences_and_counts_the_rest() -> None:
    with pytest.raises(ParseError) as exc:
        expect_tokens(_line("id gis_id area lat lon elev"), _EXPECTED, path=Path("dummy"))
    message = str(exc.value)
    assert message.endswith(
        "expected header of 7 columns, got 6; column 2: expected 'name', got 'gis_id'; "
        "column 3: expected 'gis_id', got 'area'; column 4: expected 'area', got 'lat' "
        "(+3 more)"
    )


def test_an_extra_column_at_the_end() -> None:
    with pytest.raises(ParseError, match="column 8: expected nothing, got 'slope'"):
        expect_tokens(
            _line("id name gis_id area lat lon elev slope"), _EXPECTED, path=Path("dummy")
        )
