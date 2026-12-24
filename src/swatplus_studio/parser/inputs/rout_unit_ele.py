"""Parser for ``rout_unit.ele`` — SWAT+ routing-unit element membership.

Expands routing-unit element tokens from ``rout_unit.def`` into one row
per member with its areal fraction and an optional delivery-ratio
reference. Each row is ``id name obj_typ obj_id frac dlr`` where ``dlr``
may be the literal ``null`` or an integer reference into ``del_ratio``
(SWAT+ writes ``0`` when no delivery-ratio applies).
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict

from swatplus_studio.parser._base import (
    Line,
    ParseError,
    parse_float,
    parse_int,
    parse_nullable_str,
    read_table,
)
from swatplus_studio.parser.models import ParsedFile, RowsByName

_HEADER: tuple[str, ...] = ("id", "name", "obj_typ", "obj_id", "frac", "dlr")
_EXPECTED_TOKENS = len(_HEADER)


class RoutUnitEleRow(BaseModel):
    """One routing-unit element-membership entry."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: int
    name: str
    obj_typ: str
    obj_id: int
    frac: float
    dlr: int | None


class RoutUnitEle(ParsedFile, RowsByName):
    """Contents of a ``rout_unit.ele`` file."""

    rows: tuple[RoutUnitEleRow, ...]


def parse_rout_unit_ele(path: Path) -> RoutUnitEle:
    """Parse a ``rout_unit.ele`` file into a :class:`RoutUnitEle` model."""
    title, rows = read_table(
        path,
        _HEADER,
        lambda line, _idx: _parse_row(line, path=path),
        file=path.name,
        strict=True,
    )
    return RoutUnitEle(source_path=path, title=title, rows=rows)


def _parse_row(line: Line, *, path: Path) -> RoutUnitEleRow:
    if len(line.tokens) != _EXPECTED_TOKENS:
        raise ParseError(
            path,
            line.line_no,
            f"expected {_EXPECTED_TOKENS} tokens, got {len(line.tokens)}",
        )
    t = line.tokens
    ln = line.line_no
    dlr_tok = parse_nullable_str(t[5])
    dlr = None if dlr_tok is None else parse_int(dlr_tok, path=path, line_no=ln, field="dlr")
    return RoutUnitEleRow(
        id=parse_int(t[0], path=path, line_no=ln, field="id"),
        name=t[1],
        obj_typ=t[2],
        obj_id=parse_int(t[3], path=path, line_no=ln, field="obj_id"),
        frac=parse_float(t[4], path=path, line_no=ln, field="frac"),
        dlr=dlr,
    )
