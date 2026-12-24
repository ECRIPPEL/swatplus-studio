"""Observed daily flow per channel in one long CSV table.

One row per channel and day, so one file holds every gauge:
``channel,date,flow``. ``channel`` is a ``chandeg.con`` id (``73`` or
``cha073``), ``date`` an ISO day, ``flow`` the daily mean discharge in
m3/s (``NA`` or empty when missing). Observed ET by landscape unit is
read by :mod:`swatplus_studio.observed.et`.

Errors raise :class:`~swatplus_studio.observed.ObservedDataError` with the
path and line, as the HMSCal-format loaders do.
"""

from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

from swatplus_studio.observed._csv import (
    ObservedDataError,
    optional,
    parse_float,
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
        if flow < 0:  # flow cannot be negative: a missing-value code (-99)
            flow = float("nan")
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


def _channel(text: str, *, path: Path, line_no: int) -> int:
    match = _CHANNEL.match(text.strip())
    if match is None:
        raise ObservedDataError(
            path, line_no, f"channel {text!r} is not a channel id (73 or cha073)"
        )
    return int(match.group(1))


__all__ = ["read_flow_long"]
