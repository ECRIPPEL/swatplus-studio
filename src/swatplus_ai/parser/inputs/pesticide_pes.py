"""Parser for ``pesticide.pes`` — SWAT+ pesticide-property database.

One row per pesticide (e.g. ``245-tp``, ``2plus2``), referenced from
``pest_apply`` scheduled-ops. Thirteen float columns describe soil
adsorption, wash-off fractions, foliage/soil half-lives, solubility,
aquatic fate (half-life, volatilisation, resuspension, settling,
benthic deposition/burial/half-life), and molecular weight. Trailing
``description`` is a free-text label.

Header reading is permissive: SWAT+ Editor has historically grown the
column set (rev.61.x projects observed in real-world testing carry an extra
``pl_uptake`` column between ``ben_hlife`` and ``description`` that
our baseline doesn't know about). Extra columns are recorded as
``unknown_column`` drifts and skipped at row-read time so known
columns still map to the right fields.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict

from swatplus_ai.parser._base import (
    Line,
    parse_float,
    parse_trailing_text,
    read_table,
)
from swatplus_ai.parser.models import ParsedFile, RowsByName

_FLOAT_FIELDS: tuple[str, ...] = (
    "soil_ads",
    "frac_wash",
    "hl_foliage",
    "hl_soil",
    "solub",
    "aq_hlife",
    "aq_volat",
    "mol_wt",
    "aq_resus",
    "aq_settle",
    "ben_act_dep",
    "ben_bury",
    "ben_hlife",
)
_HEADER: tuple[str, ...] = ("name", *_FLOAT_FIELDS, "description")
_FILE = "pesticide.pes"


class PesticidePesRow(BaseModel):
    """Parameters for a single pesticide."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    soil_ads: float
    frac_wash: float
    hl_foliage: float
    hl_soil: float
    solub: float
    aq_hlife: float
    aq_volat: float
    mol_wt: float
    aq_resus: float
    aq_settle: float
    ben_act_dep: float
    ben_bury: float
    ben_hlife: float
    description: str | None


class PesticidePes(ParsedFile, RowsByName):
    """Contents of a ``pesticide.pes`` file."""

    rows: tuple[PesticidePesRow, ...]


def parse_pesticide_pes(path: Path) -> PesticidePes:
    """Parse a ``pesticide.pes`` file into a :class:`PesticidePes` model."""
    title, rows = read_table(
        path,
        _HEADER,
        lambda line, idx_map: _parse_row(line, idx_map=idx_map, path=path),
        file=_FILE,
    )
    return PesticidePes(source_path=path, title=title, rows=rows)


def _parse_row(line: Line, *, idx_map: dict[str, int], path: Path) -> PesticidePesRow:
    description = parse_trailing_text(line, idx_map["description"], path=path)
    tokens = line.tokens
    ln = line.line_no
    name = tokens[idx_map["name"]]
    values = {
        field: parse_float(tokens[idx_map[field]], path=path, line_no=ln, field=field)
        for field in _FLOAT_FIELDS
    }
    return PesticidePesRow(name=name, description=description, **values)
