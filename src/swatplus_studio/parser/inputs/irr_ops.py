"""Parser for ``irr.ops`` — SWAT+ irrigation-operation parameter DB.

One row per irrigation method (e.g. ``sprinkler_med``), referenced
from ``irrigate`` scheduled-ops and from auto-irrigation rules.

Columns: ``name``, 7 floats (``amt_mm``, ``eff_frac``, ``sumq_frac``,
``dep_sub``, ``salt_ppm``, ``no3_ppm``, ``po4_ppm``), optional trailing
``description``.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict

from swatplus_studio.parser._base import (
    Line,
    parse_float,
    parse_trailing_text,
    read_table,
)
from swatplus_studio.parser.models import ParsedFile, RowsByName

_FLOAT_FIELDS: tuple[str, ...] = (
    "amt_mm",
    "eff_frac",
    "sumq_frac",
    "dep_sub",
    "salt_ppm",
    "no3_ppm",
    "po4_ppm",
)
_HEADER: tuple[str, ...] = ("name", *_FLOAT_FIELDS, "description")
_FILE = "irr.ops"


class IrrOpsRow(BaseModel):
    """Parameters for a single irrigation operation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    amt_mm: float
    eff_frac: float
    sumq_frac: float
    dep_sub: float
    salt_ppm: float
    no3_ppm: float
    po4_ppm: float
    description: str | None


class IrrOps(ParsedFile, RowsByName):
    """Contents of an ``irr.ops`` file."""

    rows: tuple[IrrOpsRow, ...]


def parse_irr_ops(path: Path) -> IrrOps:
    """Parse an ``irr.ops`` file into an :class:`IrrOps` model."""
    title, rows = read_table(
        path,
        _HEADER,
        lambda line, idx_map: _parse_row(line, idx_map=idx_map, path=path),
        file=_FILE,
    )
    return IrrOps(source_path=path, title=title, rows=rows)


def _parse_row(line: Line, *, idx_map: dict[str, int], path: Path) -> IrrOpsRow:
    description = parse_trailing_text(line, idx_map["description"], path=path)
    tokens = line.tokens
    ln = line.line_no
    name = tokens[idx_map["name"]]
    values = {
        field: parse_float(tokens[idx_map[field]], path=path, line_no=ln, field=field)
        for field in _FLOAT_FIELDS
    }
    return IrrOpsRow(name=name, description=description, **values)
