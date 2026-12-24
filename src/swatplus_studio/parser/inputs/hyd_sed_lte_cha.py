"""Parser for ``hyd-sed-lte.cha`` — channel hydrology + sediment parameters.

One row per named parameter set referenced from ``channel-lte.cha``'s
``cha_hyd`` column. Flat 23-column shape: ``name``, ``order`` (int),
21 float parameters covering channel geometry (width, depth, slope,
length, sinuosity), roughness (Manning's n), erodibility, bed/bank
composition, and floodplain coefficients. An optional trailing
``description`` column may be present.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict

from swatplus_studio.parser._base import (
    Line,
    parse_float,
    parse_int,
    parse_trailing_text,
    read_table,
)
from swatplus_studio.parser.models import ParsedFile, RowsByName

_FLOAT_FIELDS: tuple[str, ...] = (
    "wd",
    "dp",
    "slp",
    "len",
    "mann",
    "k",
    "erod_fact",
    "cov_fact",
    "sinu",
    "eq_slp",
    "d50",
    "clay",
    "carbon",
    "dry_bd",
    "side_slp",
    "bankfull_flo",
    "fps",
    "fpn",
    "n_conc",
    "p_conc",
    "p_bio",
)
_HEADER: tuple[str, ...] = ("name", "order", *_FLOAT_FIELDS, "description")
_FILE = "hyd-sed-lte.cha"


class HydSedLteChaRow(BaseModel):
    """Channel hydrology + sediment parameters for one named set."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    order: int
    wd: float
    dp: float
    slp: float
    len: float
    mann: float
    k: float
    erod_fact: float
    cov_fact: float
    sinu: float
    eq_slp: float
    d50: float
    clay: float
    carbon: float
    dry_bd: float
    side_slp: float
    bankfull_flo: float
    fps: float
    fpn: float
    n_conc: float
    p_conc: float
    p_bio: float
    description: str | None


class HydSedLteCha(ParsedFile, RowsByName):
    """Contents of a ``hyd-sed-lte.cha`` file."""

    rows: tuple[HydSedLteChaRow, ...]


def parse_hyd_sed_lte_cha(path: Path) -> HydSedLteCha:
    """Parse a ``hyd-sed-lte.cha`` file into a :class:`HydSedLteCha` model."""
    title, rows = read_table(
        path,
        _HEADER,
        lambda line, idx_map: _parse_row(line, idx_map=idx_map, path=path),
        file=_FILE,
    )
    return HydSedLteCha(source_path=path, title=title, rows=rows)


def _parse_row(line: Line, *, idx_map: dict[str, int], path: Path) -> HydSedLteChaRow:
    description = parse_trailing_text(line, idx_map["description"], path=path)
    tokens = line.tokens
    ln = line.line_no
    order = parse_int(tokens[idx_map["order"]], path=path, line_no=ln, field="order")
    float_values = {
        field: parse_float(tokens[idx_map[field]], path=path, line_no=ln, field=field)
        for field in _FLOAT_FIELDS
    }
    return HydSedLteChaRow(
        name=tokens[idx_map["name"]], order=order, description=description, **float_values
    )
