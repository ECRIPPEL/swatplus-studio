"""Parser for ``pesticide.pes``: SWAT+ pesticide-property database.

One row per pesticide (e.g. ``245-tp``, ``2plus2``), referenced from
``pest_apply`` scheduled-ops. Thirteen float columns describe soil
adsorption, wash-off fractions, foliage/soil half-lives, solubility,
aquatic fate (half-life, volatilisation, resuspension, settling,
benthic deposition/burial/half-life), and molecular weight; then the
fraction taken up by plants (``pl_uptake``), and from SWAT+ 62.0.1 the
``harvest_sink`` and ``resistance_n`` switches of the root-uptake
routine. Trailing ``description`` is a free-text label.

SWAT+ reads each row list-directed into ``pesticide_db``
(``pest_parm_read.f90``), so the values count by position, not by
header name: ``pl_uptake`` is field 15 from 61.0.1 on, and 62.0.1
inserts ``harvest_sink`` and ``resistance_n`` before ``descrip``. The
column names here are the ones the SWAT+ Editor writes. Header reading
is permissive: ``pl_uptake``, ``harvest_sink`` and ``resistance_n`` may
be absent, and other extra columns are recorded as ``unknown_column``
drift and skipped, so known columns still map to the right fields.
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
# pesticide_data_module.f90: pl_uptake from 61.0.1 (fraction taken up by
# plant, pest_pl_up.f90); harvest_sink and resistance_n from 62.0.1.
_OPTIONAL_FLOAT_FIELDS: tuple[str, ...] = ("pl_uptake", "harvest_sink", "resistance_n")
_HEADER: tuple[str, ...] = ("name", *_FLOAT_FIELDS, *_OPTIONAL_FLOAT_FIELDS, "description")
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
    pl_uptake: float | None = None
    harvest_sink: float | None = None
    resistance_n: float | None = None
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
        optional=_OPTIONAL_FLOAT_FIELDS,
    )
    return PesticidePes(source_path=path, title=title, rows=rows)


def _parse_row(line: Line, *, idx_map: dict[str, int], path: Path) -> PesticidePesRow:
    description = parse_trailing_text(line, idx_map["description"], path=path)
    tokens = line.tokens
    ln = line.line_no
    name = tokens[idx_map["name"]]
    values = {
        field: parse_float(tokens[idx_map[field]], path=path, line_no=ln, field=field)
        for field in (*_FLOAT_FIELDS, *_OPTIONAL_FLOAT_FIELDS)
        if field in idx_map
    }
    return PesticidePesRow(name=name, description=description, **values)
