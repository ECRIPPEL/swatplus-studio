"""Parser for ``object.prt``, the list of single-object hydrographs SWAT+ prints.

Each row asks SWAT+ to write one hydrograph of one object (a channel's
total flow at a gauge, an HRU's soil water...) to a daily file of its
own. ``object_read_output.f90`` (tag 61.0.2.61, unchanged in 62.0.1)
reads a title line and a header line, both as labels it never checks,
then one list-directed ``numb obtyp obtypno hydtyp filename`` record per
line up to the end of the file (L27-L54). The header is not checked here
either, so writers may label the columns as they like.

What SWAT+ makes of each row, compared case-sensitively as Fortran does:

- ``obtyp`` picks the object family whose ``obtypno``-th member is
  printed (L56-L76): ``hru``, ``hlt``, ``ru``, ``res``, ``cha``, ``exc``,
  ``dr``, ``out``, ``sdc``. Any other value selects no object.
- ``hydtyp`` picks the hydrograph (L78-L99): ``tot``, ``rhg``, ``sur``,
  ``lat``, ``til``, ``sol_water``, ``solnut_ly``, ``solnut_pr``,
  ``plant``, ``cha_fp``. Any other value prints nothing.
- The row is stored at index ``numb`` (``ob_out(ii)``) but set up at its
  position in the file (``ob_out(i)``, L48-L56), so a row only works when
  ``numb`` equals its 1-based position.
- ``filename`` is a 26-character field (``object_output`` in
  ``hydrograph_module.f90`` L237-L246): a longer name is cut to 26.

Each of these is a ``user_invalid`` drift for the row. Values after
``filename``, which SWAT+ ignores (it reads five), are one more for the
file, from the first such line. A row with fewer than five values, or a
``numb`` / ``obtypno`` that is not an integer, cannot be read and raises
:class:`ParseError`.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict

from swatplus_studio.diagnostics.drift import DriftRecord, record_drift
from swatplus_studio.parser._base import Line, LineReader, ParseError, parse_int
from swatplus_studio.parser.models import ParsedFile

_FILE = "object.prt"
_SOURCE = "https://github.com/swat-model/swatplus/blob/61.0.2.61/src/object_read_output.f90"
_ROW_REF = f"{_SOURCE}#L52-L53"
_NUMB_REF = f"{_SOURCE}#L48-L56"
_OBTYP_REF = f"{_SOURCE}#L56-L76"
_HYDTYP_REF = f"{_SOURCE}#L78-L99"
_FILENAME_REF = (
    "https://github.com/swat-model/swatplus/blob/61.0.2.61/src/hydrograph_module.f90#L237-L246"
)

_FIELDS: tuple[str, ...] = ("numb", "obtyp", "obtypno", "hydtyp", "filename")
OBTYPS: frozenset[str] = frozenset({"hru", "hlt", "ru", "res", "cha", "exc", "dr", "out", "sdc"})
"""Object types ``object_read_output.f90`` maps to an object number."""
HYDTYPS: frozenset[str] = frozenset(
    {"tot", "rhg", "sur", "lat", "til", "sol_water", "solnut_ly", "solnut_pr", "plant", "cha_fp"}
)
"""Hydrograph types ``object_read_output.f90`` maps to an output."""
FILENAME_LENGTH = 26
"""Length of the Fortran ``filename`` field; SWAT+ keeps that many characters."""


class ObjectPrtRow(BaseModel):
    """One object hydrograph SWAT+ is asked to print."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    numb: int
    obtyp: str
    obtypno: int
    hydtyp: str
    filename: str


class ObjectPrt(ParsedFile):
    """Contents of an ``object.prt`` file."""

    rows: tuple[ObjectPrtRow, ...]


def parse_object_prt(path: Path) -> ObjectPrt:
    """Parse an ``object.prt`` file into an :class:`ObjectPrt` model."""
    reader = LineReader(path)
    title = reader.next().text
    reader.next()  # header: a label SWAT+ skips
    rows: list[ObjectPrtRow] = []
    long_lines: list[int] = []
    while not reader.eof():
        line = reader.next()
        rows.append(_parse_row(line, position=len(rows) + 1, path=path))
        if len(line.tokens) > len(_FIELDS):
            long_lines.append(line.line_no)
    if long_lines:
        _record(
            "<extra values>",
            f"{len(long_lines)} line(s) with values after filename, from line {long_lines[0]}",
            f"{len(_FIELDS)} values per row; SWAT+ ignores the rest of the line",
            _ROW_REF,
        )
    return ObjectPrt(source_path=path, title=title, rows=tuple(rows))


def _parse_row(line: Line, *, position: int, path: Path) -> ObjectPrtRow:
    tokens = line.tokens
    ln = line.line_no
    if len(tokens) < len(_FIELDS):
        raise ParseError(
            path,
            ln,
            f"expected {len(_FIELDS)} values ({' '.join(_FIELDS)}), got {len(tokens)}",
        )
    row = ObjectPrtRow(
        numb=parse_int(tokens[0], path=path, line_no=ln, field="numb"),
        obtyp=tokens[1],
        obtypno=parse_int(tokens[2], path=path, line_no=ln, field="obtypno"),
        hydtyp=tokens[3],
        filename=tokens[4],
    )
    for drift in _row_drifts(row, line_no=ln, position=position):
        _record(*drift)
    return row


def _record(column: str, observed: str, expected: str, source_ref: str) -> None:
    """Record a ``user_invalid`` drift for ``object.prt``."""
    record_drift(
        DriftRecord(
            file=_FILE,
            column=column,
            observed=observed,
            expected_by_fortran=expected,
            category="user_invalid",
            source_ref=source_ref,
        )
    )


def _row_drifts(
    row: ObjectPrtRow, *, line_no: int, position: int
) -> list[tuple[str, str, str, str]]:
    """``(column, observed, expected_by_fortran, source_ref)`` for each problem of a row."""
    ln = line_no
    found: list[tuple[str, str, str, str]] = []
    if row.numb != position:
        found.append(
            (
                "numb",
                f"numb {row.numb} on row {position} (line {ln})",
                f"numb {position}: SWAT+ stores the row at index numb but sets up index "
                f"{position}, its position in the file",
                _NUMB_REF,
            )
        )
    if row.obtyp not in OBTYPS:
        found.append(
            (
                "obtyp",
                f"{row.obtyp!r} (line {ln})",
                f"one of {', '.join(sorted(OBTYPS))}; SWAT+ selects no object for another type",
                _OBTYP_REF,
            )
        )
    if row.hydtyp not in HYDTYPS:
        found.append(
            (
                "hydtyp",
                f"{row.hydtyp!r} (line {ln})",
                f"one of {', '.join(sorted(HYDTYPS))}; SWAT+ prints nothing for another type",
                _HYDTYP_REF,
            )
        )
    if len(row.filename) > FILENAME_LENGTH:
        found.append(
            (
                "filename",
                f"{row.filename!r}, {len(row.filename)} characters (line {ln})",
                f"at most {FILENAME_LENGTH} characters; SWAT+ writes to "
                f"{row.filename[:FILENAME_LENGTH]!r}",
                _FILENAME_REF,
            )
        )
    return found


__all__ = ["FILENAME_LENGTH", "HYDTYPS", "OBTYPS", "ObjectPrt", "ObjectPrtRow", "parse_object_prt"]
