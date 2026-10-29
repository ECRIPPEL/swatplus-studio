"""Parser for ``print.prt`` — SWAT+ output-printing configuration.

``print.prt`` controls which SWAT+ output files are written and at what time
aggregation (daily / monthly / yearly / annual-average). The file has a
fixed sequence of four small header/value blocks followed by an ``objects``
table with one row per output object.

SWAT+ reads each block's value row positionally and skips its header
(``basin_print_codes_read.f90``), so each block goes through
:func:`~swatplus_ai.parser._base.read_record`: columns are matched by
name, other writers' labels are aliases, and unknown columns are drift.

Column 2 of the ``csvout`` block changed meaning upstream. Fortran 61.0.1
and 61.0.2 read it into ``pco%carbout`` (the Editor labels it ``dbout``);
from 61.0.2.61 on it is ``pco%use_obj_labels`` (Editor v4 label
``use_obj_lbls``): ``n`` reads the ``objects`` rows in their fixed order
and ignores their names, anything else reads each row by the label in
its first column and stops with an error on an unknown label
(``basin_print_codes_read.f90`` at 62.0.1: L44, L57, L177-L779). They
are different fields, so both are optional and exactly one of them must
be present. This parser keys object rows by their label in both modes,
which matches SWAT+ whenever the rows are in the Editor's order.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from swatplus_ai.diagnostics.drift import DriftRecord, record_drift
from swatplus_ai.parser._base import (
    Line,
    LineReader,
    ParseError,
    expect_header_permissive,
    parse_int,
    parse_yn,
    read_record,
    record_unknown_columns,
    validate_or_raise,
)
from swatplus_ai.parser.models import ParsedFile

_FILE = "print.prt"
_PERIOD_HEADER = ("nyskip", "day_start", "yrc_start", "day_end", "yrc_end", "interval")
_AA_HEADER = ("aa_int_cnt",)
_CSVOUT_SLOT_2 = ("dbout", "use_obj_lbls")
_CSVOUT_HEADER = ("csvout", *_CSVOUT_SLOT_2, "cdfout")
_SOILOUT_HEADER = ("soilout", "mgtout", "hydcon", "fdcout")
# SWAT+ Editor v3.0+ (rev.61.0.1 / rev.61.0.2) writes ``crop_yld`` in column 1
# where SWAT+ Toolbox writes ``soilout``. Same section, different writer.
# Canonical field name stays ``soilout`` — we only widen the header check.
_SOILOUT_ALIASES: dict[str, tuple[str, ...]] = {"soilout": ("crop_yld",)}
# Fortran ``basin_module.f90`` declares column 1 as a single character with
# valid values ``a|y|b|n`` (a=average annual, y=yearly, b=both, n=none). The
# Toolbox docs' y/n-only claim was wrong — confirmed via source, so all four
# are accepted here. Anything truthy (a/y/b) flips the boolean.
_CROP_YLD_VALID = frozenset({"a", "y", "b", "n"})
_OBJECTS_HEADER = ("objects", "daily", "monthly", "yearly", "avann")
_OBJECT_FLAGS = _OBJECTS_HEADER[1:]
# ``read (107,*) pco%aa_numint, (pco%aa_yrs(ii), ii = 1, pco%aa_numint)``:
# the year list follows the count on the same row.
_AA_YRS_SOURCE_REF = (
    "https://github.com/swat-model/swatplus/blob/62.0.1/src/basin_print_codes_read.f90#L32-L36"
)


class ObjectPrintFlags(BaseModel):
    """Per-object print flags (one row in the ``objects`` section of print.prt)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    daily: bool
    monthly: bool
    yearly: bool
    avann: bool


class PrintPrt(ParsedFile):
    """Contents of a ``print.prt`` file."""

    nyskip: int = Field(ge=0, description="Number of warm-up years to skip from output")
    day_start: int = Field(ge=0, le=366)
    yrc_start: int
    day_end: int = Field(ge=0, le=366)
    yrc_end: int
    interval: int = Field(ge=0)

    aa_int_cnt: int = Field(ge=0)
    aa_yrs: tuple[int, ...] = ()  # one year per average-annual print interval

    csvout: bool
    dbout: bool | None = None  # Fortran ``carbout``; revisions before 61.0.2.61
    use_obj_lbls: bool | None = None  # Fortran ``use_obj_labels``; 61.0.2.61 on
    cdfout: bool

    soilout: bool
    mgtout: bool
    hydcon: bool
    fdcout: bool

    objects: tuple[ObjectPrintFlags, ...]


