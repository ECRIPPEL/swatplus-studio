"""Parser for ``nutrients.sol`` — SWAT+ soil-test nutrient database.

Schema is the Fortran ``soiltest_db`` type (``src/soil_data_module.f90``
in ``swat-model/swatplus``) read by ``solt_db_read.f90``: one row per
named soil-test parameter set, eleven real columns plus a free-text
``description`` trailer. The Fortran reader uses list-directed I/O and
does **not** validate column names — they're documentation only — so
the header row is effectively a label for the writer's benefit.

Historical note: the first version of this parser mapped the file
against an outdated SWAT+ Toolbox baseline (``dp_co, tot_n, min_n, ...``).
Checking the Fortran source confirmed the canonical schema is the one
SWAT+ Editor v3.x writes verbatim, so the parser now aligns with Fortran
and the Toolbox-baseline fixture was regenerated to match.

Physical bounds (positive concentrations, C:N / C:P ratio ranges) are
enforced by the diagnostic-rule engine, not here.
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

# Field order must match ``type soiltest_db`` in ``swat-model/swatplus``
# ``src/soil_data_module.f90`` — the Fortran reader reads positionally,
# so any rearrangement silently mis-assigns values.
_FLOAT_FIELDS: tuple[str, ...] = (
    "exp_co",
    "lab_p",
    "nitrate",
    "fr_hum_act",
    "hum_c_n",
    "hum_c_p",
    "inorgp",
    "watersol_p",
    "h3a_p",
    "mehlich_p",
    "bray_strong_p",
)

_HEADER: tuple[str, ...] = ("name", *_FLOAT_FIELDS, "description")
_FILE = "nutrients.sol"


class NutrientsSolRow(BaseModel):
    """Soil-test nutrient parameters for a single named set.

    Field names and order mirror the Fortran ``soiltest_db`` type.
    ``description`` is free text and optional — many real rows omit it.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    exp_co: float
    lab_p: float
    nitrate: float
    fr_hum_act: float
    hum_c_n: float
    hum_c_p: float
    inorgp: float
    watersol_p: float
    h3a_p: float
    mehlich_p: float
    bray_strong_p: float
    description: str | None


class NutrientsSol(ParsedFile, RowsByName):
    """Contents of a ``nutrients.sol`` file: one row per soil-test set."""

    rows: tuple[NutrientsSolRow, ...]


def parse_nutrients_sol(path: Path) -> NutrientsSol:
    """Parse a ``nutrients.sol`` file into a :class:`NutrientsSol` model."""
    title, rows = read_table(
        path,
        _HEADER,
        lambda line, idx_map: _parse_row(line, idx_map=idx_map, path=path),
        file=_FILE,
    )
    return NutrientsSol(source_path=path, title=title, rows=rows)


def _parse_row(line: Line, *, idx_map: dict[str, int], path: Path) -> NutrientsSolRow:
    description = parse_trailing_text(line, idx_map["description"], path=path)
    tokens = line.tokens
    ln = line.line_no
    name = tokens[idx_map["name"]]
    values = {
        field: parse_float(tokens[idx_map[field]], path=path, line_no=ln, field=field)
        for field in _FLOAT_FIELDS
    }
    return NutrientsSolRow(name=name, description=description, **values)
