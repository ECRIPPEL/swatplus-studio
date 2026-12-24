"""Tests for rule ``setup.pet_method_vs_climate``."""

from __future__ import annotations

from swatplus_studio.diagnostics import DiagnosticEngine, Finding
from swatplus_studio.parser.txtinout import TxtInOutProject


def _engine() -> DiagnosticEngine:
    return DiagnosticEngine.from_builtin_rules()


def _findings(project: TxtInOutProject) -> list[Finding]:
    return [
        f
        for f in _engine().run(project, stage="setup")
        if f.rule_ref == "setup.pet_method_vs_climate"
    ]


def _with(project: TxtInOutProject, pet: int, **station: str) -> TxtInOutProject:
    """``project`` with codes.bsn ``pet`` and the first station's weather columns changed."""
    codes = project.codes_bsn.model_copy(update={"pet": pet})
    sta = project.weather_sta
    assert sta is not None
    rows = (sta.rows[0].model_copy(update=station), *sta.rows[1:])
    return project.model_copy(
        update={"codes_bsn": codes, "weather_sta": sta.model_copy(update={"rows": rows})}
    )


def test_hargreaves_with_observed_temperature_emits_nothing(
    clean_setup_project: TxtInOutProject,
) -> None:
    # The clean project: pet=2 (Hargreaves, temperature only), sta001 observes tmp.
    assert clean_setup_project.codes_bsn.pet == 2
    assert _findings(clean_setup_project) == []


def test_hargreaves_with_generated_temperature_warns(
    clean_setup_project: TxtInOutProject,
) -> None:
    [finding] = _findings(_with(clean_setup_project, 2, tmp="sim"))
    assert finding.evidence["method"] == "Hargreaves"
    assert finding.evidence["generated"] == ["tmp"]


def test_penman_monteith_names_every_generated_variable_in_one_finding(
    clean_setup_project: TxtInOutProject,
) -> None:
    [finding] = _findings(_with(clean_setup_project, 1, tmp="sim"))
    assert finding.severity == "warning"
    assert finding.evidence["method"] == "Penman-Monteith"
    assert finding.evidence["needs"] == ["tmp", "slr", "hmd", "wnd"]
    assert finding.evidence["generated"] == ["tmp", "slr", "hmd", "wnd"]
    assert finding.evidence["observed"] == ["pcp"]
    assert "uses generated tmp, slr, hmd, wnd" in finding.message


def test_priestley_taylor_is_code_0_and_reads_no_wind(
    clean_setup_project: TxtInOutProject,
) -> None:
    [finding] = _findings(_with(clean_setup_project, 0))
    assert finding.evidence["method"] == "Priestley-Taylor"
    assert finding.evidence["generated"] == ["slr", "hmd"]  # sta001 observes tmp


def test_one_observing_station_takes_a_variable_off_the_list(
    clean_setup_project: TxtInOutProject,
) -> None:
    [finding] = _findings(_with(clean_setup_project, 1, slr="sta001.slr"))
    assert finding.evidence["generated"] == ["hmd", "wnd"]
    assert finding.evidence["observed"] == ["pcp", "tmp", "slr"]


def test_pet_read_from_files_is_code_3_and_names_stations_without_a_file(
    clean_setup_project: TxtInOutProject,
) -> None:
    # Fixture has pet=null on every row; pet=3 needs a pet file on every station.
    [finding] = _findings(_with(clean_setup_project, 3))
    assert finding.evidence["pet"] == 3
    assert set(finding.evidence["stations"]) == {"sta001", "sta002"}
