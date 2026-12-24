"""Parser for ``tillage.til`` — SWAT+ tillage-implement parameter DB.

One row per tillage implement (e.g. ``fallplow``, ``sprgplow``),
referenced from ``till`` scheduled-ops in ``management.sch``.

Columns: ``name``, 5 floats (``mix_eff``, ``mix_dp``, ``rough``,
``ridge_ht``, ``ridge_sp``), optional trailing ``description``.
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

_FLOAT_FIELDS: tuple[str, ...] = ("mix_eff", "mix_dp", "rough", "ridge_ht", "ridge_sp")
_HEADER: tuple[str, ...] = ("name", *_FLOAT_FIELDS, "description")
_FILE = "tillage.til"


class TillageTilRow(BaseModel):
    """Parameters for a single tillage implement."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    mix_eff: float
    mix_dp: float
    rough: float
    ridge_ht: float
    ridge_sp: float
    description: str | None


class TillageTil(ParsedFile, RowsByName):
    """Contents of a ``tillage.til`` file."""

    rows: tuple[TillageTilRow, ...]


def parse_tillage_til(path: Path) -> TillageTil:
    """Parse a ``tillage.til`` file into a :class:`TillageTil` model."""
    title, rows = read_table(
        path,
        _HEADER,
        lambda line, idx_map: _parse_row(line, idx_map=idx_map, path=path),
        file=_FILE,
    )
    return TillageTil(source_path=path, title=title, rows=rows)


def _parse_row(line: Line, *, idx_map: dict[str, int], path: Path) -> TillageTilRow:
    description = parse_trailing_text(line, idx_map["description"], path=path)
    tokens = line.tokens
    ln = line.line_no
    name = tokens[idx_map["name"]]
    values = {
        field: parse_float(tokens[idx_map[field]], path=path, line_no=ln, field=field)
        for field in _FLOAT_FIELDS
    }
    return TillageTilRow(name=name, description=description, **values)
