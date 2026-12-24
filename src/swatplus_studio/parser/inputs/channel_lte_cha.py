"""Parser for ``channel-lte.cha`` — SWAT+ LTE channel wiring table.

One row per named channel object declared in ``chandeg.con``. The row
is a pure FK wiring table pointing at the channel's initial conditions,
hydrology/sediment parameters, sediment-routing parameters (often
``null``), and nutrient parameters.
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

_FK_FIELDS: tuple[str, ...] = ("cha_ini", "cha_hyd", "cha_sed", "cha_nut")
_HEADER: tuple[str, ...] = ("id", "name", *_FK_FIELDS)
_EXPECTED_TOKENS = len(_HEADER)


class ChannelLteChaRow(BaseModel):
    """FK wiring for one LTE channel."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: int
    name: str
    cha_ini: str | None
    cha_hyd: str | None
    cha_sed: str | None
    cha_nut: str | None


class ChannelLteCha(ParsedFile, RowsByName):
    """Contents of a ``channel-lte.cha`` file."""

    rows: tuple[ChannelLteChaRow, ...]


def parse_channel_lte_cha(path: Path) -> ChannelLteCha:
    """Parse a ``channel-lte.cha`` file into a :class:`ChannelLteCha` model."""
    title, rows = read_table(
        path,
        _HEADER,
        lambda line, _idx: _parse_row(line, path=path),
        file=path.name,
        strict=True,
    )
    return ChannelLteCha(source_path=path, title=title, rows=rows)


def _parse_row(line: Line, *, path: Path) -> ChannelLteChaRow:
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
    return ChannelLteChaRow(id=row_id, name=name, **fk_values)
