"""Parser for ``calibration.cal``, the parameter changes SWAT+ applies at start-up.

``cal_parmchg_read.f90`` (tag 61.0.2.61, unchanged in 62.0.1) reads a
title line, the number of changes, and a header line it skips as a label
(L58-L64; writers label the columns differently, e.g. the Toolbox writes
``cal_parm ... chg_val ... soil_lyr1 ...``, so the header is not checked
here). Then, for each declared change (L66-L103):

- one list-directed record ``name chg_typ val conds lyr1 lyr2 year1 year2
  day1 day2 obj_tot``. When ``obj_tot > 0`` the line is read again with
  ``obj_tot`` object numbers after ``obj_tot`` (L72-L79);
- then ``conds`` condition lines (L89-L103). A line whose first word is
  ``range`` reads ``range var val1 val2``, the bounds of a numeric
  condition, which SWAT+ stores on the change itself, so with several
  range lines the last bounds hold. Any other line reads ``var alt targ
  targc`` (the ``calibration_conditions`` type,
  ``calibration_data_module.f90`` L14-L19).

A negative number in the object list closes a range (``1 -5 18`` is
objects 1 to 5 and 18); :attr:`CalibrationChange.elements` expands the
list as ``define_unit_elements.f90`` does. With ``obj_tot = 0`` the change
applies to every object of the parameter's ``cal_parms.cal`` type
(L105-L152). ``chg_typ`` is applied by ``chg_par.f90`` (L36-L50):
``absval`` (replace), ``abschg`` (add), ``pctchg`` (percent change) or
``relchg`` (relative change, a fraction).

SWAT+ reads exactly the declared number of changes (see
:func:`~swatplus_studio.parser._base.read_declared`). An unknown ``chg_typ``
is a ``user_invalid`` drift, and so are values after the ones SWAT+
reads on a line (one record for the file, from the first such line).
The object numbers must be on the change line and each condition on one
line; a short line, a missing condition line or a value of the wrong
type raises :class:`ParseError`.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from swatplus_studio.diagnostics.drift import DriftRecord, record_drift
from swatplus_studio.parser._base import (
    Line,
    LineReader,
    ParseError,
    parse_count_line,
    parse_float,
    parse_int,
    read_declared,
)
from swatplus_studio.parser.models import ParsedFile, RowsByName

_FILE = "calibration.cal"
_SOURCE = "https://github.com/swat-model/swatplus/blob/61.0.2.61/src/cal_parmchg_read.f90"
_COUNT_SOURCE_REF = f"{_SOURCE}#L60-L66"
_LINES_REF = f"{_SOURCE}#L68-L102"
_CHG_TYP_REF = "https://github.com/swat-model/swatplus/blob/61.0.2.61/src/chg_par.f90#L36-L50"

_INT_FIELDS: tuple[str, ...] = (
    "conds",
    "lyr1",
    "lyr2",
    "year1",
    "year2",
    "day1",
    "day2",
    "obj_tot",
)
_FIELDS: tuple[str, ...] = ("name", "chg_typ", "val", *_INT_FIELDS)
_CONDITION_VALUES = 4  # ``var alt targ targc`` or ``range var val1 val2``
CHG_TYPS: frozenset[str] = frozenset({"absval", "abschg", "pctchg", "relchg"})
"""Change types ``chg_par.f90`` computes a new value for."""


class CalibrationCondition(BaseModel):
    """One condition line under a change.

    A ``range`` line (``is_range``) sets only ``var``; its bounds are the
    change's ``val1`` / ``val2``.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    var: str
    alt: str = ""
    targ: float = 0.0
    targc: str = ""
    is_range: bool = False


