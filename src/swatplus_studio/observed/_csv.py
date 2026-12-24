"""Line-aware CSV reading shared by the observed-data loaders.

The HMSCal observed files are small comma-separated tables written by R
(``write.csv``) or by a spreadsheet. Facts from the shipped example
(``swatplus-hmscal/data/``) that this reader accepts:

* line endings: LF in the daily files, CRLF in three of the four monthly
  files, and both inside ``obs_index.csv`` (CRLF after the header, LF
  after the data rows);
* no byte-order mark, ASCII only. A UTF-8 BOM (Excel's "CSV UTF-8") is
  stripped, and a file that is not UTF-8 is decoded as Windows cp1252,
  as :mod:`swatplus_studio.parser` does for SWAT+ inputs;
* no quoting. Quoted fields are still honoured through :mod:`csv`.

Every error carries the path and the 1-based line number, so messages
read ``<path>:<line>: <reason>`` like :class:`swatplus_studio.parser.ParseError`.
"""

from __future__ import annotations

import csv
import io
import math
import re
from collections.abc import Collection
from dataclasses import dataclass
from datetime import date
from pathlib import Path

__all__ = ["ObservedDataError"]


class ObservedDataError(ValueError):
    """An observed-data file is missing or does not follow the HMSCal format.

    ``line_no`` is 1-based; 0 means the problem concerns the file as a
    whole (absent, undecodable, no data rows).
    """

    def __init__(self, path: Path, line_no: int, reason: str) -> None:
        self.path = path
        self.line_no = line_no
        self.reason = reason
        loc = f"{path}:{line_no}" if line_no > 0 else str(path)
        super().__init__(f"{loc}: {reason}")


# Tokens R reads as missing in a numeric column: ``write.csv`` writes NA,
# a spreadsheet or pandas leaves the field empty, and R's ``as.numeric``
# turns "NaN" into NaN, which ``is.na()`` also treats as missing.
MISSING_TOKENS: frozenset[str] = frozenset({"", "NA", "NaN"})

_ISO_DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")


@dataclass(frozen=True)
class CsvRow:
    """One data row: its physical line number and stripped values by column."""

    line_no: int
    values: dict[str, str]


@dataclass(frozen=True)
class CsvTable:
    """A decoded CSV file: header names, the header's line, the data rows."""

    path: Path
    header: tuple[str, ...]
    header_line: int
    rows: tuple[CsvRow, ...]


def _decode(path: Path) -> str:
    if not path.is_file():
        raise ObservedDataError(path, 0, "file not found")
    data = path.read_bytes()
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    try:
        return data.decode("cp1252")
    except UnicodeDecodeError as exc:
        raise ObservedDataError(path, 0, "not a text file (neither UTF-8 nor cp1252)") from exc


def read_csv_table(path: Path, *, required: Collection[str], expected: str) -> CsvTable:
    """Read ``path`` as a comma-separated table with a header line.

    Blank lines (and lines holding only commas) are skipped. Column names
    are stripped and must be unique; every name in ``required`` must be
    present, matched exactly (case included). ``expected`` describes the
    file in the error message for a bad header.
    """
    reader = csv.reader(io.StringIO(_decode(path), newline=""))
    header: tuple[str, ...] | None = None
    header_line = 0
    rows: list[CsvRow] = []
    try:
        for raw in reader:
            fields = [f.strip() for f in raw]
            if not any(fields):
                continue
            line_no = reader.line_num
            if header is None:
                header, header_line = _check_header(path, line_no, fields, required, expected)
                continue
            if len(fields) != len(header):
                raise ObservedDataError(
                    path,
                    line_no,
                    f"expected {len(header)} comma-separated fields (as in the header), "
                    f"got {len(fields)}",
                )
            rows.append(CsvRow(line_no=line_no, values=dict(zip(header, fields, strict=True))))
    except csv.Error as exc:
        raise ObservedDataError(path, reader.line_num, f"malformed CSV: {exc}") from exc
    if header is None:
        raise ObservedDataError(path, 0, f"empty file; expected {expected}")
    return CsvTable(path=path, header=header, header_line=header_line, rows=tuple(rows))


def _check_header(
    path: Path,
    line_no: int,
    fields: list[str],
    required: Collection[str],
    expected: str,
) -> tuple[tuple[str, ...], int]:
    seen: set[str] = set()
    for name in fields:
        if name in seen:
            raise ObservedDataError(path, line_no, f"column {name!r} appears twice in the header")
        seen.add(name)
    missing = [name for name in required if name not in seen]
    if missing:
        found = ", ".join(repr(f) for f in fields)
        raise ObservedDataError(
            path,
            line_no,
            f"header lacks {', '.join(repr(m) for m in missing)}; expected {expected}, "
            f"found {found}",
        )
    return tuple(fields), line_no


def parse_iso_date(text: str, *, path: Path, line_no: int, column: str) -> date:
    """Parse an ISO ``YYYY-MM-DD`` date; anything else raises."""
    match = _ISO_DATE.fullmatch(text)
    if match is None:
        raise ObservedDataError(path, line_no, f"{column} {text!r} is not an ISO date (YYYY-MM-DD)")
    year, month, day = (int(g) for g in match.groups())
    try:
        return date(year, month, day)
    except ValueError as exc:
        raise ObservedDataError(path, line_no, f"{column} {text!r} is not a valid date") from exc


def parse_float(text: str, *, path: Path, line_no: int, column: str) -> float:
    """Parse a finite float; NaN and infinity raise (missing values are handled by callers)."""
    try:
        value = float(text)
    except ValueError as exc:
        raise ObservedDataError(path, line_no, f"{column} {text!r} is not a number") from exc
    if not math.isfinite(value):
        raise ObservedDataError(path, line_no, f"{column} {text!r} is not a finite number")
    return value


def parse_int(text: str, *, path: Path, line_no: int, column: str) -> int:
    """Parse a base-10 integer."""
    try:
        return int(text)
    except ValueError as exc:
        raise ObservedDataError(path, line_no, f"{column} {text!r} is not an integer") from exc


def optional(row: CsvRow, column: str) -> str | None:
    """The stripped value of ``column``, or ``None`` when the column is absent or missing."""
    value = row.values.get(column)
    if value is None or value in MISSING_TOKENS:
        return None
    return value
