"""Parser for ``graze.ops`` — SWAT+ grazing-operation parameter DB.

One row per grazing method (e.g. ``dairy_high``), referenced from
``graze`` scheduled-ops. The ``fert`` column is an FK into
``fertilizer.frt`` (the manure type deposited during grazing).

Columns: ``name``, ``fert`` (FK → fertilizer.frt), 4 floats
(``bm_eat``, ``bm_tramp``, ``man_amt``, ``grz_bm_min``), optional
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

_FLOAT_FIELDS: tuple[str, ...] = ("bm_eat", "bm_tramp", "man_amt", "grz_bm_min")
_HEADER: tuple[str, ...] = ("name", "fert", *_FLOAT_FIELDS, "description")
_FILE = "graze.ops"


class GrazeOpsRow(BaseModel):
    """Parameters for a single grazing operation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    fert: str
    bm_eat: float
    bm_tramp: float
    man_amt: float
    grz_bm_min: float
    description: str | None


class GrazeOps(ParsedFile, RowsByName):
    """Contents of a ``graze.ops`` file."""

    rows: tuple[GrazeOpsRow, ...]


def parse_graze_ops(path: Path) -> GrazeOps:
    """Parse a ``graze.ops`` file into a :class:`GrazeOps` model."""
    title, rows = read_table(
        path,
        _HEADER,
        lambda line, idx_map: _parse_row(line, idx_map=idx_map, path=path),
        file=_FILE,
    )
    return GrazeOps(source_path=path, title=title, rows=rows)


def _parse_row(line: Line, *, idx_map: dict[str, int], path: Path) -> GrazeOpsRow:
    description = parse_trailing_text(line, idx_map["description"], path=path)
    tokens = line.tokens
    ln = line.line_no
    name = tokens[idx_map["name"]]
    fert = tokens[idx_map["fert"]]
    values = {
        field: parse_float(tokens[idx_map[field]], path=path, line_no=ln, field=field)
        for field in _FLOAT_FIELDS
    }
    return GrazeOpsRow(name=name, fert=fert, description=description, **values)
