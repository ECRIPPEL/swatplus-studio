"""Parser for ``plant_gro.sft``: soft-calibration plant-growth targets.

Nested structure: title, group count, group header ``name num``, then
one block per group. ``pl_read_regions_cal.f90`` reads each block as:

- a group line ``name lum_num nspu`` (with ``nspu > 0``, the ``nspu``
  spatial-unit element ids follow on the same line);
- when ``lum_num > 0``, a sub-header ``name yld npp lai_mx wstress
  astress tstress`` and ``lum_num`` target rows, each a named plant
  community and 6 expected yield / stress values.

Files write the group line as ``name num``, two values, and a
sub-header for every group. SWAT+ then takes ``nspu`` from the next
line: for a group with no targets (the empty ``basin`` group of a new
project) that only consumes the sub-header, but for a group with
targets it shifts the rows SWAT+ reads. The parser reads both layouts
as written and records a two-value group line with targets as drift,
as it does a sub-header after a three-value group line without
targets that another group follows (SWAT+ reads it as that group's
line).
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

_FILE = "plant_gro.sft"
# SWAT+ reads exactly the declared number of groups.
_COUNT_SOURCE_REF = (
    "https://github.com/swat-model/swatplus/blob/62.0.1/src/pl_read_regions_cal.f90#L41-L47"
)
# Group line name lum_num nspu, then the sub-header and lum_num rows only when lum_num > 0.
_GROUP_SOURCE_REF = (
    "https://github.com/swat-model/swatplus/blob/62.0.1/src/pl_read_regions_cal.f90#L47-L88"
)
# Drift column of a group layout SWAT+ reads differently; the
# setup.sft.plant_layout rule looks for it.
_GROUP_LAYOUT_COLUMN = "<group layout>"
_GROUP_HEADER: tuple[str, ...] = ("name", "num")
_TARGET_FIELDS: tuple[str, ...] = ("yld", "npp", "lai_mx", "wstress", "astress", "tstress")
_TARGET_HEADER: tuple[str, ...] = ("name", *_TARGET_FIELDS)
_TARGET_TOKENS = len(_TARGET_HEADER)


class PlantGroSftTarget(BaseModel):
    """One soft-calibration plant-growth target row."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    yld: float
    npp: float
    lai_mx: float
    wstress: float
    astress: float
    tstress: float


class PlantGroSftGroup(BaseModel):
    """One group of plant-growth targets."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    # None when the group line gives only ``name num``.
    nspu: int | None = None
    elements: tuple[int, ...] = ()
    targets: tuple[PlantGroSftTarget, ...]


class PlantGroSft(ParsedFile):
    """Contents of a ``plant_gro.sft`` file."""

    groups: tuple[PlantGroSftGroup, ...]


def parse_plant_gro_sft(path: Path) -> PlantGroSft:
    """Parse a ``plant_gro.sft`` file into a :class:`PlantGroSft` model."""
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
    return PlantGroSft(source_path=path, title=title, groups=groups)


def _parse_group(reader: LineReader, *, path: Path, last: bool) -> PlantGroSftGroup:
    header_line = reader.next()
    tokens = header_line.tokens
    if len(tokens) < 2:
        raise ParseError(
            path,
            header_line.line_no,
            f"expected name and num (and nspu), got {list(tokens)}",
        )
    ln = header_line.line_no
    name = tokens[0]
    num = parse_int(tokens[1], path=path, line_no=ln, field="num")
    nspu = parse_int(tokens[2], path=path, line_no=ln, field="nspu") if len(tokens) > 2 else None
    elements = tuple(parse_int(t, path=path, line_no=ln, field="element") for t in tokens[3:])

    targets: list[PlantGroSftTarget] = []
    if num > 0:
        if nspu is None:
            _record_layout(
                f"group {name} (line {ln}) gives name and num only, with {num} targets",
                "name lum_num nspu on the group line; with two values SWAT+ takes nspu "
                "from the next line and does not read this group's targets as written",
            )
        expect_tokens(reader.next(), _TARGET_HEADER, path=path)
        for _ in range(num):
            targets.append(_parse_target(reader.next(), path=path))
    else:
        sub_header = reader.peek()
        if sub_header is not None and sub_header.tokens[:2] == _TARGET_HEADER[:2]:
            reader.next()
            # A two-value line makes SWAT+ consume the sub-header anyway.
            if nspu is not None and not last:
                _record_layout(
                    f"group {name} (line {ln}) has no targets and is followed by a "
                    f"sub-header (line {sub_header.line_no})",
                    "no sub-header after a group with lum_num = 0; SWAT+ reads that "
                    "line as the next group's line",
                )
    return PlantGroSftGroup(name=name, nspu=nspu, elements=elements, targets=tuple(targets))


def _record_layout(observed: str, expected: str) -> None:
    record_drift(
        DriftRecord(
            file=_FILE,
            column=_GROUP_LAYOUT_COLUMN,
            observed=observed,
            expected_by_fortran=expected,
            category="tool_bug",
            source_ref=_GROUP_SOURCE_REF,
        )
    )


def _parse_target(line: Line, *, path: Path) -> PlantGroSftTarget:
    if len(line.tokens) != _TARGET_TOKENS:
        raise ParseError(
            path,
            line.line_no,
            f"expected {_TARGET_TOKENS} tokens, got {len(line.tokens)}",
        )
    ln = line.line_no
    name = line.tokens[0]
    float_values = {
        field: parse_float(line.tokens[i + 1], path=path, line_no=ln, field=field)
        for i, field in enumerate(_TARGET_FIELDS)
    }
    return PlantGroSftTarget(name=name, **float_values)
