"""Parser for ``reservoir.res`` — SWAT+ reservoir wiring table.

One row per named reservoir object declared in ``reservoir.con``. The
row wires the reservoir to its initial conditions (``init``, FK into
``initial.res``), hydrology parameters (``hyd`` → ``hydrology.res``),
release decision table (``rel`` → ``res_rel.dtl``), sediment params
(``sed`` → ``sediment.res``), and nutrient params (``nut`` →
``nutrients.res``). Any FK may be ``null`` for unused slots.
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


class ReservoirResRow(BaseModel):
    """FK wiring for one reservoir."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: int
    name: str
    init: str | None
    hyd: str | None
    rel: str | None
    sed: str | None
    nut: str | None


class ReservoirRes(ParsedFile, RowsByName):
    """Contents of a ``reservoir.res`` file."""

    rows: tuple[ReservoirResRow, ...]


def parse_reservoir_res(path: Path) -> ReservoirRes:
    """Parse a ``reservoir.res`` file into a :class:`ReservoirRes` model."""
    title, rows = read_table(
        path,
        _HEADER,
        lambda line, _idx: _parse_row(line, path=path),
        file=path.name,
        strict=True,
    )
    return ReservoirRes(source_path=path, title=title, rows=rows)


def _parse_row(line: Line, *, path: Path) -> ReservoirResRow:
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
    return ReservoirResRow(id=row_id, name=name, **fk_values)
