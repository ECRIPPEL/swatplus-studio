"""Parser for ``harv.ops`` — SWAT+ harvest-operation parameter DB.

One row per harvest method (e.g. ``forest_cut``, ``grain``), referenced
from ``harvest`` / ``harv_kill`` scheduled-ops in ``management.sch``.

Columns: ``name``, ``harv_typ`` (string: ``tree``, ``grain``, ``biomass``,
…), 3 floats (``harv_idx``, ``harv_eff``, ``harv_bm_min``), optional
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

_FLOAT_FIELDS: tuple[str, ...] = ("harv_idx", "harv_eff", "harv_bm_min")
_HEADER: tuple[str, ...] = ("name", "harv_typ", *_FLOAT_FIELDS, "description")
_FILE = "harv.ops"


class HarvOpsRow(BaseModel):
    """Parameters for a single harvest operation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    harv_typ: str
    harv_idx: float
    harv_eff: float
    harv_bm_min: float
    description: str | None


class HarvOps(ParsedFile, RowsByName):
    """Contents of a ``harv.ops`` file."""

    rows: tuple[HarvOpsRow, ...]


def parse_harv_ops(path: Path) -> HarvOps:
    """Parse a ``harv.ops`` file into a :class:`HarvOps` model."""
    title, rows = read_table(
        path,
        _HEADER,
        lambda line, idx_map: _parse_row(line, idx_map=idx_map, path=path),
        file=_FILE,
    )
    return HarvOps(source_path=path, title=title, rows=rows)


def _parse_row(line: Line, *, idx_map: dict[str, int], path: Path) -> HarvOpsRow:
    description = parse_trailing_text(line, idx_map["description"], path=path)
    tokens = line.tokens
    ln = line.line_no
    name = tokens[idx_map["name"]]
    harv_typ = tokens[idx_map["harv_typ"]]
    values = {
        field: parse_float(tokens[idx_map[field]], path=path, line_no=ln, field=field)
        for field in _FLOAT_FIELDS
    }
    return HarvOpsRow(name=name, harv_typ=harv_typ, description=description, **values)
