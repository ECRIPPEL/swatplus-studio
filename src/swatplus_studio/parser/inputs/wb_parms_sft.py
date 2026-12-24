"""Parser for ``wb_parms.sft`` — water-balance soft-calibration parameters.

Title line, then a single integer count of rows, then the header
``name chg_typ neg pos lo up``. Each row names a parameter the
soft-calibration engine may nudge, the change type (``pctchg``,
``abschg``, ``absval``), allowed negative/positive deltas, and the
hard lower/upper bounds.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict

from swatplus_studio.parser._base import (
    Line,
    LineReader,
    ParseError,
    expect_tokens,
    parse_count_line,
    parse_float,
    read_declared,
)
from swatplus_studio.parser.models import ParsedFile, RowsByName

_FILE = "wb_parms.sft"
# SWAT+ reads exactly the declared number of rows.
_COUNT_SOURCE_REF = (
    "https://github.com/swat-model/swatplus/blob/62.0.1/src/ls_read_parms_cal.f90#L26-L37"
)
_FLOAT_FIELDS: tuple[str, ...] = ("neg", "pos", "lo", "up")
_HEADER: tuple[str, ...] = ("name", "chg_typ", *_FLOAT_FIELDS)
_EXPECTED_TOKENS = len(_HEADER)


class WbParmsSftRow(BaseModel):
    """One water-balance soft-calibration parameter entry."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    chg_typ: str
    neg: float
    pos: float
    lo: float
    up: float


class WbParmsSft(ParsedFile, RowsByName):
    """Contents of a ``wb_parms.sft`` file."""

    rows: tuple[WbParmsSftRow, ...]


def parse_wb_parms_sft(path: Path) -> WbParmsSft:
    """Parse a ``wb_parms.sft`` file into a :class:`WbParmsSft` model."""
    reader = LineReader(path)
    title = reader.next().text
    count_line = reader.next()
    expected_count = parse_count_line(count_line, path=path, field="row count")
    expect_tokens(reader.next(), _HEADER, path=path)

    rows = read_declared(
        reader,
        expected_count,
        lambda r: _parse_row(r.next(), path=path),
        count_line=count_line,
        noun="rows",
        file=_FILE,
        source_ref=_COUNT_SOURCE_REF,
    )
    return WbParmsSft(source_path=path, title=title, rows=rows)


def _parse_row(line: Line, *, path: Path) -> WbParmsSftRow:
    if len(line.tokens) != _EXPECTED_TOKENS:
        raise ParseError(
            path,
            line.line_no,
            f"expected {_EXPECTED_TOKENS} tokens, got {len(line.tokens)}",
        )
    ln = line.line_no
    name = line.tokens[0]
    chg_typ = line.tokens[1]
    float_values = {
        field: parse_float(line.tokens[i + 2], path=path, line_no=ln, field=field)
        for i, field in enumerate(_FLOAT_FIELDS)
    }
    return WbParmsSftRow(name=name, chg_typ=chg_typ, **float_values)
