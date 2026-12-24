"""Shared helpers of the climate checks: observed files, simulated days, SWAT+ formulas.

The formulas follow the SWAT+ source (61.0.2.61) so a check judges a
value the way the model will use it: the vapour pressure of ``ee.f90``,
the maximum solar radiation of ``cli_clgen.f90``, and the dew point to
relative humidity conversion of ``cli_initwgn.f90`` and ``cli_rhgen.f90``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

from swatplus_studio.diagnostics.checks.setup import run_days
from swatplus_studio.diagnostics.checks.wx import _declared_path, _opened_name
from swatplus_studio.parser.inputs.weather_series import SLOTS, parse_weather_series

if TYPE_CHECKING:
    from swatplus_studio.parser.inputs.weather_wgn_cli import WgnStation
    from swatplus_studio.parser.txtinout import TxtInOutProject

WEATHER_VARS: tuple[str, ...] = ("pcp", "tmp", "slr", "hmd", "wnd")
VARIABLE_NAMES: dict[str, str] = {
    "pcp": "precipitation",
    "tmp": "temperature",
    "slr": "solar radiation",
    "hmd": "relative humidity",
    "wnd": "wind speed",
}
_INDEX_ATTR = {var: f"{var}_cli" for var in WEATHER_VARS}

# Names listed in a finding; the rest are counted.
MAX_NAMED = 10


def named(items: list[str], limit: int = MAX_NAMED) -> str:
    hidden = len(items) - limit
    return ", ".join(items[:limit]) + (f" (+{hidden} more)" if hidden > 0 else "")


def is_generated(value: str | None) -> bool:
    """A ``weather-sta.cli`` cell SWAT+ fills from the weather generator."""
    return value is None or value == "sim"


def observed_files(project: TxtInOutProject, var: str) -> dict[str, list[str]]:
    """Observed file -> stations that use it, for the files SWAT+ reads for ``var``.

    A file counts when a station names it and the variable's index
    (``pcp.cli`` ...) lists it: a file missing from the index is never
    read (``wx.source_consistency`` reports it).
    """
    sta = project.weather_sta
    index = getattr(project, _INDEX_ATTR[var])
    if sta is None or index is None:
        return {}
    listed = set(index.filenames)
    files: dict[str, list[str]] = {}
    for row in sta.rows:
        value = getattr(row, var)
        if is_generated(value) or value not in listed:
            continue
        files.setdefault(value, []).append(row.name)
    return files


@dataclass(frozen=True)
class SeriesSummary:
    """What the climate checks need from one observed file, read once.

    A project can have thousands of weather files; keeping their days in
    memory would take hundreds of MB, so each file is reduced to this as
    soon as it is read (a few hundred bytes).
    """

    name: str
    lat: float
    lon: float
    elev: float
    years_with_data: frozenset[int]  # years with at least one observed day
    missing_share: dict[int, float]  # simulated year -> share of its days missing
    impossible_days: int  # days no station can measure (see IMPOSSIBLE)
    valid_days: int  # days observed in every column
    valid_sum: float  # sum of the first column over those days


# What an impossible day is, per variable (wx.observed_ranges).
IMPOSSIBLE: dict[str, str] = {
    "pcp": "negative",
    "tmp": "maximum below the minimum",
    "slr": "above the radiation at the top of the atmosphere (a unit other than MJ/m²)",
    "hmd": "outside 0-1 (SWAT+ reads a fraction; 75 means 75 %)",
    "wnd": "negative",
}


@lru_cache(maxsize=256)
def _top_by_day(lat: float) -> np.ndarray:
    return np.array([0.0, *(top_of_atmosphere(lat, day) for day in range(1, SLOTS))])


@lru_cache(maxsize=16384)
def _summarize(
    path: str, mtime_ns: int, size: int, var: str, years: tuple[tuple[int, int, int], ...]
) -> SeriesSummary | None:
    del mtime_ns, size  # part of the cache key only
    data = parse_weather_series(Path(path))
    if data is None:
        return None
    valid = data.valid()
    first = data.columns[0]
    with_data = frozenset(data.first_year + int(r) for r in np.nonzero(valid.any(axis=1))[0])
    shares: dict[int, float] = {}
    for year, start, end in years:
        index = year - data.first_year
        if 0 <= index < valid.shape[0]:
            shares[year] = 1.0 - float(valid[index, start : end + 1].sum()) / (end - start + 1)
        else:
            shares[year] = 1.0
    if var == "tmp":
        bad = valid & (first < data.columns[1]) if len(data.columns) > 1 else valid & False
    elif var == "slr":
        bad = valid & (first > _top_by_day(data.lat))
    elif var == "hmd":
        bad = valid & ((first < 0.0) | (first > 1.0))
    else:
        bad = valid & (first < 0.0)
    return SeriesSummary(
        name=data.name,
        lat=data.lat,
        lon=data.lon,
        elev=data.elev,
        years_with_data=with_data,
        missing_share=shares,
        impossible_days=int(bad.sum()),
        valid_days=int(valid.sum()),
        valid_sum=float(first[valid].sum()),
    )


def summary(project: TxtInOutProject, var: str, filename: str) -> SeriesSummary | None:
    """The summary of an observed file as SWAT+ opens it (file.cio's path line), or None."""
    path = project.folder / _opened_name(_declared_path(project, var), filename)
    try:
        stat = path.stat()
    except OSError:
        return None
    years = tuple(simulated_years(project))
    return _summarize(str(path), stat.st_mtime_ns, stat.st_size, var, years)


def days_in_year(year: int) -> int:
    leap = year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)
    return 366 if leap else 365


