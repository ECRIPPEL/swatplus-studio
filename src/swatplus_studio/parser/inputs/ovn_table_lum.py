"""Parser for ``ovn_table.lum`` — SWAT+ overland-flow Manning-n lookup.

One row per cover / residue state (e.g. ``fallow_nores``), referenced
from ``landuse.lum.ovn``. Three floats describe the mean, min and max
overland-flow Manning n values.

Columns: ``name``, 3 floats (``ovn_mean``, ``ovn_min``, ``ovn_max``),
optional trailing ``description``.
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

_FLOAT_FIELDS: tuple[str, ...] = ("ovn_mean", "ovn_min", "ovn_max")
_HEADER: tuple[str, ...] = ("name", *_FLOAT_FIELDS, "description")
_FILE = "ovn_table.lum"


class OvnTableLumRow(BaseModel):
    """Parameters for a single overland-flow Manning-n entry."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    ovn_mean: float
    ovn_min: float
    ovn_max: float
    description: str | None


class OvnTableLum(ParsedFile, RowsByName):
    """Contents of an ``ovn_table.lum`` file."""

    rows: tuple[OvnTableLumRow, ...]


def parse_ovn_table_lum(path: Path) -> OvnTableLum:
    """Parse an ``ovn_table.lum`` file into an :class:`OvnTableLum` model."""
    title, rows = read_table(
        path,
        _HEADER,
        lambda line, idx_map: _parse_row(line, idx_map=idx_map, path=path),
        file=_FILE,
    )
    return OvnTableLum(source_path=path, title=title, rows=rows)


def _parse_row(line: Line, *, idx_map: dict[str, int], path: Path) -> OvnTableLumRow:
    description = parse_trailing_text(line, idx_map["description"], path=path)
    values = {
        field: parse_float(
            line.tokens[idx_map[field]], path=path, line_no=line.line_no, field=field
        )
        for field in _FLOAT_FIELDS
    }
    return OvnTableLumRow(name=line.tokens[idx_map["name"]], description=description, **values)
