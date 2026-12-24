"""Parser for ``soils.sol``: SWAT+ soil profile definitions.

Like ``plant.ini``, this file has a **nested** grammar: each entry is one
soil-header line followed by ``nly`` layer lines. The file-level header
(line 2) concatenates the 7 soil columns and the 14 layer columns.

Grammar::

    title
    header                  (7 soil columns + 14 layer columns = 21)
    <soil row>              (7 tokens)
    <layer row> ...         (nly of them, 14 tokens each)
    <soil row>              (next soil)
    ...

Each soil is referenced by ``hru-data.hru.soil``.

SWAT+ Editor before v3.0.6 could write the literal ``null`` for a
missing soil value ("Fix printing 0 value instead of null for missing
soils values", Editor changelog 3.0.6). ``soil_db_read.f90`` reads each
soil row and each layer row list-directed and tests only for the end of
the file, so ``null`` in a number ends that read without a message:
that value and the ones after it on the line keep the defaults of
``soil_data_module.f90``. The parser does the same and records each
``null`` as drift for the ``setup.sol.null_values`` rule.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from swatplus_studio.diagnostics.drift import DriftRecord, record_drift
from swatplus_studio.parser._base import (
    LineReader,
    ParseError,
    expect_tokens,
    parse_float,
    parse_int,
    validate_or_raise,
)
from swatplus_studio.parser.models import ParsedFile

_HEADER: tuple[str, ...] = (
    "name",
    "nly",
    "hyd_grp",
    "dp_tot",
    "anion_excl",
    "perc_crk",
    "texture",
    "dp",
    "bd",
    "awc",
    "soil_k",
    "carbon",
    "clay",
    "silt",
    "sand",
    "rock",
    "alb",
    "usle_k",
    "ec",
    "caco3",
    "ph",
)

_SOIL_COL_COUNT = 7
_LAYER_COL_COUNT = 14
_FILE = "soils.sol"
_READ_SOURCE_REF = "https://github.com/swat-model/swatplus/blob/61.0.2.61/src/soil_db_read.f90"
# Declared defaults of soil_profile_db (zmx, anion_excl, crk, texture) and
# soilayer_db (z .. ph), soil_data_module.f90 at 61.0.2.61 and 62.0.1.
_SOIL_DEFAULTS: dict[str, float] = {"dp_tot": 1500.0, "anion_excl": 0.5, "perc_crk": 0.01}
_TEXTURE_DEFAULT = ""
_LAYER_DEFAULTS: dict[str, float] = {
    "dp": 1500.0,
    "bd": 1.3,
    "awc": 0.2,
    "soil_k": 10.0,
    "carbon": 2.0,
    "clay": 10.0,
    "silt": 60.0,
    "sand": 30.0,
    "rock": 0.0,
    "alb": 0.1,
    "usle_k": 0.2,
    "ec": 0.0,
    "caco3": 0.0,
    "ph": 0.0,
}


class SoilLayer(BaseModel):
    """A single soil layer within a :class:`Soil`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    dp: float  # layer bottom depth [mm]
    bd: float  # bulk density [g/cm3]
    awc: float  # available water capacity [mm/mm]
    soil_k: float  # saturated hydraulic conductivity [mm/hr]
    carbon: float  # organic carbon [%]
    clay: float
    silt: float
    sand: float
    rock: float
    alb: float  # moist-soil albedo
    usle_k: float  # USLE erodibility factor
    ec: float  # electrical conductivity [dS/m]
    caco3: float
    ph: float


class Soil(BaseModel):
    """A named soil profile (one logical entry in soils.sol)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    nly: int = Field(ge=1, description="Number of soil layers")
    hyd_grp: str  # hydrologic group: A, B, C, or D
    dp_tot: float  # total profile depth [mm]
    anion_excl: float
    perc_crk: float
    texture: str
    layers: tuple[SoilLayer, ...]


class SoilsSol(ParsedFile):
    """Contents of ``soils.sol``: one or more named soil profiles."""

    soils: tuple[Soil, ...]

    def by_name(self, name: str) -> Soil | None:
        for s in self.soils:
            if s.name == name:
                return s
        return None


def parse_soils_sol(path: Path) -> SoilsSol:
    """Parse a ``soils.sol`` file into a :class:`SoilsSol` model."""
    reader = LineReader(path)
    title = reader.next().text
    expect_tokens(reader.next(), _HEADER, path=path)

    soils: list[Soil] = []
    while not reader.eof():
        soil_line = reader.next()
        if len(soil_line.tokens) != _SOIL_COL_COUNT:
            raise ParseError(
                path,
                soil_line.line_no,
                f"expected {_SOIL_COL_COUNT} tokens in soil row "
                f"(name nly hyd_grp dp_tot anion_excl perc_crk texture), "
                f"got {len(soil_line.tokens)}",
            )
        name, nly_s, hyd_grp, *numbers, texture = soil_line.tokens
        ln = soil_line.line_no
        nly = parse_int(nly_s, path=path, line_no=ln, field="nly")
        profile, null_seen = _read_like_swat(
            tuple(numbers), _SOIL_DEFAULTS, soil=name, line_no=ln, path=path
        )
        if null_seen:
            texture = _TEXTURE_DEFAULT  # read after the failed value, so never assigned

        layers: list[SoilLayer] = []
        for i in range(nly):
            if reader.eof():
                raise ParseError(
                    path,
                    soil_line.line_no,
                    f"soil {name!r} declares nly={nly} but only {i} layer row(s) "
                    f"were available before end of file",
                )
            layer_line = reader.next()
            if len(layer_line.tokens) != _LAYER_COL_COUNT:
                raise ParseError(
                    path,
                    layer_line.line_no,
                    f"expected {_LAYER_COL_COUNT} tokens in soil layer row for "
                    f"{name!r}, got {len(layer_line.tokens)}",
                )
            values, _ = _read_like_swat(
                layer_line.tokens, _LAYER_DEFAULTS, soil=name, line_no=layer_line.line_no, path=path
            )
            layers.append(SoilLayer(**values))

        soils.append(
            validate_or_raise(
                Soil,
                {
                    "name": name,
                    "nly": nly,
                    "hyd_grp": hyd_grp,
                    **profile,
                    "texture": texture,
                    "layers": tuple(layers),
                },
                path=path,
                line_no=ln,
            )
        )

    return SoilsSol(source_path=path, title=title, soils=tuple(soils))


def _read_like_swat(
    tokens: tuple[str, ...],
    defaults: dict[str, float],
    *,
    soil: str,
    line_no: int,
    path: Path,
) -> tuple[dict[str, float], bool]:
    """The values SWAT+ reads from ``tokens``, and whether a ``null`` stopped the read.

    From the first ``null`` on, every field takes its Fortran default, as
    after a failed list-directed read; the ``null`` is recorded as drift.
    Any other value that is not a number still raises.
    """
    values: dict[str, float] = {}
    fields = list(defaults)
    for i, (field, token) in enumerate(zip(fields, tokens, strict=True)):
        if token.lower() == "null":
            record_drift(
                DriftRecord(
                    file=_FILE,
                    column=field,
                    observed=f"{soil} (line {line_no}): null",
                    expected_by_fortran=(
                        "a number; SWAT+ cannot read null as one, so this value and the "
                        "ones after it on the line keep its defaults"
                    ),
                    category="tool_bug",
                    source_ref=_READ_SOURCE_REF,
                    fixed_in_version="3.0.6",
                )
            )
            values.update({f: defaults[f] for f in fields[i:]})
            return values, True
        values[field] = parse_float(token, path=path, line_no=line_no, field=field)
    return values, False
