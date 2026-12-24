"""Parser for ``fire.ops`` — SWAT+ fire / burn-operation parameter DB.

One row per fire type (e.g. ``grass``, ``tree_intense``), referenced
from ``burn`` scheduled-ops.

Columns: ``name``, 2 floats (``chg_cn2``, ``frac_burn``), optional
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

_FLOAT_FIELDS: tuple[str, ...] = ("chg_cn2", "frac_burn")
_HEADER: tuple[str, ...] = ("name", *_FLOAT_FIELDS, "description")
_FILE = "fire.ops"


class FireOpsRow(BaseModel):
    """Parameters for a single fire operation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    chg_cn2: float
    frac_burn: float
    description: str | None


class FireOps(ParsedFile, RowsByName):
    """Contents of a ``fire.ops`` file."""

    rows: tuple[FireOpsRow, ...]


def parse_fire_ops(path: Path) -> FireOps:
    """Parse a ``fire.ops`` file into a :class:`FireOps` model."""
    title, rows = read_table(
        path,
        _HEADER,
        lambda line, idx_map: _parse_row(line, idx_map=idx_map, path=path),
        file=_FILE,
    )
    return FireOps(source_path=path, title=title, rows=rows)


def _parse_row(line: Line, *, idx_map: dict[str, int], path: Path) -> FireOpsRow:
    description = parse_trailing_text(line, idx_map["description"], path=path)
    tokens = line.tokens
    ln = line.line_no
    name = tokens[idx_map["name"]]
    values = {
        field: parse_float(tokens[idx_map[field]], path=path, line_no=ln, field=field)
        for field in _FLOAT_FIELDS
    }
    return FireOpsRow(name=name, description=description, **values)
