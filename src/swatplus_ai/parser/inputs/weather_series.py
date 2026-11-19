"""Observed weather series files (``.pcp``, ``.tmp``, ``.slr``, ``.hmd``, ``.wnd``).

Layout, as ``cli_pmeas.f90`` .. ``cli_wmeas.f90`` read it (SWAT+
61.0.2.61): a title line, a header line, then ``nbyr tstep lat lon
elev``, then one row per day, ``year jday value`` (``year jday tmax
tmin`` for temperature). A sub-daily precipitation file (``tstep > 0``)
has ``year jday mon day hour value`` rows; they are summed here into one
value per day. A value of -97 or less is missing: SWAT+ generates that
day (``climate_control.f90``), and so it does for every day outside the
file's record.

The files are not part of :class:`~swatplus_ai.parser.txtinout.TxtInOutProject`
(a project can have hundreds of them); the climate checks read the ones
they need through :func:`read_weather_series`, which keeps each file
read once per change on disk. Each column is a ``(years, 367)`` array
by day of year (slot 0 unused), NaN where the file has no row: about
3 kB per station-year.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

MISSING_AT_OR_BELOW = -97.0
"""A value at or below this is missing (SWAT+ tests ``<= -97.``)."""

SLOTS = 367  # day of year 1-366, slot 0 unused


def is_missing(values: tuple[float, ...]) -> bool:
    """True when SWAT+ generates the day (any value at or below -97)."""
    return any(v <= MISSING_AT_OR_BELOW for v in values)


@dataclass(frozen=True)
class WeatherSeries:
    """One observed weather file: its header and the values of each day it has."""

    name: str
    nbyr: int
    tstep: int
    lat: float
    lon: float
    elev: float
    first_year: int
    # One (years, 367) array per column (two for temperature: tmax, tmin).
    columns: tuple[np.ndarray, ...] = field(repr=False)

    @property
    def years(self) -> range:
        rows = self.columns[0].shape[0] if self.columns else 0
        return range(self.first_year, self.first_year + rows)

    def row(self, year: int, column: int = 0) -> np.ndarray | None:
        """The 367 day slots of ``year`` (NaN: no row), or None outside the file's years."""
        index = year - self.first_year
        if not self.columns or not 0 <= index < self.columns[0].shape[0]:
            return None
        days: np.ndarray = self.columns[column][index]
        return days

    def present(self) -> np.ndarray:
        """True for each (year, day) slot the file has a row for."""
        mask: np.ndarray = ~np.isnan(self.columns[0])
        return mask

    def valid(self) -> np.ndarray:
        """True for each slot with an observed value in every column (not missing)."""
        mask = np.ones(self.columns[0].shape, dtype=bool)
        for column in self.columns:
            mask &= column > MISSING_AT_OR_BELOW  # NaN compares False
        return mask

    def get(self, year: int, day: int) -> tuple[float, ...] | None:
        """The values of a day, or None when the file has no row for it."""
        index = year - self.first_year
        if not self.columns or not 0 <= index < self.columns[0].shape[0] or not 0 < day < SLOTS:
            return None
        values = tuple(float(c[index, day]) for c in self.columns)
        return None if np.isnan(values[0]) else values

    def items(self) -> Iterator[tuple[tuple[int, int], tuple[float, ...]]]:
        """``((year, day), values)`` for every day the file has, in order."""
        if not self.columns:
            return
        for index, day in zip(*np.nonzero(self.present()), strict=True):
            values = tuple(float(c[index, day]) for c in self.columns)
            yield (self.first_year + int(index), int(day)), values

    @property
    def first(self) -> tuple[int, int] | None:
        return next(self.items(), (None, ()))[0]

    @property
    def last(self) -> tuple[int, int] | None:
        if not self.columns:
            return None
        index, day = np.nonzero(self.present())
        if index.size == 0:
            return None
        return self.first_year + int(index[-1]), int(day[-1])


def _header(path: Path) -> tuple[int, int, float, float, float] | None:
    try:
        with path.open(encoding="utf-8", errors="replace") as handle:
            lines = [handle.readline() for _ in range(3)]
    except OSError:
        return None
    head = lines[2].split()
    try:
        return (
            int(float(head[0])),
            int(float(head[1])),
            float(head[2]),
            float(head[3]),
            float(head[4]),
        )
    except (IndexError, ValueError):
        return None


def _parse(path: Path) -> WeatherSeries | None:
    head = _header(path)
    if head is None:
        return None
    nbyr, tstep, lat, lon, elev = head
    sub_daily = tstep > 0
    width = 2 if path.suffix.lower() == ".tmp" else 1
    value_cols = [5] if sub_daily else list(range(2, 2 + width))
    try:
        frame = pd.read_csv(
            path,
            sep=r"\s+",
            skiprows=3,
            header=None,
            usecols=[0, 1, *value_cols],
            on_bad_lines="skip",
            engine="c",
        )
    except (OSError, ValueError, pd.errors.EmptyDataError):
        frame = pd.DataFrame(columns=[0, 1, *value_cols])
    frame = frame.apply(pd.to_numeric, errors="coerce").dropna()
    frame = frame[(frame[1] > 0) & (frame[1] < SLOTS)]
    if frame.empty:
        blank = tuple(np.full((0, SLOTS), np.nan) for _ in value_cols)
        return WeatherSeries(path.name, nbyr, tstep, lat, lon, elev, 0, blank)
    years = frame[0].astype(int).to_numpy()
    days = frame[1].astype(int).to_numpy()
    first_year = int(years.min())
    shape = (int(years.max()) - first_year + 1, SLOTS)
    rows = years - first_year
    columns: list[np.ndarray] = []
    for col in value_cols:
        values = frame[col].to_numpy(dtype=float)
        grid = np.full(shape, np.nan)
        if sub_daily:
            # Sum the steps of a day; one missing step makes the day missing.
            missing = values <= MISSING_AT_OR_BELOW
            seen = np.zeros(shape, dtype=bool)
            seen[rows, days] = True
            totals = np.zeros(shape)
            np.add.at(totals, (rows, days), np.where(missing, 0.0, values))
            gaps = np.zeros(shape, dtype=bool)
            np.logical_or.at(gaps, (rows, days), missing)
            grid[seen] = np.where(gaps[seen], -99.0, totals[seen])
        else:
            grid[rows, days] = values
        columns.append(grid)
    return WeatherSeries(path.name, nbyr, tstep, lat, lon, elev, first_year, tuple(columns))


@lru_cache(maxsize=1024)
def _cached(path: str, mtime_ns: int, size: int) -> WeatherSeries | None:
    del mtime_ns, size  # part of the cache key only
    return _parse(Path(path))


def read_weather_series(path: Path) -> WeatherSeries | None:
    """Read an observed weather file, or None when it is missing or unreadable."""
    try:
        stat = path.stat()
    except OSError:
        return None
    return _cached(str(path), stat.st_mtime_ns, stat.st_size)


__all__ = ["MISSING_AT_OR_BELOW", "SLOTS", "WeatherSeries", "is_missing", "read_weather_series"]
