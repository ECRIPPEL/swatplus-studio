"""Tests for the climate data rules (``wx.*`` of ``checks/wx_climate.py``) and
``setup.printed_years_vs_observed``."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from swatplus_ai.diagnostics import DiagnosticEngine, Finding
from swatplus_ai.parser.txtinout import TxtInOutProject

_YEARS = range(2000, 2010)  # the clean project's run (nyskip 3: prints 2003-2009)


def _findings(project: TxtInOutProject, rule: str) -> list[Finding]:
    engine = DiagnosticEngine.from_builtin_rules()
    return [f for f in engine.run(project, stage="setup") if f.rule_ref == rule]


def _days(year: int) -> int:
    return 366 if year % 4 == 0 and (year % 100 != 0 or year % 400 == 0) else 365


def _write(
    folder: Path,
    name: str,
    *,
    value: str | float = 2.0,
    years: range = _YEARS,
    blank_years: tuple[int, ...] = (),
    lat: float = -26.9,
    lon: float = -50.66,
    elev: float = 1067.0,
) -> None:
    lines = [f"{name}: test", "nbyr tstep lat lon elev", f"{len(years)} 0 {lat} {lon} {elev}"]
    for year in years:
        for day in range(1, _days(year) + 1):
            cell = "-99.0" if year in blank_years else str(value)
            lines.append(f"{year} {day} {cell}")
    (folder / name).write_text("\n".join(lines) + "\n", encoding="utf-8")


@pytest.fixture
def raw(minimal_project: Path) -> TxtInOutProject:
    return TxtInOutProject.read(minimal_project)


def _climate(
    clean: TxtInOutProject, raw: TxtInOutProject, folder: Path, **cells: str
) -> TxtInOutProject:
    """The clean project in ``folder``, sta001 observing the variables in ``cells``."""
    sta = clean.weather_sta
    assert sta is not None and raw.pcp_cli is not None
    row = sta.rows[0].model_copy(update=cells)
    update: dict[str, object] = {
        "folder": folder,
        "weather_sta": sta.model_copy(update={"rows": (row, *sta.rows[1:])}),
    }
    for var, filename in cells.items():
        update[f"{var}_cli"] = raw.pcp_cli.model_copy(update={"filenames": (filename,)})
    return clean.model_copy(update=update)


def _wgn(project: TxtInOutProject, month: int = 0, **fields: float) -> TxtInOutProject:
    wgn = project.weather_wgn
    assert wgn is not None
    station = wgn.stations[0]
    months = list(station.months)
    months[month] = months[month].model_copy(update=fields)
    stations = (station.model_copy(update={"months": tuple(months)}), *wgn.stations[1:])
    return project.model_copy(update={"weather_wgn": wgn.model_copy(update={"stations": stations})})


# --- wx.precipitation_generated ----------------------------------------------------------


def test_generated_precipitation_everywhere(clean_setup_project: TxtInOutProject) -> None:
    rule = "wx.precipitation_generated"
    assert _findings(clean_setup_project, rule) == []
    sta = clean_setup_project.weather_sta
    assert sta is not None
    rows = tuple(r.model_copy(update={"pcp": "sim"}) for r in sta.rows)
    project = clean_setup_project.model_copy(
        update={"weather_sta": sta.model_copy(update={"rows": rows})}
    )
    (f,) = _findings(project, rule)
    assert f.message.startswith("Every weather station (2) generates its precipitation")


# --- wx.missing_data ---------------------------------------------------------------------


def test_years_with_missing_days_are_named(
    clean_setup_project: TxtInOutProject, raw: TxtInOutProject, tmp_path: Path
) -> None:
    _write(tmp_path, "sta001.pcp", years=range(2002, 2010), blank_years=(2006,))
    project = _climate(clean_setup_project, raw, tmp_path, pcp="sta001.pcp")
    (f,) = _findings(project, "wx.missing_data")
    assert f.evidence["years"] == {"sta001.pcp": [2000, 2001, 2006]}
    assert "sta001.pcp: 2000 (100%), 2001 (100%), 2006 (100%)" in f.message
    assert "1 observed precipitation file(s)" in f.message


def test_a_complete_record_is_silent(
    clean_setup_project: TxtInOutProject, raw: TxtInOutProject, tmp_path: Path
) -> None:
    _write(tmp_path, "sta001.pcp")
    project = _climate(clean_setup_project, raw, tmp_path, pcp="sta001.pcp")
    assert _findings(project, "wx.missing_data") == []


# --- setup.printed_years_vs_observed -----------------------------------------------------


def test_printed_years_without_observed_flow(
    clean_setup_project: TxtInOutProject, raw: TxtInOutProject, tmp_path: Path
) -> None:
    _write(tmp_path, "sta001.pcp")
    gauge = SimpleNamespace(first_date=date(2005, 1, 1), last_date=date(2012, 12, 31))
    project = _climate(clean_setup_project, raw, tmp_path, pcp="sta001.pcp").model_copy(
        update={"observed": SimpleNamespace(gauges=(gauge,))}
    )
    (f,) = _findings(project, "setup.printed_years_vs_observed")
    assert f.message.startswith(
        "The printed years 2003-2009 include 2 years without observed streamflow (2003-2004)."
    )
    assert "The observed streamflow and precipitation cover 2005-2009" in f.message


# --- wx.precipitation_density ------------------------------------------------------------


def test_area_per_precipitation_station(clean_setup_project: TxtInOutProject) -> None:
    rule = "wx.precipitation_density"
    assert _findings(clean_setup_project, rule) == []  # 2 km² for one station
    assert clean_setup_project.object_cnt is not None
    cnt = clean_setup_project.object_cnt.model_copy(update={"tot_area": 116_900.0})
    (f,) = _findings(clean_setup_project.model_copy(update={"object_cnt": cnt}), rule)
    assert f.message == (
        "The basin has 1,169 km² per observed precipitation station. WMO (N° 168) minimum "
        "network guideline: at most 250 km² per station in mountains, 575 km² in interior "
        "plains and hilly areas, 900 km² in coastal areas. Consider your study area's context "
        "for an adequate representation of rainfall."
    )


# --- weather generator statistics --------------------------------------------------------


def test_dew_point_above_the_mean_temperature(clean_setup_project: TxtInOutProject) -> None:
    rule = "wx.wgn_dew_point"
    assert _findings(clean_setup_project, rule) == []
    (f,) = _findings(_wgn(clean_setup_project, dew_ave=25.0), rule)
    assert "wgn001: above 100% in Jan" in f.message


def test_dry_air_in_a_wet_month(clean_setup_project: TxtInOutProject) -> None:
    (f,) = _findings(_wgn(clean_setup_project, dew_ave=-8.0), "wx.wgn_dew_point")
    assert "in months with 10 or more wet days (Jan)" in f.message
    assert "Penman-Monteith and Priestley-Taylor potential ET rise" in f.message


def test_statistics_out_of_the_documented_ranges(clean_setup_project: TxtInOutProject) -> None:
    rule = "wx.wgn_ranges"
    assert _findings(clean_setup_project, rule) == []
    (f,) = _findings(_wgn(clean_setup_project, wet_dry=0.99, tmp_min_ave=30.0), rule)
    assert "wgn001 Jan wet_dry = 0.99 (0 to 0.95)" in f.message
    assert "tmp_min_ave 30 above tmp_max_ave 24.5" in f.message


def test_solar_radiation_above_the_maximum(clean_setup_project: TxtInOutProject) -> None:
    rule = "wx.wgn_solar"
    assert _findings(clean_setup_project, rule) == []
    (f,) = _findings(_wgn(clean_setup_project, slr_ave=233.8), rule)
    assert "wgn001 (lat -26.9017): Jan 233.8 >" in f.message
    assert "11.6 times larger" in f.message


def test_no_weather_generator_data(clean_setup_project: TxtInOutProject) -> None:
    rule = "wx.wgn_missing"
    assert _findings(clean_setup_project, rule) == []
    (f,) = _findings(clean_setup_project.model_copy(update={"weather_wgn": None}), rule)
    assert f.severity == "warning"
    assert f.message == (
        "file.cio names weather-wgn.cli, which is not in the project folder. "
        "Import your weather generator data in the SWAT+ Editor."
    )
    # setup.weather_links leaves the generator names to this rule then.
    no_wgn = clean_setup_project.model_copy(update={"weather_wgn": None})
    assert _findings(no_wgn, "setup.weather_links") == []


def test_stations_without_a_generator(clean_setup_project: TxtInOutProject) -> None:
    sta = clean_setup_project.weather_sta
    assert sta is not None
    rows = (sta.rows[0].model_copy(update={"wgn": None}), *sta.rows[1:])
    project = clean_setup_project.model_copy(
        update={"weather_sta": sta.model_copy(update={"rows": rows})}
    )
    (f,) = _findings(project, "wx.wgn_missing")
    assert f.message.startswith(
        "1 of the 2 weather stations of weather-sta.cli name no weather generator: sta001."
    )


# --- observed values ---------------------------------------------------------------------


def test_impossible_observed_values(
    clean_setup_project: TxtInOutProject, raw: TxtInOutProject, tmp_path: Path
) -> None:
    _write(tmp_path, "sta001.pcp", value=-3.0, years=range(2000, 2001))
    _write(tmp_path, "sta001.hmd", value=75.0, years=range(2000, 2001))
    project = _climate(clean_setup_project, raw, tmp_path, pcp="sta001.pcp", hmd="sta001.hmd")
    findings = {f.evidence["variable"]: f for f in _findings(project, "wx.observed_ranges")}
    assert set(findings) == {"precipitation", "relative humidity"}
    assert "366 day(s) of observed precipitation hold impossible values, negative" in (
        findings["precipitation"].message
    )
    assert "75 means 75 %" in findings["relative humidity"].message


def test_observed_precipitation_far_from_the_generator(
    clean_setup_project: TxtInOutProject, raw: TxtInOutProject, tmp_path: Path
) -> None:
    rule = "wx.observed_vs_wgn"
    assert clean_setup_project.weather_wgn is not None
    expected = sum(m.pcp_ave for m in clean_setup_project.weather_wgn.stations[0].months)
    _write(tmp_path, "sta001.pcp", value=round(expected / 365.25, 4))
    project = _climate(clean_setup_project, raw, tmp_path, pcp="sta001.pcp")
    assert _findings(project, rule) == []
    _write(tmp_path, "sta001.pcp", value=1.0)
    (f,) = _findings(project, rule)
    assert f"vs wgn001 {expected:.0f} mm/yr" in f.message


def test_lapse_rates_with_a_gauge_at_zero(
    clean_setup_project: TxtInOutProject, raw: TxtInOutProject, tmp_path: Path
) -> None:
    rule = "wx.lapse_elevations"
    _write(tmp_path, "sta001.pcp", elev=0.0)
    project = _climate(clean_setup_project, raw, tmp_path, pcp="sta001.pcp")
    assert _findings(project, rule) == []  # lapse is off
    codes = project.codes_bsn.model_copy(update={"lapse": 1})
    (f,) = _findings(project.model_copy(update={"codes_bsn": codes}), rule)
    assert "sta001 pcp from sta001.pcp at 0 m" in f.message
    assert "codes.bsn lapse = 1" in f.message
