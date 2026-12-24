"""Parser for ``cons_practice.lum`` — SWAT+ conservation-practice lookup.

One row per conservation practice (e.g. ``up_down_slope``,
``cross_slope``), referenced from ``landuse.lum.cons_practice``.

Columns: ``name``, 2 floats (``usle_p``, ``slp_len_max``), optional
trailing ``description``.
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

_FLOAT_FIELDS: tuple[str, ...] = ("usle_p", "slp_len_max")
_HEADER: tuple[str, ...] = ("name", *_FLOAT_FIELDS, "description")
_FILE = "cons_practice.lum"


class ConsPracticeLumRow(BaseModel):
    """Parameters for a single conservation practice."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    usle_p: float
    slp_len_max: float
    description: str | None


class ConsPracticeLum(ParsedFile, RowsByName):
    """Contents of a ``cons_practice.lum`` file."""

    rows: tuple[ConsPracticeLumRow, ...]


def parse_cons_practice_lum(path: Path) -> ConsPracticeLum:
    """Parse a ``cons_practice.lum`` file into a :class:`ConsPracticeLum` model."""
    title, rows = read_table(
        path,
        _HEADER,
        lambda line, idx_map: _parse_row(line, idx_map=idx_map, path=path),
        file=_FILE,
    )
    return ConsPracticeLum(source_path=path, title=title, rows=rows)


def _parse_row(line: Line, *, idx_map: dict[str, int], path: Path) -> ConsPracticeLumRow:
    description = parse_trailing_text(line, idx_map["description"], path=path)
    values = {
        field: parse_float(
            line.tokens[idx_map[field]], path=path, line_no=line.line_no, field=field
        )
        for field in _FLOAT_FIELDS
    }
    return ConsPracticeLumRow(name=line.tokens[idx_map["name"]], description=description, **values)
