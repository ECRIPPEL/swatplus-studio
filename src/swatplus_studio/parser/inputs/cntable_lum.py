"""Parser for ``cntable.lum`` — SWAT+ curve-number lookup table.

One row per land-use / soil-cover / condition combination (e.g.
``fal_bare``), referenced from ``landuse.lum.cn2``. Four CN values
(one per hydrologic soil group A/B/C/D) plus three short string
labels for description / treatment / condition-cover.

All rows in SWAT+ writers are exactly 8 whitespace-separated tokens:
``name``, 4 floats, and 3 single-token string labels. ``cond_cov`` is
often ``----`` for rows where a condition class does not apply; the
parser keeps it verbatim.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict

from swatplus_studio.parser._base import (
    Line,
    LineReader,
    ParseError,
    expect_header_permissive,
    parse_float,
    parse_nullable_str,
    record_unknown_columns,
)
from swatplus_studio.parser.models import ParsedFile, RowsByName

_FLOAT_FIELDS: tuple[str, ...] = ("cn_a", "cn_b", "cn_c", "cn_d")
_HEADER: tuple[str, ...] = ("name", *_FLOAT_FIELDS, "description", "treat", "cond_cov")
_FILE = "cntable.lum"


class CnTableLumRow(BaseModel):
    """A single curve-number lookup entry."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    cn_a: float
    cn_b: float
    cn_c: float
    cn_d: float
    description: str | None
    treat: str
    cond_cov: str


class CnTableLum(ParsedFile, RowsByName):
    """Contents of a ``cntable.lum`` file."""

    rows: tuple[CnTableLumRow, ...]


def parse_cntable_lum(path: Path) -> CnTableLum:
    """Parse a ``cntable.lum`` file into a :class:`CnTableLum` model."""
    reader = LineReader(path)
    title = reader.next().text
    header_line = reader.next()
    # Here ``description`` is one token followed by two more labels, so
    # it is not a trailing free-text column: every row has exactly one
    # token per header column.
    idx_map, unknowns = expect_header_permissive(header_line, _HEADER, path=path, trailing=None)
    width = len(header_line.tokens)

    rows: list[CnTableLumRow] = []
    first_row: Line | None = None
    while not reader.eof():
        line = reader.next()
        if first_row is None:
            first_row = line
        rows.append(_parse_row(line, idx_map=idx_map, width=width, path=path))
    record_unknown_columns(unknowns, first_row, file=_FILE)
    return CnTableLum(source_path=path, title=title, rows=tuple(rows))


def _parse_row(line: Line, *, idx_map: dict[str, int], width: int, path: Path) -> CnTableLumRow:
    tokens = line.tokens
    if len(tokens) != width:
        raise ParseError(
            path,
            line.line_no,
            f"expected {width} tokens, got {len(tokens)}",
        )
    values = {
        field: parse_float(tokens[idx_map[field]], path=path, line_no=line.line_no, field=field)
        for field in _FLOAT_FIELDS
    }
    return CnTableLumRow(
        name=tokens[idx_map["name"]],
        description=parse_nullable_str(tokens[idx_map["description"]]),
        treat=tokens[idx_map["treat"]],
        cond_cov=tokens[idx_map["cond_cov"]],
        **values,
    )
