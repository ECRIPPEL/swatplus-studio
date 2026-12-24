"""Parser for ``cal_parms.cal`` — master calibratable-parameter registry.

One row per parameter the SWAT+ calibration engine is allowed to touch.
File starts with the usual title line, then a single integer count of
rows, then the header ``name obj_typ abs_min abs_max units``. Each row
declares the parameter's name, the object class it applies to (``hru``,
``sol``, ``aqu``, ...), the absolute legal range (``abs_min``,
``abs_max``), and a units label (may be the literal ``null``).

Some files write the two limits without a blank between them when
``abs_max`` fills its whole field (``pst_solub  pst
0.0000011000000.00000  mg/L``). SWAT+ reads each row list-directed, so
it takes the pair as one value it cannot read. The parser splits the
pair by its decimals and records the row as drift, so the setup check
can point at it.
"""

from __future__ import annotations

import re
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from swatplus_studio.diagnostics.drift import DriftRecord, record_drift
from swatplus_studio.parser._base import (
    Line,
    LineReader,
    ParseError,
    expect_tokens,
    parse_count_line,
    parse_float,
    parse_nullable_str,
    read_declared,
)
from swatplus_studio.parser.models import ParsedFile, RowsByName

_FILE = "cal_parms.cal"
# SWAT+ reads exactly the declared number of rows.
_COUNT_SOURCE_REF = (
    "https://github.com/swat-model/swatplus/blob/62.0.1/src/cal_parm_read.f90#L33-L44"
)
_HEADER: tuple[str, ...] = ("name", "obj_typ", "abs_min", "abs_max", "units")
_EXPECTED_TOKENS = len(_HEADER)
# Each row is one list-directed read into a five-member type.
_ROW_SOURCE_REF = "https://github.com/swat-model/swatplus/blob/62.0.1/src/cal_parm_read.f90"
# Drift column of a row whose two limits are written without a blank; the
# setup.cal_parms.fused_limits rule looks for it.
_FUSED_LIMITS_COLUMN = "abs_min abs_max"
_FIXED_POINT = re.compile(r"[+-]?\d+\.\d+")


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
    tokens = line.tokens
    ln = line.line_no
    if len(tokens) == _EXPECTED_TOKENS - 1:
        pair = _split_fused_limits(tokens[2])
        if pair is not None:
            tokens = (tokens[0], tokens[1], *pair, tokens[3])
            record_drift(
                DriftRecord(
                    file=_FILE,
                    column=_FUSED_LIMITS_COLUMN,
                    observed=f"{tokens[0]} (line {ln}): {line.tokens[2]}",
                    expected_by_fortran=(
                        "abs_min and abs_max as two values with a blank or comma between them "
                        "(one list-directed read per row)"
                    ),
                    category="tool_bug",
                    source_ref=_ROW_SOURCE_REF,
                )
            )
    if len(tokens) != _EXPECTED_TOKENS:
        raise ParseError(
            path,
            ln,
            f"expected {_EXPECTED_TOKENS} tokens, got {len(tokens)}",
        )
    name = tokens[0]
    obj_typ = tokens[1]
    abs_min = parse_float(tokens[2], path=path, line_no=ln, field="abs_min")
    abs_max = parse_float(tokens[3], path=path, line_no=ln, field="abs_max")
    units = parse_nullable_str(tokens[4])
    return CalParmsCalRow(name=name, obj_typ=obj_typ, abs_min=abs_min, abs_max=abs_max, units=units)


def _split_fused_limits(token: str) -> tuple[str, str] | None:
    """Split two fixed-point numbers written without a blank, or None.

    Both limits come from one fixed format, so they carry the same
    number of decimals: ``0.0000011000000.00000`` is ``0.00000`` and
    ``11000000.00000``.
    """
    if token.count(".") != 2:
        return None
    decimals = len(token) - token.rindex(".") - 1
    cut = token.index(".") + 1 + decimals
    first, second = token[:cut], token[cut:]
    if _FIXED_POINT.fullmatch(first) and _FIXED_POINT.fullmatch(second):
        return first, second
    return None
