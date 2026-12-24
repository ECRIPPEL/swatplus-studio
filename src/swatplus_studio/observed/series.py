"""Read one HMSCal gauge file (``Date,Flow``) into a typed flow series.

Format, per the HMSCal README ("Observed Data") and the shipped example
``data/obs/cha<NNN>_obs_{daily,mon}_<code>.csv``:

* header ``Date,Flow``, names matched exactly (HMSCal's R code reads the
  columns by name, so ``date`` or ``Vazao`` would fail there too); other
  columns are allowed and ignored;
* ``Date`` is ISO ``YYYY-MM-DD``. Nothing else appears in the example
  files and nothing else is accepted: day-first or month-first dates are
  ambiguous and are not guessed;
* ``Flow`` is streamflow in m³/s. Missing values are ``NA`` (daily
  files, R ``write.csv``) or an empty field (monthly files); ``NaN`` is
  accepted too. The example uses no numeric sentinel. A negative value
  raises, because flow cannot be negative and a code such as ``-999``
  must not reach a metric as data; zero is valid (intermittent rivers);
* monthly rows are dated at the **month end** in every example file
  (Feb 29 in leap years), although the README says to date them on the
  1st. HMSCal floors both observed and simulated dates to the month
  start before joining, so it accepts either. This loader normalises
  every monthly date to the month end, the date SWAT+ writes on its
  ``_mon`` rows, and records what the file used in
  :attr:`ObservedSeries.month_convention`;
* a repeated date raises, naming both lines (for monthly files, two rows
  in the same month). Rows out of date order are sorted, as HMSCal does
  (``arrange(Date)``), and :attr:`ObservedSeries.reordered` says so.

Rows absent from the file are not filled in: the series holds exactly
the dates the file lists. :func:`~swatplus_studio.observed.align_series`
counts absent and ``NA`` steps alike as gaps.
"""

from __future__ import annotations

import calendar
import math
from datetime import date
from itertools import pairwise
from pathlib import Path
from typing import Literal, get_args

import pandas as pd
from pydantic import BaseModel, ConfigDict

from swatplus_studio.observed._csv import (
    MISSING_TOKENS,
    ObservedDataError,
    parse_float,
    parse_iso_date,
    read_csv_table,
)

__all__ = [
    "MonthConvention",
    "ObservedSeries",
    "Timestep",
    "read_observed_series",
]

Timestep = Literal["daily", "monthly"]
"""Time step of an observed or simulated flow series."""

MonthConvention = Literal["month_end", "month_start", "other"]
"""Day-of-month convention found in a monthly file before normalisation.

``other`` covers mid-month dates and files mixing conventions.
"""

_DATE_COLUMN = "Date"
_FLOW_COLUMN = "Flow"
_EXPECTED_HEADER = "the HMSCal columns 'Date' and 'Flow' (header 'Date,Flow')"


def check_timestep(timestep: str) -> Timestep:
    """Return ``timestep`` if it is ``"daily"`` or ``"monthly"``; raise ``ValueError`` otherwise."""
    if timestep == "daily":
        return "daily"
    if timestep == "monthly":
        return "monthly"
    raise ValueError(f"timestep must be one of {get_args(Timestep)}, got {timestep!r}")


def month_end(day: date) -> date:
    """The last day of ``day``'s month."""
    return date(day.year, day.month, calendar.monthrange(day.year, day.month)[1])


class ObservedSeries(BaseModel):
    """Observed streamflow at one gauge, as read from one file.

    ``flow`` is a ``float64`` :class:`pandas.Series` named ``"flow"``, in
    m³/s, indexed by a sorted, unique :class:`pandas.DatetimeIndex`
    named ``"date"``. Missing values are NaN. Monthly dates are month
    ends whatever the file used.
    """

    model_config = ConfigDict(frozen=True, extra="forbid", arbitrary_types_allowed=True)

    source_path: Path
    timestep: Timestep
    flow: pd.Series
    reordered: bool
    """True when the file's rows were not in date order (they are sorted here)."""
    month_convention: MonthConvention | None
    """Monthly files only: the date convention the file used; ``None`` for daily."""

    @property
    def n_values(self) -> int:
        """Number of time steps listed in the file, missing ones included."""
        return len(self.flow)

    @property
    def n_missing(self) -> int:
        """Number of listed time steps whose flow is missing (NaN)."""
        return int(self.flow.isna().sum())

    @property
    def n_valid(self) -> int:
        """Number of listed time steps with a flow value."""
        return self.n_values - self.n_missing

    @property
    def period(self) -> tuple[date, date]:
        """First and last date listed in the file, missing values included."""
        index = self.flow.index
        return index[0].date(), index[-1].date()


def _parse_flow(text: str, *, path: Path, line_no: int) -> float:
    if text in MISSING_TOKENS:
        return math.nan
    value = parse_float(text, path=path, line_no=line_no, column=_FLOW_COLUMN)
    if value < 0:
        raise ObservedDataError(
            path,
            line_no,
            f"{_FLOW_COLUMN} {text!r} is negative; flow in m3/s cannot be, and a "
            "missing-value code must be written as NA or an empty field",
        )
    return value


def _convention(days: set[str]) -> MonthConvention:
    if days == {"end"}:
        return "month_end"
    if days == {"start"}:
        return "month_start"
    return "other"


def read_observed_series(path: Path, timestep: Timestep) -> ObservedSeries:
    """Read one HMSCal ``Date,Flow`` file at the given time step.

    Raises :class:`~swatplus_studio.observed.ObservedDataError` (path and
    line) for a missing file, a bad header, a malformed row, an invalid
    date, a non-numeric or negative flow, a repeated date (or month), or
    a file without data rows. Raises ``ValueError`` for an unknown
    ``timestep``.
    """
    step = check_timestep(timestep)
    path = Path(path)
    table = read_csv_table(path, required=(_DATE_COLUMN, _FLOW_COLUMN), expected=_EXPECTED_HEADER)
    if not table.rows:
        raise ObservedDataError(path, 0, "no data rows after the header")

    first_line: dict[date, int] = {}
    keys: list[date] = []
    values: list[float] = []
    days: set[str] = set()
    for row in table.rows:
        ln = row.line_no
        day = parse_iso_date(row.values[_DATE_COLUMN], path=path, line_no=ln, column=_DATE_COLUMN)
        key = day
        if step == "monthly":
            key = month_end(day)
            days.add("end" if day == key else "start" if day.day == 1 else "other")
        if key in first_line:
            raise ObservedDataError(path, ln, _duplicate_reason(step, key, first_line[key]))
        first_line[key] = ln
        keys.append(key)
        values.append(_parse_flow(row.values[_FLOW_COLUMN], path=path, line_no=ln))

    reordered = any(b < a for a, b in pairwise(keys))
    index = pd.DatetimeIndex(keys, name="date")
    flow = pd.Series(values, index=index, name="flow", dtype="float64").sort_index()
    return ObservedSeries(
        source_path=path,
        timestep=step,
        flow=flow,
        reordered=reordered,
        month_convention=_convention(days) if step == "monthly" else None,
    )


def _duplicate_reason(step: Timestep, key: date, first: int) -> str:
    if step == "daily":
        return f"duplicate date {key.isoformat()} (first on line {first})"
    return (
        f"second row for month {key:%Y-%m} (first on line {first}); a monthly file "
        "holds one row per month (is this a daily file?)"
    )
