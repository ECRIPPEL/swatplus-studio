"""Observed series in long CSV tables: daily flow per channel, monthly ET per subbasin.

One row per object and date, so one file holds every gauge or subbasin:

* **flow**: ``channel,date,flow``. ``channel`` is a ``chandeg.con`` id
  (``73`` or ``cha073``), ``date`` an ISO day, ``flow`` the daily mean
  discharge in m3/s (``NA`` or empty when missing).
* **ET**: ``subbasin,date,et_mm``. ``subbasin`` is the QSWAT+ subbasin
  number (the ``subbasin`` of ``swatplus-ai topology``), ``date`` any ISO
  day of the month, the value the month's actual evapotranspiration in
  mm. Another value column can be named (the Weather Extractor writes
  ``modis_et_mm`` and ``openet_et_mm``), and a coverage column
  (``modis_valid_fraction``) can drop months seen over too little of
  the subbasin.

Errors raise :class:`~swatplus_ai.observed.ObservedDataError` with the
path and line, as the HMSCal-format loaders do.
"""

from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

from swatplus_ai.observed._csv import (
    ObservedDataError,
    optional,
    parse_float,
    parse_int,
    parse_iso_date,
    read_csv_table,
)

_CHANNEL = re.compile(r"^(?:cha)?0*(\d+)$", re.IGNORECASE)


def read_flow_long(path: Path) -> pd.DataFrame:
    """Daily observed flow: columns ``channel`` (int), ``date`` (Timestamp), ``flow`` (m3/s, NaN when missing)."""
    path = Path(path)
    table = read_csv_table(path, required=("channel", "date", "flow"), expected="channel,date,flow")
    rows: list[tuple[int, pd.Timestamp, float]] = []
    seen: dict[tuple[int, pd.Timestamp], int] = {}
    for row in table.rows:
        channel = _channel(row.values["channel"], path=path, line_no=row.line_no)
        day = pd.Timestamp(
            parse_iso_date(row.values["date"], path=path, line_no=row.line_no, column="date")
        )
        text = optional(row, "flow")
        flow = (
            float("nan")
            if text is None
            else parse_float(text, path=path, line_no=row.line_no, column="flow")
        )
        if flow < 0:
            raise ObservedDataError(path, row.line_no, f"negative flow {flow:g}")
        key = (channel, day)
        if key in seen:
            raise ObservedDataError(
                path, row.line_no, f"channel {channel} on {day.date()} already on line {seen[key]}"
            )
        seen[key] = row.line_no
        rows.append((channel, day, flow))
    if not rows:
        raise ObservedDataError(path, 0, "no data rows")
    return pd.DataFrame(rows, columns=["channel", "date", "flow"])


def read_et_long(
    path: Path,
    *,
    value: str = "et_mm",
    coverage: str | None = None,
    min_coverage: float = 0.5,
) -> pd.DataFrame:
    """Monthly observed ET: columns ``subbasin`` (int), ``month`` (first day, Timestamp), ``et_mm``.

    Missing values are left out. With ``coverage``, months whose value in
    that column is below ``min_coverage`` are left out too.
    """
    path = Path(path)
    required = ["subbasin", "date", value] + ([coverage] if coverage else [])
    table = read_csv_table(path, required=required, expected=",".join(required))
    rows: list[tuple[int, pd.Timestamp, float]] = []
    seen: dict[tuple[int, pd.Timestamp], int] = {}
    for row in table.rows:
        line = row.line_no
        subbasin = parse_int(row.values["subbasin"], path=path, line_no=line, column="subbasin")
        day = parse_iso_date(row.values["date"], path=path, line_no=line, column="date")
        month = pd.Timestamp(day.year, day.month, 1)
        key = (subbasin, month)
        if key in seen:
            raise ObservedDataError(
                path, line, f"subbasin {subbasin} in {month:%Y-%m} already on line {seen[key]}"
            )
        seen[key] = line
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
        rows.append((subbasin, month, et))
    if not rows:
        raise ObservedDataError(path, 0, f"no months with a {value} value")
    return pd.DataFrame(rows, columns=["subbasin", "month", "et_mm"])


def _channel(text: str, *, path: Path, line_no: int) -> int:
    match = _CHANNEL.match(text.strip())
    if match is None:
        raise ObservedDataError(
            path, line_no, f"channel {text!r} is not a channel id (73 or cha073)"
        )
    return int(match.group(1))


__all__ = ["read_et_long", "read_flow_long"]
