"""Observed monthly evapotranspiration by landscape unit (LSU).

The Weather Extractor writes the mean ET over each LSU polygon of the
QSWAT+ project as one long CSV, one row per LSU and month::

    lsu,date,modis_et_mm,modis_pet_mm,modis_valid_fraction,openet_et_mm,openet_valid_fraction
    11,2003-01-01,95.2,140.1,0.98,,
    12,2003-01-01,88.7,138.4,1.00,,

* ``lsu`` is the ``LSUID`` of the QSWAT+ LSU shapefile
  (``Watershed/Shapes/lsus2.shp``), which is the ``gis_id`` of the
  routing unit in ``rout_unit.con`` and ``ls_unit.def`` and of its rows
  in the ``lsunit_wb`` outputs: ``channel * 10 + 1`` on the floodplain,
  ``+ 2`` upslope, ``+ 0`` when the channel's area is not split. The
  routing unit's name (``rtu0011``) is read as the number it carries.
  The column may also be named ``lsuid`` or ``lsu_id``, in any case.
* ``date`` is any day of the month (``YYYY-MM-DD``) or the month itself
  (``YYYY-MM``); ``year`` and ``month`` columns can stand in for it.
* A source's value column ``<source>_et_mm`` holds the month's total ET
  in mm; its ``<source>_valid_fraction`` (0 to 1), when present, is the
  share of the polygon the source saw that month, and months seen over
  less than half of the LSU are left out. A plain ``et_mm`` column is a
  source as well. Missing values are empty fields or ``NA``.

Errors raise :class:`~swatplus_studio.observed.ObservedDataError` with the
path and line, as the other observed-data loaders do.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Final

import pandas as pd

from swatplus_studio.observed._csv import (
    CsvRow,
    CsvTable,
    ObservedDataError,
    optional,
    parse_float,
    parse_int,
    read_csv_table,
)

MIN_COVERAGE: Final = 0.5  # the share of the LSU a month must be seen over
_KEYS: Final = ("lsu", "lsuid", "lsu_id")
_LSU = re.compile(r"^(?:rtu)?0*(\d+)$", re.IGNORECASE)
_MONTH = re.compile(r"(\d{4})-(\d{2})(?:-(\d{2}))?")
_EXPECTED: Final = "lsu,date,<source>_et_mm (one row per LSU and month)"


@dataclass(frozen=True)
class EtSource:
    """One ET dataset of a file: its value column and its coverage column, if any."""

    name: str  # "modis", "openet", ... or "et" for a plain et_mm column
    value: str
    coverage: str | None


def et_sources(path: Path) -> tuple[EtSource, ...]:
    """The ET sources of an observed ET file, from its header (``et_mm`` first, then by name)."""
    table = _read(Path(path))
    return _sources(table)


def read_et_lsu(
    path: Path,
    *,
    value: str = "et_mm",
    coverage: str | None = None,
    min_coverage: float = MIN_COVERAGE,
) -> pd.DataFrame:
    """Monthly observed ET: columns ``lsu`` (int), ``month`` (first day, Timestamp), ``et_mm``.

    ``value`` names the value column and ``coverage`` its coverage column;
    months whose coverage is below ``min_coverage`` are left out, and so
    are missing values.
    """
    path = Path(path)
    table = _read(path)
    for column in (value, coverage):
        if column is not None and column not in table.header:
            raise ObservedDataError(
                path, table.header_line, f"no column {column!r}; expected {_EXPECTED}"
            )
    key = _key(table)
    rows: list[tuple[int, pd.Timestamp, float]] = []
    seen: dict[tuple[int, pd.Timestamp], int] = {}
    for row in table.rows:
        line = row.line_no
        lsu = _lsu(row.values[key], path=path, line_no=line)
        month = _month(row, table, path=path)
        stamp = pd.Timestamp(month)
        if (lsu, stamp) in seen:
            raise ObservedDataError(
                path, line, f"LSU {lsu} in {month:%Y-%m} already on line {seen[(lsu, stamp)]}"
            )
        seen[(lsu, stamp)] = line
        text = optional(row, value)
        if text is None:
            continue
        if coverage is not None:
            share = optional(row, coverage)
            if (
                share is None
                or parse_float(share, path=path, line_no=line, column=coverage) < min_coverage
            ):
                continue
        et = parse_float(text, path=path, line_no=line, column=value)
        if et < 0:
            raise ObservedDataError(path, line, f"negative {value} {et:g}")
        rows.append((lsu, stamp, et))
    if not rows:
        raise ObservedDataError(path, 0, f"no months with a {value} value")
    return pd.DataFrame(rows, columns=["lsu", "month", "et_mm"])


def _read(path: Path) -> CsvTable:
    table = read_csv_table(path, required=(), expected=_EXPECTED)
    _key(table)
    has_date = "date" in table.header or {"year", "month"} <= set(table.header)
    if not has_date:
        raise ObservedDataError(
            path, table.header_line, f"no date column (or year and month); expected {_EXPECTED}"
        )
    if not _sources(table):
        raise ObservedDataError(
            path, table.header_line, f"no ET column (et_mm or <source>_et_mm); expected {_EXPECTED}"
        )
    return table


def _key(table: CsvTable) -> str:
    for name in table.header:
        if name.lower() in _KEYS:
            return name
    raise ObservedDataError(
        table.path, table.header_line, f"no lsu column (the LSUID); expected {_EXPECTED}"
    )


def _sources(table: CsvTable) -> tuple[EtSource, ...]:
    header = set(table.header)
    found = []
    for column in table.header:
        if column == "et_mm":
            found.append(
                EtSource("et", column, "valid_fraction" if "valid_fraction" in header else None)
            )
        elif column.endswith("_et_mm"):
            name = column.removesuffix("_et_mm")
            share = f"{name}_valid_fraction"
            found.append(EtSource(name, column, share if share in header else None))
    return tuple(sorted(found, key=lambda s: (s.name != "et", s.name)))


def _lsu(text: str, *, path: Path, line_no: int) -> int:
    match = _LSU.match(text.strip())
    if match is None:
        raise ObservedDataError(
            path, line_no, f"lsu {text!r} is not an LSUID (11) or a routing unit name (rtu0011)"
        )
    return int(match.group(1))


def _month(row: CsvRow, table: CsvTable, *, path: Path) -> date:
    line = row.line_no
    if "date" in table.header:
        text = row.values["date"]
        match = _MONTH.fullmatch(text)
        if match is None:
            raise ObservedDataError(
                path, line, f"date {text!r} is not a month (YYYY-MM) or an ISO date (YYYY-MM-DD)"
            )
        year, month = int(match.group(1)), int(match.group(2))
        day = int(match.group(3)) if match.group(3) else 1
    else:
        year = parse_int(row.values["year"], path=path, line_no=line, column="year")
        month = parse_int(row.values["month"], path=path, line_no=line, column="month")
        day = 1
    try:
        date(year, month, day)
    except ValueError as exc:
        raise ObservedDataError(path, line, f"{year}-{month:02d}-{day:02d} is not a date") from exc
    return date(year, month, 1)


__all__ = ["MIN_COVERAGE", "EtSource", "et_sources", "read_et_lsu"]
