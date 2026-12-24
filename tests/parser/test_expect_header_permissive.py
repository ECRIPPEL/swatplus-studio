"""Unit tests for :func:`swatplus_studio.parser._base.expect_header_permissive`."""

from __future__ import annotations

from pathlib import Path

import pytest

from swatplus_studio.parser._base import Line, ParseError, expect_header_permissive


def _line(header: str) -> Line:
    return Line(line_no=2, text=header, tokens=tuple(header.split()))


def test_exact_match_populates_idx_map_and_empty_unknowns() -> None:
    idx, unknowns = expect_header_permissive(
        _line("a b c"),
        ("a", "b", "c"),
        path=Path("dummy"),
    )
    assert idx == {"a": 0, "b": 1, "c": 2}
    assert unknowns == ()


def test_extra_column_returned_in_unknowns_with_position() -> None:
    idx, unknowns = expect_header_permissive(
        _line("a b extra c"),
        ("a", "b", "c"),
        path=Path("dummy"),
    )
    assert idx == {"a": 0, "b": 1, "c": 3}
    assert unknowns == (("extra", 2),)


def test_multiple_extra_columns_preserve_header_order() -> None:
    idx, unknowns = expect_header_permissive(
        _line("x a y b z c"),
        ("a", "b", "c"),
        path=Path("dummy"),
    )
    assert idx == {"a": 1, "b": 3, "c": 5}
    assert unknowns == (("x", 0), ("y", 2), ("z", 4))


def test_missing_required_column_raises() -> None:
    with pytest.raises(ParseError, match="missing expected column"):
        expect_header_permissive(
            _line("a c"),
            ("a", "b", "c"),
            path=Path("dummy"),
        )


def test_missing_required_column_raises_with_extras_present() -> None:
    """Extras don't satisfy a missing required column."""
    with pytest.raises(ParseError, match=r"missing expected column\(s\) \['b'\]"):
        expect_header_permissive(
            _line("a extra c"),
            ("a", "b", "c"),
            path=Path("dummy"),
        )


def test_case_insensitive_match() -> None:
    idx, unknowns = expect_header_permissive(
        _line("A B C"),
        ("a", "b", "c"),
        path=Path("dummy"),
    )
    assert idx == {"a": 0, "b": 1, "c": 2}
    assert unknowns == ()


def test_column_order_in_file_preserved_via_index_map() -> None:
    """Expected order differs from actual order — idx_map reflects actual positions."""
    idx, unknowns = expect_header_permissive(
        _line("c a b"),
        ("a", "b", "c"),
        path=Path("dummy"),
    )
    assert idx == {"a": 1, "b": 2, "c": 0}
    assert unknowns == ()


def test_alias_maps_to_expected_name() -> None:
    """Another writer's label for the same column is reported under our name."""
    idx, unknowns = expect_header_permissive(
        _line("pet rtu_wq cn"),
        ("pet", "swift_out", "cn"),
        path=Path("dummy"),
        aliases={"swift_out": ("rtu_wq",)},
    )
    assert idx == {"pet": 0, "swift_out": 1, "cn": 2}
    assert unknowns == ()


def test_optional_column_may_be_absent() -> None:
    idx, unknowns = expect_header_permissive(
        _line("a c"),
        ("a", "b", "c"),
        path=Path("dummy"),
        optional=("b",),
    )
    assert idx == {"a": 0, "c": 1}
    assert unknowns == ()


def test_description_must_be_last() -> None:
    """A column after ``description`` would be swallowed into its free text."""
    with pytest.raises(ParseError, match=r"'description' must be the last header column") as exc:
        expect_header_permissive(
            _line("name a description extra"),
            ("name", "a", "description"),
            path=Path("dummy"),
        )
    assert exc.value.line_no == 2
    assert "['extra']" in str(exc.value)


def test_extra_column_before_description_is_unknown() -> None:
    idx, unknowns = expect_header_permissive(
        _line("name a extra description"),
        ("name", "a", "description"),
        path=Path("dummy"),
    )
    assert idx == {"name": 0, "a": 1, "description": 3}
    assert unknowns == (("extra", 2),)


def test_trailing_none_allows_description_mid_header() -> None:
    """``cntable.lum`` has a one-token description followed by two labels."""
    idx, _ = expect_header_permissive(
        _line("name description treat"),
        ("name", "description", "treat"),
        path=Path("dummy"),
        trailing=None,
    )
    assert idx == {"name": 0, "description": 1, "treat": 2}
