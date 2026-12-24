"""Parser for ``plant_parms.sft``: soft-calibration plant-parameter registry.

Nested structure: title, group count, group header ``name plants parms
nspu``, then one block per group, read as ``pl_read_parms_cal.f90``
reads it:

- a group line ``name plants parms nspu`` (with ``nspu > 0``, the
  ``nspu`` spatial-unit element ids follow on the same line);
- when ``plants > 0``, a sub-header ``var name init chg_typ neg pos lo
  up`` and ``plants * parms`` parameter-adjustment rows. Each row names
  the parameter (``var``) and the plant it applies to (``name``), the
  adjustment type (``chg_typ``), allowed deltas and hard bounds.

SWAT+ reads no sub-header for a group with ``plants = 0``, but files
carry one for every group (the empty ``basin`` group of a new project
included). The parser skips it; before another group, where SWAT+
would read it as that group's line, it is recorded as drift.

For ``nspu > 0`` SWAT+ reads the group line twice, the second time as
``name plants nspu elements...`` (token 3 as ``nspu``); the element ids
kept here are the tokens after the fourth, as the header lays them out.
"""

from __future__ import annotations

import itertools
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from swatplus_studio.diagnostics.drift import DriftRecord, record_drift
from swatplus_studio.parser._base import (
    Line,
    LineReader,
    ParseError,
    expect_tokens,
    parse_count_line,
    parse_float,
    parse_int,
    read_declared,
)
from swatplus_studio.parser.models import ParsedFile

_FILE = "plant_parms.sft"
# SWAT+ reads exactly the declared number of groups.
_COUNT_SOURCE_REF = (
    "https://github.com/swat-model/swatplus/blob/62.0.1/src/pl_read_parms_cal.f90#L40-L46"
)
# Group line, then the sub-header and plants * parms rows only when plants > 0.
_GROUP_SOURCE_REF = (
    "https://github.com/swat-model/swatplus/blob/62.0.1/src/pl_read_parms_cal.f90#L46-L85"
)
# Drift column of a group layout SWAT+ reads differently; the
# setup.sft.plant_layout rule looks for it.
_GROUP_LAYOUT_COLUMN = "<group layout>"
_GROUP_HEADER: tuple[str, ...] = ("name", "plants", "parms", "nspu")
_PARM_FIELDS: tuple[str, ...] = ("init", "chg_typ", "neg", "pos", "lo", "up")
_PARM_HEADER: tuple[str, ...] = ("var", "name", *_PARM_FIELDS)
_PARM_TOKENS = len(_PARM_HEADER)


class PlantParmsSftRow(BaseModel):
    """One plant-parameter adjustment row."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    var: str
    name: str
    init: float
    chg_typ: str
    neg: float
    pos: float
    lo: float
    up: float


class PlantParmsSftGroup(BaseModel):
    """One group of plant-parameter adjustments."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    plants: int
    parms: int
    nspu: int
    elements: tuple[int, ...] = ()
    rows: tuple[PlantParmsSftRow, ...]


class PlantParmsSft(ParsedFile):
    """Contents of a ``plant_parms.sft`` file."""

    groups: tuple[PlantParmsSftGroup, ...]


def parse_plant_parms_sft(path: Path) -> PlantParmsSft:
    """Parse a ``plant_parms.sft`` file into a :class:`PlantParmsSft` model."""
    reader = LineReader(path)
    title = reader.next().text
    count_line = reader.next()
    group_count = parse_count_line(count_line, path=path, field="group count")
    expect_tokens(reader.next(), _GROUP_HEADER, path=path)

    numbers = itertools.count(1)
    groups = read_declared(
        reader,
        group_count,
        lambda r: _parse_group(r, path=path, last=next(numbers) == group_count),
        count_line=count_line,
        noun="groups",
        file=_FILE,
        source_ref=_COUNT_SOURCE_REF,
    )
    return PlantParmsSft(source_path=path, title=title, groups=groups)


def _parse_group(reader: LineReader, *, path: Path, last: bool) -> PlantParmsSftGroup:
    header_line = reader.next()
    if len(header_line.tokens) < len(_GROUP_HEADER):
        raise ParseError(
            path,
            header_line.line_no,
            f"expected 4 tokens (name plants parms nspu), got {list(header_line.tokens)}",
        )
    ln = header_line.line_no
    name = header_line.tokens[0]
    plants = parse_int(header_line.tokens[1], path=path, line_no=ln, field="plants")
    parms = parse_int(header_line.tokens[2], path=path, line_no=ln, field="parms")
    nspu = parse_int(header_line.tokens[3], path=path, line_no=ln, field="nspu")
    elements = tuple(
        parse_int(t, path=path, line_no=ln, field="element") for t in header_line.tokens[4:]
    )

    rows: list[PlantParmsSftRow] = []
    if plants > 0:
        expect_tokens(reader.next(), _PARM_HEADER, path=path)
        for i in range(plants * parms):
            line = reader.peek()
            if line is None or len(line.tokens) != _PARM_TOKENS:
                where = "the file ends" if line is None else f"line {line.line_no} is not a row"
                raise ParseError(
                    path,
                    ln,
                    f"group {name!r} has plants * parms = {plants * parms} rows "
                    f"(SWAT+ reads that many), but {where} after {i}",
                )
            rows.append(_parse_row(reader.next(), path=path))
    else:
        sub_header = reader.peek()
        if sub_header is not None and sub_header.tokens[:2] == _PARM_HEADER[:2]:
            reader.next()
            if not last:
                record_drift(
                    DriftRecord(
                        file=_FILE,
                        column=_GROUP_LAYOUT_COLUMN,
                        observed=(
                            f"group {name} (line {ln}) has no plants and is followed by a "
                            f"sub-header (line {sub_header.line_no})"
                        ),
                        expected_by_fortran=(
                            "no sub-header after a group with plants = 0; SWAT+ reads "
                            "that line as the next group's line"
                        ),
                        category="tool_bug",
                        source_ref=_GROUP_SOURCE_REF,
                    )
                )
    return PlantParmsSftGroup(
        name=name, plants=plants, parms=parms, nspu=nspu, elements=elements, rows=tuple(rows)
    )


def _parse_row(line: Line, *, path: Path) -> PlantParmsSftRow:
    if len(line.tokens) != _PARM_TOKENS:
        raise ParseError(
            path,
            line.line_no,
            f"expected {_PARM_TOKENS} tokens, got {len(line.tokens)}",
        )
    ln = line.line_no
    var = line.tokens[0]
    name = line.tokens[1]
    init = parse_float(line.tokens[2], path=path, line_no=ln, field="init")
    chg_typ = line.tokens[3]
    neg = parse_float(line.tokens[4], path=path, line_no=ln, field="neg")
    pos = parse_float(line.tokens[5], path=path, line_no=ln, field="pos")
    lo = parse_float(line.tokens[6], path=path, line_no=ln, field="lo")
    up = parse_float(line.tokens[7], path=path, line_no=ln, field="up")
    return PlantParmsSftRow(
        var=var, name=name, init=init, chg_typ=chg_typ, neg=neg, pos=pos, lo=lo, up=up
    )