def simulated_years(project: TxtInOutProject) -> list[tuple[int, int, int]]:
    """``(year, first day, last day)`` of each year that SWAT+ runs."""
    ts = project.time_sim
    if ts.yrc_end < ts.yrc_start:
        return []
    start, end = run_days(project)
    years: list[tuple[int, int, int]] = []
    for year in range(ts.yrc_start, ts.yrc_end + 1):
        first = start if year == ts.yrc_start else 1
        last = end if year == ts.yrc_end else days_in_year(year)
        if last >= first:
            years.append((year, first, last))
    return years


def ee(temp_c: float) -> float:
    """Saturation vapour pressure (kPa) at ``temp_c``, as ``ee.f90`` computes it."""
    if temp_c + 237.3 == 0.0:
        return 0.0
    return math.exp((16.78 * temp_c - 116.9) / (temp_c + 237.3))


def reads_as_humidity(station: WgnStation) -> bool:
    """True when SWAT+ reads ``dew_ave`` as relative humidity (all 12 months in 0-1)."""
    return all(0.0 <= m.dew_ave <= 1.0 for m in station.months)


def monthly_humidity(station: WgnStation) -> list[float]:
    """Mean relative humidity (fraction) of each month, as ``cli_rhgen.f90`` derives it."""
    if reads_as_humidity(station):
        return [m.dew_ave for m in station.months]
    values: list[float] = []
    for m in station.months:
        tmean = (m.tmp_max_ave + m.tmp_min_ave) / 2.0
        sat = ee(tmean)
        values.append(ee(m.dew_ave) / sat if sat > 0.0 else 0.0)
    return values


def _sun(lat_deg: float, jday: int) -> tuple[float, float, float, float]:
    lat = math.radians(lat_deg)
    sd = math.asin(0.4 * math.sin((jday - 82.0) / 58.09))
    dd = 1.0 + 0.033 * math.cos(jday / 58.09)
    sdlat = -math.sin(lat) * math.tan(sd) / math.cos(lat) if math.cos(lat) else 0.0
    if sdlat > 1.0:
        h = 0.0
    elif sdlat >= -1.0:
        h = math.acos(sdlat)
    else:
        h = 3.1416
    ys = math.sin(lat) * math.sin(sd)
    yc = math.cos(lat) * math.cos(sd)
    return dd, h, ys, yc


def solar_max(lat_deg: float, jday: int) -> float:
    """Maximum possible solar radiation (MJ/m²/day), ``solradmx`` of ``cli_clgen.f90``."""
    dd, h, ys, yc = _sun(lat_deg, jday)
    return max(0.0, 30.0 * dd * (h * ys + yc * math.sin(h)))


def top_of_atmosphere(lat_deg: float, jday: int) -> float:
    """Daily extraterrestrial radiation (MJ/m²/day): no surface value can exceed it."""
    dd, h, ys, yc = _sun(lat_deg, jday)
    return max(0.0, 37.59 * dd * (h * ys + yc * math.sin(h)))


# First day of year of each month (non-leap), and the days of each month.
MONTH_START = (1, 32, 60, 91, 121, 152, 182, 213, 244, 274, 305, 335)
MONTH_DAYS = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def month_solar_max(lat_deg: float, month: int) -> float:
    """Largest daily ``solradmx`` within ``month`` (1-12)."""
    start = MONTH_START[month - 1]
    return max(solar_max(lat_deg, d) for d in range(start, start + MONTH_DAYS[month - 1]))


def wgn_stations(project: TxtInOutProject) -> tuple[WgnStation, ...]:
    """The weather generator stations (none when ``weather-wgn.cli`` was not read)."""
    wgn = project.weather_wgn
    return wgn.stations if wgn is not None else ()


def used_generators(project: TxtInOutProject) -> dict[str, list[str]]:
    """WGN station -> weather stations that use it."""
    sta = project.weather_sta
    if sta is None:
        return {}
    used: dict[str, list[str]] = {}
    for row in sta.rows:
        if row.wgn is not None:
            used.setdefault(row.wgn, []).append(row.name)
    return used


def basin_area_km2(project: TxtInOutProject) -> float:
    """Basin area: ``object.cnt`` ``tot_area`` (ha), else the HRU areas of ``hru.con``."""
    cnt = project.object_cnt
    if cnt is not None and cnt.tot_area > 0:
        return cnt.tot_area / 100.0
    if project.hru_con is not None:
        return sum(r.area for r in project.hru_con.rows) / 100.0
    return 0.0


__all__ = [
    "MAX_NAMED",
    "MONTHS",
    "VARIABLE_NAMES",
    "WEATHER_VARS",
    "basin_area_km2",
    "days_in_year",
    "ee",
    "is_generated",
    "month_solar_max",
    "monthly_humidity",
    "named",
    "observed_files",
    "reads_as_humidity",
    "simulated_years",
    "solar_max",
    "summary",
    "top_of_atmosphere",
    "used_generators",
    "wgn_stations",
]