class CalibrationChange(BaseModel):
    """One parameter change, with its conditions and object list."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    chg_typ: str
    val: float
    conds: int
    lyr1: int
    lyr2: int
    year1: int
    year2: int
    day1: int
    day2: int
    obj_tot: int
    objects: tuple[int, ...] = ()  # the obj_tot numbers as written
    conditions: tuple[CalibrationCondition, ...] = ()
    val1: float = 0.0  # bounds of the last ``range`` condition
    val2: float = 0.0

    @property
    def elements(self) -> tuple[int, ...]:
        """Object numbers the change applies to; empty means every object of its type."""
        return expand_elements(self.objects)


class CalibrationCal(ParsedFile, RowsByName):
    """Contents of a ``calibration.cal`` file."""

    rows: tuple[CalibrationChange, ...]


def expand_elements(numbers: Sequence[int]) -> tuple[int, ...]:
    """Expand an object list the way ``define_unit_elements.f90`` does.

    A number followed by a negative one is a range (``2 -4`` is 2, 3, 4);
    other numbers stand for themselves. The Fortran quirks are kept: a
    one-number list is returned as written, a negative last number that
    closes no pair ranges from the number before it, and a range that
    runs downwards (``7 -6``) is empty.
    """
    out: list[int] = []
    last = len(numbers) - 1
    i = 0
    while i <= last:
        if i == last:
            if i == 0:
                return (numbers[0],)
            start, end = numbers[i - 1], numbers[i]
            if end > 0:
                out.append(end)
            else:
                out.extend(range(start, -end + 1))
            i += 1
        else:
            start, end = numbers[i], numbers[i + 1]
            if end > 0:
                out.append(start)
                i += 1
            else:
                out.extend(range(start, -end + 1))
                i += 2
    return tuple(out)


def parse_calibration_cal(path: Path) -> CalibrationCal:
    """Parse a ``calibration.cal`` file into a :class:`CalibrationCal` model."""
    reader = LineReader(path)
    title = reader.next().text
    count_line = reader.next()
    expected_count = parse_count_line(count_line, path=path, field="change count")
    reader.next()  # header: a label SWAT+ skips
    long_lines: list[int] = []
    rows = read_declared(
        reader,
        expected_count,
        lambda r: _read_change(r, path=path, long_lines=long_lines),
        count_line=count_line,
        noun="changes",
        file=_FILE,
        source_ref=_COUNT_SOURCE_REF,
    )
    if long_lines:
        record_drift(
            DriftRecord(
                file=_FILE,
                column="<extra values>",
                observed=(
                    f"{len(long_lines)} line(s) with values after the ones SWAT+ reads, "
                    f"from line {long_lines[0]}"
                ),
                expected_by_fortran=(
                    f"{len(_FIELDS)} values plus obj_tot object numbers on a change line, "
                    f"{_CONDITION_VALUES} on a condition line; SWAT+ ignores the rest"
                ),
                category="user_invalid",
                source_ref=_LINES_REF,
            )
        )
    return CalibrationCal(source_path=path, title=title, rows=rows)


def _read_change(reader: LineReader, *, path: Path, long_lines: list[int]) -> CalibrationChange:
    """Read one change line and its condition lines; note lines with ignored values."""
    line = reader.next()
    tokens = line.tokens
    ln = line.line_no
    if len(tokens) < len(_FIELDS):
        raise ParseError(
            path, ln, f"expected {len(_FIELDS)} values ({' '.join(_FIELDS)}), got {len(tokens)}"
        )
    name, chg_typ = tokens[0], tokens[1]
    val = parse_float(tokens[2], path=path, line_no=ln, field="val")
    ints = {
        field: parse_int(tok, path=path, line_no=ln, field=field)
        for field, tok in zip(_INT_FIELDS, tokens[3 : len(_FIELDS)], strict=True)
    }
    # SWAT+ reads no objects and no conditions for a count below 1.
    n_objects = max(ints["obj_tot"], 0)
    object_tokens = tokens[len(_FIELDS) : len(_FIELDS) + n_objects]
    if len(object_tokens) < n_objects:
        raise ParseError(
            path,
            ln,
            f"obj_tot={n_objects}, but the line has {len(object_tokens)} object number(s) after it",
        )
    objects = tuple(
        parse_int(tok, path=path, line_no=ln, field=f"objects[{i}]")
        for i, tok in enumerate(object_tokens)
    )
    if len(tokens) > len(_FIELDS) + n_objects:
        long_lines.append(ln)
    if chg_typ not in CHG_TYPS:
        record_drift(
            DriftRecord(
                file=_FILE,
                column="chg_typ",
                observed=f"{chg_typ!r} for {name} (line {ln})",
                expected_by_fortran=(
                    f"one of {', '.join(sorted(CHG_TYPS))}; chg_par.f90 computes no "
                    "defined value for another type"
                ),
                category="user_invalid",
                source_ref=_CHG_TYP_REF,
            )
        )

    conditions: list[CalibrationCondition] = []
    val1 = val2 = 0.0
    n_conds = max(ints["conds"], 0)
    for i in range(n_conds):
        if reader.eof():
            raise ParseError(
                path,
                ln,
                f"conds={n_conds} declares {n_conds} condition line(s), "
                f"but the file ends after {i}",
            )
        cond_line = reader.next()
        condition, bounds = _parse_condition(cond_line, path=path)
        if len(cond_line.tokens) > _CONDITION_VALUES:
            long_lines.append(cond_line.line_no)
        conditions.append(condition)
        if bounds is not None:
            val1, val2 = bounds

    return CalibrationChange(
        name=name,
        chg_typ=chg_typ,
        val=val,
        conds=ints["conds"],
        lyr1=ints["lyr1"],
        lyr2=ints["lyr2"],
        year1=ints["year1"],
        year2=ints["year2"],
        day1=ints["day1"],
        day2=ints["day2"],
        obj_tot=ints["obj_tot"],
        objects=objects,
        conditions=tuple(conditions),
        val1=val1,
        val2=val2,
    )


def _parse_condition(
    line: Line, *, path: Path
) -> tuple[CalibrationCondition, tuple[float, float] | None]:
    """One condition line, plus its ``(val1, val2)`` bounds when it is a ``range`` line."""
    tokens = line.tokens
    ln = line.line_no
    is_range = tokens[0] == "range"
    if len(tokens) < _CONDITION_VALUES:
        layout = "range var val1 val2" if is_range else "var alt targ targc"
        raise ParseError(
            path,
            ln,
            f"expected {_CONDITION_VALUES} values in the condition line ({layout}), "
            f"got {len(tokens)}",
        )
    if is_range:
        bounds = (
            parse_float(tokens[2], path=path, line_no=ln, field="val1"),
            parse_float(tokens[3], path=path, line_no=ln, field="val2"),
        )
        return CalibrationCondition(var=tokens[1], is_range=True), bounds
    targ = parse_float(tokens[2], path=path, line_no=ln, field="targ")
    return CalibrationCondition(var=tokens[0], alt=tokens[1], targ=targ, targc=tokens[3]), None


__all__ = [
    "CHG_TYPS",
    "CalibrationCal",
    "CalibrationChange",
    "CalibrationCondition",
    "expand_elements",
    "parse_calibration_cal",
]