def parse_print_prt(path: Path) -> PrintPrt:
    """Parse a ``print.prt`` file into a :class:`PrintPrt` model."""
    reader = LineReader(path)
    title = reader.next().text

    period_toks, period_line = read_record(reader, _PERIOD_HEADER, path=path, file=_FILE)
    period = {
        name: parse_int(tok, path=path, line_no=period_line.line_no, field=name)
        for name, tok in period_toks.items()
    }

    aa_int_cnt, aa_yrs = _read_aa_block(reader, path=path)

    csv_toks, csv_line = read_record(
        reader, _CSVOUT_HEADER, path=path, file=_FILE, optional=_CSVOUT_SLOT_2
    )
    present = [name for name in _CSVOUT_SLOT_2 if name in csv_toks]
    if len(present) != 1:
        raise ParseError(
            path,
            csv_line.line_no,
            f"expected exactly one of {list(_CSVOUT_SLOT_2)} in the csvout block, got {present}",
        )
    csv_flags = {
        name: parse_yn(tok, path=path, line_no=csv_line.line_no, field=name)
        for name, tok in csv_toks.items()
    }

    soil_toks, soil_line = read_record(
        reader, _SOILOUT_HEADER, path=path, file=_FILE, aliases=_SOILOUT_ALIASES
    )
    soil_flags = _parse_soilout_row(soil_toks, line=soil_line, path=path)

    header_line = reader.next()
    idx_map, unknowns = expect_header_permissive(
        header_line, _OBJECTS_HEADER, path=path, trailing=None
    )
    objects: list[ObjectPrintFlags] = []
    first_row: Line | None = None
    while not reader.eof():
        line = reader.next()
        if first_row is None:
            first_row = line
        objects.append(
            _parse_object_row(line, idx_map=idx_map, width=len(header_line.tokens), path=path)
        )
    record_unknown_columns(unknowns, first_row, file=_FILE)

    return validate_or_raise(
        PrintPrt,
        {
            "source_path": path,
            "title": title,
            **period,
            "aa_int_cnt": aa_int_cnt,
            "aa_yrs": aa_yrs,
            **csv_flags,
            **soil_flags,
            "objects": tuple(objects),
        },
        path=path,
        line_no=period_line.line_no,
    )


def _read_aa_block(reader: LineReader, *, path: Path) -> tuple[int, tuple[int, ...]]:
    """Read the ``aa_int_cnt`` block: the count, then that many years on its row.

    SWAT+ reads exactly ``aa_int_cnt`` years after the count and ignores
    the rest of the row, so extra tokens are drift and missing ones an
    error (the shared declared-count policy of
    :func:`~swatplus_ai.parser._base.read_declared`, applied to tokens).
    """
    header_line = reader.next()
    idx_map, unknowns = expect_header_permissive(header_line, _AA_HEADER, path=path, trailing=None)
    value_line = reader.next()
    width = len(header_line.tokens)
    ln = value_line.line_no
    if len(value_line.tokens) < width:
        raise ParseError(
            path,
            ln,
            f"expected at least {width} values in the {_FILE} aa_int_cnt row, "
            f"got {len(value_line.tokens)}",
        )
    record_unknown_columns(unknowns, value_line, file=_FILE)
    count = parse_int(
        value_line.tokens[idx_map["aa_int_cnt"]], path=path, line_no=ln, field="aa_int_cnt"
    )
    year_toks = value_line.tokens[width:]
    # A negative count reads no years; the model's ``ge=0`` then rejects it.
    n = max(count, 0)
    if len(year_toks) < n:
        raise ParseError(path, ln, f"aa_int_cnt={count} declares {n} year(s), got {len(year_toks)}")
    if len(year_toks) > n:
        record_drift(
            DriftRecord(
                file=_FILE,
                column="aa_int_cnt",
                observed=f"{len(year_toks) - n} token(s) after the {n} declared year(s)",
                expected_by_fortran=f"exactly {n} year(s); SWAT+ ignores the rest of the row",
                category="user_invalid",
                source_ref=_AA_YRS_SOURCE_REF,
            )
        )
    years = tuple(
        parse_int(tok, path=path, line_no=ln, field=f"aa_yrs[{i}]")
        for i, tok in enumerate(year_toks[:n])
    )
    return count, years


def _parse_soilout_row(tokens: dict[str, str], *, line: Line, path: Path) -> dict[str, bool]:
    """Parse the soilout/crop_yld value row.

    Fortran canonical (``basin_module.f90``) accepts ``a|y|b|n`` in column 1
    (average annual / yearly / both / none). Anything truthy maps to ``True``;
    ``n`` is the only falsey value. The other three columns are strict y/n —
    anything else there still raises.
    """
    raw_tok = tokens["soilout"]
    raw = raw_tok.strip().lower()
    if raw not in _CROP_YLD_VALID:
        raise ParseError(
            path,
            line.line_no,
            f"expected one of 'a', 'y', 'b', 'n' for 'soilout', got {raw_tok!r}",
        )
    flags: dict[str, bool] = {"soilout": raw != "n"}
    for name in _SOILOUT_HEADER[1:]:
        flags[name] = parse_yn(tokens[name], path=path, line_no=line.line_no, field=name)
    return flags


def _parse_object_row(
    line: Line, *, idx_map: dict[str, int], width: int, path: Path
) -> ObjectPrintFlags:
    if len(line.tokens) != width:
        raise ParseError(
            path,
            line.line_no,
            f"expected {width} tokens in objects row (name + 4 flags), got {len(line.tokens)}",
        )
    name = line.tokens[idx_map["objects"]]
    flags = {
        flag: parse_yn(
            line.tokens[idx_map[flag]], path=path, line_no=line.line_no, field=f"{name}.{flag}"
        )
        for flag in _OBJECT_FLAGS
    }
    return ObjectPrintFlags(name=name, **flags)
