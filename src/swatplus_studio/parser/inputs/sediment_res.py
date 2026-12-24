"""Parser for ``sediment.res`` — reservoir sediment parameters.

One row per named parameter set referenced from ``reservoir.res`` or
``wetland.wet``'s ``sed`` column. 7-column flat table: ``name`` + 6
floats describing sediment amount, median particle diameter, carbon
fraction, bulk density, and settling parameters.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict

from swatplus_studio.parser._base import (
    Line,
    ParseError,
    parse_float,
    read_table,
)
from swatplus_studio.parser.models import ParsedFile, RowsByName

_FLOAT_FIELDS: tuple[str, ...] = (
    "sed_amt",
    "d50",
    "carbon",
    "bd",
    "sed_stl",
    "stl_vel",
)
_HEADER: tuple[str, ...] = ("name", *_FLOAT_FIELDS)
_EXPECTED_TOKENS = len(_HEADER)


class SedimentResRow(BaseModel):
    """Reservoir sediment parameters for one named set."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    sed_amt: float
    d50: float
    carbon: float
    bd: float
    sed_stl: float
    stl_vel: float


class SedimentRes(ParsedFile, RowsByName):
    """Contents of a ``sediment.res`` file."""

    rows: tuple[SedimentResRow, ...]


def parse_sediment_res(path: Path) -> SedimentRes:
    """Parse a ``sediment.res`` file into a :class:`SedimentRes` model."""
    title, rows = read_table(
        path,
        _HEADER,
        lambda line, _idx: _parse_row(line, path=path),
        file=path.name,
        strict=True,
    )
    return SedimentRes(source_path=path, title=title, rows=rows)


def _parse_row(line: Line, *, path: Path) -> SedimentResRow:
    if len(line.tokens) != _EXPECTED_TOKENS:
        raise ParseError(
            path,
            line.line_no,
            f"expected {_EXPECTED_TOKENS} tokens, got {len(line.tokens)}",
        )
    ln = line.line_no
    name = line.tokens[0]
    float_values = {
        field: parse_float(line.tokens[i + 1], path=path, line_no=ln, field=field)
        for i, field in enumerate(_FLOAT_FIELDS)
    }
    return SedimentResRow(name=name, **float_values)
