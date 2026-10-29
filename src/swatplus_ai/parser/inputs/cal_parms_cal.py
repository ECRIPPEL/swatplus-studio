"""Parser for ``cal_parms.cal`` — master calibratable-parameter registry.

One row per parameter the SWAT+ calibration engine is allowed to touch.
File starts with the usual title line, then a single integer count of
rows, then the header ``name obj_typ abs_min abs_max units``. Each row
declares the parameter's name, the object class it applies to (``hru``,
``sol``, ``aqu``, ...), the absolute legal range (``abs_min``,
``abs_max``), and a units label (may be the literal ``null``).
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict

from swatplus_ai.parser._base import (
    Line,
    LineReader,
    ParseError,
    expect_tokens,
    parse_count_line,
    parse_float,
    parse_nullable_str,
    read_declared,
)
from swatplus_ai.parser.models import ParsedFile, RowsByName

_FILE = "cal_parms.cal"
# SWAT+ reads exactly the declared number of rows.
_COUNT_SOURCE_REF = (
    "https://github.com/swat-model/swatplus/blob/62.0.1/src/cal_parm_read.f90#L33-L44"
)
_HEADER: tuple[str, ...] = ("name", "obj_typ", "abs_min", "abs_max", "units")
_EXPECTED_TOKENS = len(_HEADER)


class CalParmsCalRow(BaseModel):
    """One calibratable-parameter registry entry."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    obj_typ: str
    abs_min: float
    abs_max: float
    units: str | None


class CalParmsCal(ParsedFile, RowsByName):
    """Contents of a ``cal_parms.cal`` file."""

    rows: tuple[CalParmsCalRow, ...]


def parse_cal_parms_cal(path: Path) -> CalParmsCal:
    """Parse a ``cal_parms.cal`` file into a :class:`CalParmsCal` model."""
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
    return CalParmsCal(source_path=path, title=title, rows=rows)


def _parse_row(line: Line, *, path: Path) -> CalParmsCalRow:
    if len(line.tokens) != _EXPECTED_TOKENS:
        raise ParseError(
            path,
            line.line_no,
            f"expected {_EXPECTED_TOKENS} tokens, got {len(line.tokens)}",
        )
    ln = line.line_no
    name = line.tokens[0]
    obj_typ = line.tokens[1]
    abs_min = parse_float(line.tokens[2], path=path, line_no=ln, field="abs_min")
    abs_max = parse_float(line.tokens[3], path=path, line_no=ln, field="abs_max")
    units = parse_nullable_str(line.tokens[4])
    return CalParmsCalRow(name=name, obj_typ=obj_typ, abs_min=abs_min, abs_max=abs_max, units=units)
