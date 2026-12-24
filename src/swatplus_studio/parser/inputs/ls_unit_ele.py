"""Parser for ``ls_unit.ele`` — SWAT+ landscape-unit element membership.

Expands the element-token ranges from ``ls_unit.def`` into one row per
member element with its fractional contributions at basin / subbasin /
region scales. Each row is
``id name obj_typ obj_typ_no bsn_frac sub_frac reg_frac``.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict

from swatplus_studio.parser._base import (
    Line,
    ParseError,
    parse_float,
    parse_int,
    read_table,
)
from swatplus_studio.parser.models import ParsedFile, RowsByName

_HEADER: tuple[str, ...] = (
    "id",
    "name",
    "obj_typ",
    "obj_typ_no",
    "bsn_frac",
    "sub_frac",
    "reg_frac",
)
_EXPECTED_TOKENS = len(_HEADER)


class LsUnitEleRow(BaseModel):
    """One landscape-unit element-membership entry."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: int
    name: str
    obj_typ: str
    obj_typ_no: int
    bsn_frac: float
    sub_frac: float
    reg_frac: float


class LsUnitEle(ParsedFile, RowsByName):
    """Contents of an ``ls_unit.ele`` file."""

    rows: tuple[LsUnitEleRow, ...]


def parse_ls_unit_ele(path: Path) -> LsUnitEle:
    """Parse an ``ls_unit.ele`` file into a :class:`LsUnitEle` model."""
    title, rows = read_table(
        path,
        _HEADER,
        lambda line, _idx: _parse_row(line, path=path),
        file=path.name,
        strict=True,
    )
    return LsUnitEle(source_path=path, title=title, rows=rows)


def _parse_row(line: Line, *, path: Path) -> LsUnitEleRow:
    if len(line.tokens) != _EXPECTED_TOKENS:
        raise ParseError(
            path,
            line.line_no,
            f"expected {_EXPECTED_TOKENS} tokens, got {len(line.tokens)}",
        )
    t = line.tokens
    ln = line.line_no
    return LsUnitEleRow(
        id=parse_int(t[0], path=path, line_no=ln, field="id"),
        name=t[1],
        obj_typ=t[2],
        obj_typ_no=parse_int(t[3], path=path, line_no=ln, field="obj_typ_no"),
        bsn_frac=parse_float(t[4], path=path, line_no=ln, field="bsn_frac"),
        sub_frac=parse_float(t[5], path=path, line_no=ln, field="sub_frac"),
        reg_frac=parse_float(t[6], path=path, line_no=ln, field="reg_frac"),
    )
