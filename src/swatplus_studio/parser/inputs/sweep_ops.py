"""Parser for ``sweep.ops`` — SWAT+ street-sweeping operation DB.

One row per sweeping method (e.g. ``high_eff``), referenced from
``sweep`` scheduled-ops in urban HRUs.

Columns: ``name``, 2 floats (``swp_eff``, ``frac_curb``), optional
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

_FLOAT_FIELDS: tuple[str, ...] = ("swp_eff", "frac_curb")
_HEADER: tuple[str, ...] = ("name", *_FLOAT_FIELDS, "description")
_FILE = "sweep.ops"


class SweepOpsRow(BaseModel):
    """Parameters for a single street-sweeping operation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    swp_eff: float
    frac_curb: float
    description: str | None


class SweepOps(ParsedFile, RowsByName):
    """Contents of a ``sweep.ops`` file."""

    rows: tuple[SweepOpsRow, ...]


def parse_sweep_ops(path: Path) -> SweepOps:
    """Parse a ``sweep.ops`` file into a :class:`SweepOps` model."""
    title, rows = read_table(
        path,
        _HEADER,
        lambda line, idx_map: _parse_row(line, idx_map=idx_map, path=path),
        file=_FILE,
    )
    return SweepOps(source_path=path, title=title, rows=rows)


def _parse_row(line: Line, *, idx_map: dict[str, int], path: Path) -> SweepOpsRow:
    description = parse_trailing_text(line, idx_map["description"], path=path)
    tokens = line.tokens
    ln = line.line_no
    name = tokens[idx_map["name"]]
    values = {
        field: parse_float(tokens[idx_map[field]], path=path, line_no=ln, field=field)
        for field in _FLOAT_FIELDS
    }
    return SweepOpsRow(name=name, description=description, **values)
