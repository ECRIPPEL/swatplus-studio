"""Shared parser for ``initial.aqu`` / ``initial.cha`` / ``initial.res``.

All three files share the exact same shape: one row per named
initial-condition set with the columns ``name org_min pest path hmet
salt description``. ``org_min`` is a short label (e.g. ``no_init``)
or a reference into ``om_water.ini``; the remaining four FK columns
are nullable (literal ``null`` when unused). A single parser function
handles all three, with the concrete file keyed in by
:class:`InitialAny.source_path`.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict

from swatplus_studio.parser._base import (
    Line,
    parse_nullable_str,
    parse_trailing_text,
    read_table,
)
from swatplus_studio.parser.models import ParsedFile, RowsByName

_FK_FIELDS: tuple[str, ...] = ("pest", "path", "hmet", "salt")
_HEADER: tuple[str, ...] = ("name", "org_min", *_FK_FIELDS, "description")


class InitialAnyRow(BaseModel):
    """One initial-condition set shared across aquifer / channel / reservoir."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    org_min: str
    pest: str | None
    path: str | None
    hmet: str | None
    salt: str | None
    description: str | None


class InitialAny(ParsedFile, RowsByName):
    """Contents of an ``initial.{aqu,cha,res}`` file."""

    rows: tuple[InitialAnyRow, ...]


def parse_initial_any(path: Path) -> InitialAny:
    """Parse any ``initial.{aqu,cha,res}`` file into an :class:`InitialAny`."""
    title, rows = read_table(
        path,
        _HEADER,
        lambda line, idx_map: _parse_row(line, idx_map=idx_map, path=path),
        file=path.name,
    )
    return InitialAny(source_path=path, title=title, rows=rows)


def _parse_row(line: Line, *, idx_map: dict[str, int], path: Path) -> InitialAnyRow:
    description = parse_trailing_text(line, idx_map["description"], path=path)
    tokens = line.tokens
    fk_values = {field: parse_nullable_str(tokens[idx_map[field]]) for field in _FK_FIELDS}
    return InitialAnyRow(
        name=tokens[idx_map["name"]],
        org_min=tokens[idx_map["org_min"]],
        description=description,
        **fk_values,
    )
