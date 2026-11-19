"""Pre-run ``wx.*`` checks of the climate data itself, and the printed years against it.

``wx.source_consistency`` checks that the weather files are wired up;
these checks look at what the files hold: precipitation generated
everywhere, missing days, the density of the rain gauges, weather
generator statistics that are out of range or unrealistic (dew point,
solar radiation), impossible daily values, an observed record far from its generator, and
station elevations the elevation lapse rates rely on. The printed years
are compared with the years the observed data cover
(``setup.printed_years_vs_observed``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np

from swatplus_ai.diagnostics.checks._climate import (
    MONTHS,
    VARIABLE_NAMES,
    WEATHER_VARS,
    basin_area_km2,
    is_generated,
    month_solar_max,
    monthly_humidity,
    named,
    observed_files,
    reads_as_humidity,
    series,
    simulated_years,
    top_of_atmosphere,
    used_generators,
    wgn_stations,
)
from swatplus_ai.diagnostics.registry import CheckResult, register_check
from swatplus_ai.parser.inputs.weather_series import SLOTS

if TYPE_CHECKING:
    from swatplus_ai.parser.inputs.weather_series import WeatherSeries
    from swatplus_ai.parser.txtinout import TxtInOutProject


# ---------------------------------------------------------------------------
# wx.precipitation_generated
# ---------------------------------------------------------------------------


@register_check("wx_precipitation_generated")
def wx_precipitation_generated(project: TxtInOutProject) -> CheckResult | None:
    """Warn when every weather station generates its precipitation.

    A station whose ``weather-sta.cli`` ``pcp`` is ``sim`` (or null)
    takes its daily rainfall from the ``weather-wgn.cli`` statistics. If
    all stations do, no observed storm reaches the model.
    """
    sta = project.weather_sta
    if sta is None or not sta.rows:
        return None
    if not all(is_generated(r.pcp) for r in sta.rows):
        return None
    return CheckResult(location="weather-sta.cli", evidence={"stations": len(sta.rows)})


# ---------------------------------------------------------------------------
# wx.missing_data
# ---------------------------------------------------------------------------

MISSING_SHARE_LIMIT = 0.10  # modelling practice; the SWAT+ I/O docs give no limit
_YEARS_NAMED = 6


def _missing_share(valid: np.ndarray, first_year: int, year: int, first: int, last: int) -> float:
    """Share of days ``first``..``last`` of ``year`` with no observed value."""
    index = year - first_year
    if not 0 <= index < valid.shape[0]:
        return 1.0
    return 1.0 - float(valid[index, first : last + 1].sum()) / (last - first + 1)


def _years_text(years: list[tuple[int, float]]) -> str:
    shown = [f"{y} ({share * 100:.0f}%)" for y, share in years[:_YEARS_NAMED]]
    hidden = len(years) - _YEARS_NAMED
    return ", ".join(shown) + (f" (+{hidden} more years)" if hidden > 0 else "")


@register_check("wx_missing_data")
def wx_missing_data(project: TxtInOutProject) -> list[CheckResult]:
    """Warn about observed files with a simulated year more than 10% missing.

    A day is missing when its value is -99 (any value at or below -97)
    or when it falls outside the file's record: SWAT+ then generates it
    from the station's weather generator, without a message
    (``climate_control.f90``). One finding per variable, naming each
    file and its years with the share missing. The SWAT+ documentation
    gives no limit; 10% per year is modelling practice.
    """
    years = simulated_years(project)
    if not years:
        return []
    results: list[CheckResult] = []
    for var in WEATHER_VARS:
        flagged: list[str] = []
        detail: dict[str, list[tuple[int, float]]] = {}
        for filename in sorted(observed_files(project, var)):
            data = series(project, var, filename)
            if data is None:
                continue  # wx.source_consistency reports a file SWAT+ cannot open
            valid = data.valid()
            bad = [
                (year, share)
                for year, first, last in years
                if (share := _missing_share(valid, data.first_year, year, first, last))
                > MISSING_SHARE_LIMIT
            ]
            if bad:
                detail[filename] = bad
                flagged.append(f"{filename}: {_years_text(bad)}")
        if not flagged:
            continue
        results.append(
            CheckResult(
                location=f"{var}.cli",
                evidence={
                    "variable": VARIABLE_NAMES[var],
                    "count": len(flagged),
                    "files": named(flagged),
                    "limit": f"{MISSING_SHARE_LIMIT * 100:.0f}%",
                    "years": {f: [y for y, _ in v] for f, v in detail.items()},
                },
            ),
        )
    return results


# ---------------------------------------------------------------------------
# setup.printed_years_vs_observed
# ---------------------------------------------------------------------------


def _ranges(years: list[int]) -> str:
    """``[1980, 1981, 1982, 1990]`` -> ``"1980-1982, 1990"``."""
    if not years:
        return ""
    parts: list[str] = []
    start = prev = years[0]
    for y in years[1:]:
        if y == prev + 1:
            prev = y
            continue
        parts.append(f"{start}-{prev}" if prev > start else f"{start}")
        start = prev = y
    parts.append(f"{start}-{prev}" if prev > start else f"{start}")
    return ", ".join(parts)


def _longest_run(years: set[int]) -> tuple[int, int] | None:
    best: tuple[int, int] | None = None
    for y in sorted(years):
        if y - 1 in years:
            continue
        end = y
        while end + 1 in years:
            end += 1
        if best is None or end - y > best[1] - best[0]:
            best = (y, end)
    return best


def _flow_years(project: TxtInOutProject) -> set[int] | None:
    observed = getattr(project, "observed", None)
    gauges = getattr(observed, "gauges", None)
    if not gauges:
        return None
    years: set[int] = set()
    for gauge in gauges:
        if gauge.first_date is None or gauge.last_date is None:
            continue
        years.update(range(gauge.first_date.year, gauge.last_date.year + 1))
    return years or None


def _rain_years(project: TxtInOutProject) -> set[int] | None:
    """Years with an observed rain day in some file; None when no file can be read."""
    years: set[int] = set()
    read = False
    for filename in observed_files(project, "pcp"):
        data = series(project, "pcp", filename)
        if data is None:
            continue  # wx.source_consistency reports it
        read = True
        rows = np.nonzero(data.valid().any(axis=1))[0]
        years.update(data.first_year + int(r) for r in rows)
    return years if read else None


def _years(n: int) -> str:
    return f"{n} year{'s' if n != 1 else ''}"


@register_check("setup_printed_years_vs_observed")
def setup_printed_years_vs_observed(project: TxtInOutProject) -> CheckResult | None:
    """Warn when printed years have no observed streamflow or no observed precipitation.

    The printed years are those after the warm-up (``time.sim`` start
    plus ``print.prt`` ``nyskip``, to the end). A printed year that no
    gauge observes cannot be compared with streamflow, and one without
    any observed rainfall runs on generated rain. The finding names the
    years the observed streamflow and precipitation share. The gauges
    are those imported on Home; without them only the rainfall is
    compared.
    """
    ts = project.time_sim
    first = ts.yrc_start + project.print_prt.nyskip
    if first > ts.yrc_end:
        return None  # setup.warmup_length reports a run that prints nothing
    printed = set(range(first, ts.yrc_end + 1))
    flow = _flow_years(project)
    rain = _rain_years(project)
    problems: list[str] = []
    if flow is not None and (no_flow := sorted(printed - flow)):
        problems.append(f"{_years(len(no_flow))} without observed streamflow ({_ranges(no_flow)})")
    if rain is not None and (no_rain := sorted(printed - rain)):
        problems.append(
            f"{_years(len(no_rain))} without observed precipitation ({_ranges(no_rain)})"
        )
    if not problems:
        return None
    if flow is not None and rain is not None:
        covered, data = flow & rain, "streamflow and precipitation"
    elif flow is not None:
        covered, data = flow, "streamflow"
    else:
        covered, data = rain or set(), "precipitation"
    window = _longest_run(covered)
    advice = (
        f" The observed {data} cover {window[0]}-{window[1]}: choose a run (time.sim) and a "
        "warm-up (print.prt nyskip) whose printed years fall in it."
        if window is not None
        else f" The observed {data} share no year."
    )
    reason = f"The printed years {first}-{ts.yrc_end} include {' and '.join(problems)}.{advice}"
    return CheckResult(
        location="time.sim",
        evidence={
            "reason": reason,
            "printed": f"{first}-{ts.yrc_end}",
            "window": f"{window[0]}-{window[1]}" if window is not None else None,
        },
    )


# ---------------------------------------------------------------------------
# wx.precipitation_density
# ---------------------------------------------------------------------------

WMO_KM2_PER_STATION = 250.0  # WMO-No. 168 (2008), Table I.2.6: mountains, non-recording


@register_check("wx_precipitation_density")
def wx_precipitation_density(project: TxtInOutProject) -> CheckResult | None:
    """Warn when the basin has more than 250 km² per observed precipitation station.

    The stations are the distinct observed precipitation files of
    ``weather-sta.cli`` (``sim`` does not count; with none, the rule
    ``wx.precipitation_generated`` applies). 250 km² is the smallest of
    the WMO-No. 168 minimum network densities for non-recording gauges
    (mountains); the message gives the interior plains, hilly and
    coastal values too, and leaves the choice to the modeller.
    """
    sta = project.weather_sta
    if sta is None:
        return None
    gauges = {r.pcp for r in sta.rows if not is_generated(r.pcp)}
    area = basin_area_km2(project)
    if not gauges or area <= 0.0:
        return None
    per_station = area / len(gauges)
    if per_station <= WMO_KM2_PER_STATION:
        return None
    return CheckResult(
        location="weather-sta.cli",
        evidence={
            "km2_per_station": f"{per_station:,.0f}",
            "area_km2": round(area, 1),
            "stations": len(gauges),
        },
    )


# ---------------------------------------------------------------------------
# wx.wgn_dew_point
# ---------------------------------------------------------------------------

HUMIDITY_TOO_DRY = 0.25  # in a month with 10 or more wet days
WET_MONTH_DAYS = 10.0
_COLD_STATION_C = 5.0


@register_check("wx_wgn_dew_point")
def wx_wgn_dew_point(project: TxtInOutProject) -> CheckResult | None:
    """Warn about weather generator dew points that give an unrealistic humidity.

    SWAT+ turns ``dew_ave`` into each month's mean relative humidity,
    ``e(dew_ave) / e(mean temperature)`` (``cli_rhgen.f90``), unless all
    twelve values are between 0 and 1, which it reads as the humidity
    itself (``cli_initwgn.f90``). Reported per generator station that a
    weather station uses: a humidity above 1 (a dew point above the mean
    temperature), one below 25% in a month with 10 or more wet days, and
    a cold station whose values SWAT+ reads as humidity although they may
    be dew points near 0 °C.
    """
    used = used_generators(project)
    details: list[str] = []
    for wgn in wgn_stations(project):
        if wgn.name not in used:
            continue
        rh = monthly_humidity(wgn)
        high = [MONTHS[i] for i, v in enumerate(rh) if v > 1.0]
        dry = [
            MONTHS[i]
            for i, v in enumerate(rh)
            if v < HUMIDITY_TOO_DRY and wgn.months[i].pcp_days >= WET_MONTH_DAYS
        ]
        notes: list[str] = []
        if high:
            notes.append(f"above 100% in {', '.join(high)} (dew point above the mean temperature)")
        if dry:
            lowest = min(rh[MONTHS.index(m)] for m in dry)
            notes.append(
                f"as low as {lowest * 100:.0f}% in months with {WET_MONTH_DAYS:.0f} or more "
                f"wet days ({', '.join(dry)})"
            )
        mean_t = sum((m.tmp_max_ave + m.tmp_min_ave) / 2.0 for m in wgn.months) / 12.0
        if reads_as_humidity(wgn) and mean_t < _COLD_STATION_C:
            notes.append(
                "values between 0 and 1 in every month, read as humidity; at a mean "
                f"temperature of {mean_t:.1f} °C they may be dew points"
            )
        if notes:
            details.append(f"{wgn.name}: {'; '.join(notes)}")
    if not details:
        return None
    return CheckResult(
        location="weather-wgn.cli",
        evidence={"count": len(details), "stations": named(details)},
    )


# ---------------------------------------------------------------------------
# wx.wgn_ranges
# ---------------------------------------------------------------------------

# weather-wgn.cli monthly fields and their ranges in the SWAT+ I/O documentation.
WGN_RANGES: tuple[tuple[str, float, float], ...] = (
    ("tmp_max_ave", -30.0, 50.0),
    ("tmp_min_ave", -40.0, 40.0),
    ("tmp_max_sd", 0.1, 100.0),
    ("tmp_min_sd", 0.1, 30.0),
    ("pcp_ave", 0.0, 600.0),
    ("pcp_sd", 0.1, 50.0),
    ("pcp_skew", -50.0, 20.0),
    ("wet_dry", 0.0, 0.95),
    ("wet_wet", 0.0, 0.95),
    ("pcp_days", 0.0, 31.0),
    ("pcp_hhr", 0.0, 125.0),
    ("slr_ave", 0.0, 750.0),
    ("dew_ave", -50.0, 25.0),
    ("wnd_ave", 0.0, 100.0),
)
_DRY_MONTH_FIELDS = frozenset({"pcp_sd", "pcp_skew"})


@register_check("wx_wgn_ranges")
def wx_wgn_ranges(project: TxtInOutProject) -> CheckResult | None:
    """Warn about weather generator statistics outside the documented ranges.

    The ranges are those of the SWAT+ I/O documentation for
    ``weather-wgn.cli``, plus a mean minimum temperature above the mean
    maximum. The spread and skew of precipitation are not checked in a
    month without precipitation. Only generator stations a weather
    station uses are checked.
    """
    used = used_generators(project)
    values: list[str] = []
    for wgn in wgn_stations(project):
        if wgn.name not in used:
            continue
        for i, month in enumerate(wgn.months):
            for name, low, high in WGN_RANGES:
                if name in _DRY_MONTH_FIELDS and month.pcp_ave <= 0.0:
                    continue
                value = getattr(month, name)
                if not low <= value <= high:
                    values.append(
                        f"{wgn.name} {MONTHS[i]} {name} = {value:g} ({low:g} to {high:g})"
                    )
            if month.tmp_min_ave > month.tmp_max_ave:
                values.append(
                    f"{wgn.name} {MONTHS[i]} tmp_min_ave {month.tmp_min_ave:g} above "
                    f"tmp_max_ave {month.tmp_max_ave:g}"
                )
    if not values:
        return None
    return CheckResult(
        location="weather-wgn.cli",
        evidence={"count": len(values), "values": named(values)},
    )


# ---------------------------------------------------------------------------
# wx.wgn_solar
# ---------------------------------------------------------------------------


@register_check("wx_wgn_solar")
def wx_wgn_solar(project: TxtInOutProject) -> CheckResult | None:
    """Warn when a generator's mean solar radiation exceeds the most the latitude allows.

    The limit is the month's largest daily maximum radiation as SWAT+
    computes it from the latitude and the day (``solradmx`` of
    ``cli_clgen.f90``). A mean above it is usually a unit: ``slr_ave`` is
    in MJ/m²/day, and the same radiation in W/m² is 11.6 times larger.
    """
    used = used_generators(project)
    details: list[str] = []
    for wgn in wgn_stations(project):
        if wgn.name not in used:
            continue
        months = [
            f"{MONTHS[i]} {m.slr_ave:g} > {limit:.1f}"
            for i, m in enumerate(wgn.months)
            if m.slr_ave > (limit := month_solar_max(wgn.lat, i + 1))
        ]
        if months:
            details.append(f"{wgn.name} (lat {wgn.lat:g}): {', '.join(months)}")
    if not details:
        return None
    return CheckResult(
        location="weather-wgn.cli",
        evidence={"count": len(details), "stations": named(details)},
    )


# ---------------------------------------------------------------------------
# wx.wgn_missing
# ---------------------------------------------------------------------------


@register_check("wx_wgn_missing")
def wx_wgn_missing(project: TxtInOutProject) -> CheckResult | None:
    """Warn when the project has no weather generator data, or stations without a generator.

    The weather generator data (``weather-wgn.cli``) comes from the SWAT+
    Editor when the user imports it. Reported when ``file.cio`` names no
    ``weather-wgn.cli``, when the file is not in the project folder or
    holds no station, and when stations of ``weather-sta.cli`` name no
    generator (null). Without a generator, SWAT+ uses an empty one, all
    zeros (``cli_wgnread.f90``). A station that names a generator the
    file does not have is ``setup.weather_links``'s to report.
    """
    from swatplus_ai.parser.inputs.file_cio import CioSlot

    sta = project.weather_sta
    if sta is None or not sta.rows:
        return None
    if project.weather_wgn is None or not project.weather_wgn.stations:
        wgn_file = project.file_cio.file_for(CioSlot("climate", 2, "weather-wgn.cli"))
        if wgn_file is None:
            reason = "file.cio names no weather generator file (weather-wgn.cli)"
        elif project.weather_wgn is None:
            reason = f"file.cio names {wgn_file}, which is not in the project folder"
        else:
            reason = f"{wgn_file} holds no weather generator station"
        stations = [r.name for r in sta.rows]
    else:
        stations = [r.name for r in sta.rows if r.wgn is None]
        if not stations:
            return None
        reason = (
            f"{len(stations)} of the {len(sta.rows)} weather stations of weather-sta.cli name "
            f"no weather generator: {named(stations)}"
        )
    return CheckResult(
        location="weather-wgn.cli",
        evidence={"reason": reason, "stations": stations},
    )


# ---------------------------------------------------------------------------
# wx.observed_ranges
# ---------------------------------------------------------------------------


def _impossible_days(var: str, data: WeatherSeries) -> tuple[int, str]:
    """Days of ``data`` with a value no station can measure, and what is wrong with them."""
    valid = data.valid()
    first = data.columns[0]
    if var == "tmp":
        if len(data.columns) < 2:
            return 0, "maximum below the minimum"
        bad = valid & (first < data.columns[1])
        return int(bad.sum()), "maximum below the minimum"
    if var == "slr":
        top = np.array([0.0, *(top_of_atmosphere(data.lat, day) for day in range(1, SLOTS))])
        bad = valid & (first > top)
        return int(bad.sum()), (
            "above the radiation at the top of the atmosphere (a unit other than MJ/m²)"
        )
    if var == "hmd":
        bad = valid & ((first < 0.0) | (first > 1.0))
        return int(bad.sum()), "outside 0-1 (SWAT+ reads a fraction; 75 means 75 %)"
    bad = valid & (first < 0.0)
    return int(bad.sum()), "negative"


@register_check("wx_observed_ranges")
def wx_observed_ranges(project: TxtInOutProject) -> list[CheckResult]:
    """Warn about observed daily values that no station can measure.

    Per variable: a maximum temperature below the minimum, negative
    precipitation or wind speed (other than the -99 that marks a missing
    day), a relative humidity outside 0-1 (SWAT+ reads a fraction, so 75
    is read as 7500 %), and a solar radiation above the radiation at the
    top of the atmosphere for the file's latitude and day. SWAT+ uses
    these values as they are. One finding per variable, counting the
    days per file.
    """
    results: list[CheckResult] = []
    for var in WEATHER_VARS:
        files: list[str] = []
        what = ""
        total = 0
        for filename in sorted(observed_files(project, var)):
            data = series(project, var, filename)
            if data is None:
                continue
            count, what = _impossible_days(var, data)
            if count:
                files.append(f"{filename} ({count} days)")
                total += count
        if not files:
            continue
        results.append(
            CheckResult(
                location=f"{var}.cli",
                evidence={
                    "variable": VARIABLE_NAMES[var],
                    "problem": what,
                    "days": total,
                    "files": named(files),
                },
            ),
        )
    return results


# ---------------------------------------------------------------------------
# wx.observed_vs_wgn
# ---------------------------------------------------------------------------

ANNUAL_PRECIP_DIFF = 0.30
_MIN_VALID_DAYS = 365


@register_check("wx_observed_vs_wgn")
def wx_observed_vs_wgn(project: TxtInOutProject) -> CheckResult | None:
    """Warn when a station's observed annual precipitation is far from its generator's.

    The generator's annual precipitation is the sum of its twelve
    ``pcp_ave``; the observed one is the mean of the file's valid days
    times 365.25 (at least a year of valid days). A difference above 30%
    (modelling practice) points to a generator of another place or a
    unit mix-up, and the generator fills the station's missing days.
    """
    sta = project.weather_sta
    if sta is None:
        return None
    generators = {s.name: s for s in wgn_stations(project)}
    files = observed_files(project, "pcp")
    details: list[str] = []
    seen: set[tuple[str, str]] = set()
    for row in sta.rows:
        wgn = generators.get(row.wgn) if row.wgn is not None else None
        if wgn is None or row.pcp not in files or (row.pcp, wgn.name) in seen:
            continue
        seen.add((row.pcp, wgn.name))
        data = series(project, "pcp", row.pcp)
        if data is None:
            continue
        valid = data.columns[0][data.valid()]
        expected = sum(m.pcp_ave for m in wgn.months)
        if valid.size < _MIN_VALID_DAYS or expected <= 0.0:
            continue
        observed = float(valid.mean()) * 365.25
        diff = (observed - expected) / expected
        if abs(diff) > ANNUAL_PRECIP_DIFF:
            details.append(
                f"{row.pcp} {observed:.0f} mm/yr vs {wgn.name} {expected:.0f} mm/yr "
                f"({diff * 100:+.0f}%)"
            )
    if not details:
        return None
    return CheckResult(
        location="weather-wgn.cli",
        evidence={"count": len(details), "stations": named(details), "limit": "30%"},
    )


# ---------------------------------------------------------------------------
# wx.lapse_elevations
# ---------------------------------------------------------------------------

_LAPSE_OBJECT_ELEV_M = 100.0


@register_check("wx_lapse_elevations")
def wx_lapse_elevations(project: TxtInOutProject) -> CheckResult | None:
    """Warn when the elevation lapse rates rely on station elevations of 0.

    With ``lapse`` on (``codes.bsn``), SWAT+ adds ``plaps × (object
    elevation − gauge elevation) / 1000`` mm to every day's precipitation
    and ``tlaps × (gauge elevation − object elevation) / 1000`` °C to the
    temperature (``cli_lapse.f90``, ``hru_control.f90``). The gauge is the
    observed file's header, or the weather generator for a generated
    variable. A gauge at 0 m serving HRUs well above it (over 100 m on
    average) usually means a missing elevation, and the correction is
    then large.
    """
    if getattr(project.codes_bsn, "lapse", 0) != 1 or project.hru_con is None:
        return None
    sta = project.weather_sta
    if sta is None:
        return None
    stations = {r.name: r for r in sta.rows}
    generators = {s.name: s for s in wgn_stations(project)}
    elevations: dict[str, list[float]] = {}
    for hru in project.hru_con.rows:
        elevations.setdefault(hru.wst, []).append(hru.elev)
    prm = project.parameters_bsn
    details: list[str] = []
    for name, elevs in sorted(elevations.items()):
        row = stations.get(name)
        if row is None:
            continue
        mean = sum(elevs) / len(elevs)
        if mean <= _LAPSE_OBJECT_ELEV_M:
            continue
        for var, rate, unit in (("pcp", prm.plaps, "mm/day"), ("tmp", prm.tlaps, "°C")):
            value = getattr(row, var)
            if is_generated(value):
                wgn = generators.get(row.wgn) if row.wgn is not None else None
                gauge, elev = (wgn.name, wgn.elev) if wgn is not None else (None, None)
            else:
                data = series(project, var, value)
                gauge, elev = (value, data.elev) if data is not None else (None, None)
            if gauge is None or elev is None or elev != 0.0:
                continue
            shift = rate * mean / 1000.0 * (1 if var == "pcp" else -1)
            details.append(
                f"{name} {var} from {gauge} at 0 m, HRUs at {mean:.0f} m on average: "
                f"{shift:+.1f} {unit}"
            )
    if not details:
        return None
    return CheckResult(
        location="codes.bsn",
        evidence={
            "count": len(details),
            "stations": named(details),
            "plaps": prm.plaps,
            "tlaps": prm.tlaps,
        },
    )


__all__ = [
    "setup_printed_years_vs_observed",
    "wx_lapse_elevations",
    "wx_missing_data",
    "wx_observed_ranges",
    "wx_observed_vs_wgn",
    "wx_precipitation_density",
    "wx_precipitation_generated",
    "wx_wgn_dew_point",
    "wx_wgn_missing",
    "wx_wgn_ranges",
    "wx_wgn_solar",
]
