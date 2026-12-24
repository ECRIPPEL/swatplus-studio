"""Parser for ``wetland.wet`` — SWAT+ wetland wiring table.

One row per named wetland object attached to an HRU. The row wires the
wetland to its initial conditions (``init``, FK into ``initial.res``),
hydrology parameters (``hyd`` → ``hydrology.wet``), release decision
table (``rel`` → ``res_rel.dtl``, often the literal label ``wetland``),
sediment params (``sed`` → ``sediment.res``), and nutrient params
(``nut`` → ``nutrients.res``). Any FK may be ``null`` for unused slots.

Shares the ``id name init hyd rel sed nut`` header shape with
``reservoir.res``; kept as a distinct parser because the row domain
and downstream consumers differ semantically.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict

from swatplus_studio.parser._base import (
    Line,
    ParseError,
    parse_int,
    parse_nullable_str,
    read_table,
)
from swatplus_studio.parser.models import ParsedFile, RowsByName

_FK_FIELDS: tuple[str, ...] = ("init", "hyd", "rel", "sed", "nut")
_HEADER: tuple[str, ...] = ("id", "name", *_FK_FIELDS)
_EXPECTED_TOKENS = len(_HEADER)


class WetlandWetRow(BaseModel):
    """FK wiring for one wetland."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: int
    name: str
    init: str | None
    hyd: str | None
    rel: str | None
    sed: str | None
    nut: str | None


class WetlandWet(ParsedFile, RowsByName):
    """Contents of a ``wetland.wet`` file."""

    rows: tuple[WetlandWetRow, ...]


def parse_wetland_wet(path: Path) -> WetlandWet:
    """Parse a ``wetland.wet`` file into a :class:`WetlandWet` model."""
    title, rows = read_table(
        path,
        _HEADER,
        lambda line, _idx: _parse_row(line, path=path),
        file=path.name,
        strict=True,
    )
    return WetlandWet(source_path=path, title=title, rows=rows)


def _parse_row(line: Line, *, path: Path) -> WetlandWetRow:
    if len(line.tokens) != _EXPECTED_TOKENS:
        raise ParseError(
            path,
            line.line_no,
            f"expected {_EXPECTED_TOKENS} tokens, got {len(line.tokens)}",
        )
    ln = line.line_no
    row_id = parse_int(line.tokens[0], path=path, line_no=ln, field="id")
    name = line.tokens[1]
    fk_values = {
        field: parse_nullable_str(line.tokens[i + 2]) for i, field in enumerate(_FK_FIELDS)
    }
    return WetlandWetRow(id=row_id, name=name, **fk_values)
