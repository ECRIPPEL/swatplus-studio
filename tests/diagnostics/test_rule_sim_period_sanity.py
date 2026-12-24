"""Tests for rule ``setup.sim_period_sanity``."""

from __future__ import annotations

from swatplus_studio.diagnostics import DiagnosticEngine, Finding
from swatplus_studio.parser.txtinout import TxtInOutProject


def _engine() -> DiagnosticEngine:
    return DiagnosticEngine.from_builtin_rules()


def _period_findings(project: TxtInOutProject) -> list[Finding]:
    return [
        f for f in _engine().run(project, stage="setup") if f.rule_ref == "setup.sim_period_sanity"
    ]


def test_sim_period_sanity_clean_project(clean_setup_project: TxtInOutProject) -> None:
    assert _period_findings(clean_setup_project) == []


def test_sim_period_sanity_inverted_year_range(
    clean_setup_project: TxtInOutProject,
) -> None:
    bad_time = clean_setup_project.time_sim.model_copy(update={"yrc_start": 2005, "yrc_end": 2000})
    project = clean_setup_project.model_copy(update={"time_sim": bad_time})
    findings = _period_findings(project)
    assert len(findings) == 1
    f = findings[0]
    assert f.severity == "error"
    assert f.location == "time.sim"
    assert f.evidence["yrc_start"] == 2005
    assert f.evidence["yrc_end"] == 2000
    assert "ends in 2000, before it starts in 2005" in f.message


def test_sim_period_sanity_single_year_zero_length(
    clean_setup_project: TxtInOutProject,
) -> None:
    bad_time = clean_setup_project.time_sim.model_copy(
        update={
            "yrc_start": 2005,
            "yrc_end": 2005,
            "day_start": 200,
            "day_end": 100,
        }
    )
    project = clean_setup_project.model_copy(update={"time_sim": bad_time})
    findings = _period_findings(project)
    assert len(findings) == 1
    f = findings[0]
    assert f.severity == "error"
    assert f.evidence["day_start"] == 200
    assert f.evidence["day_end"] == 100
    assert "ends on day 100, before it starts on day 200" in f.message


def test_day_zero_runs_the_whole_year(clean_setup_project: TxtInOutProject) -> None:
    # 0 Y 0 Y: day 0 is the first day of the start year and the last of the end year.
    whole_year = clean_setup_project.time_sim.model_copy(
        update={"yrc_start": 2005, "yrc_end": 2005, "day_start": 0, "day_end": 0}
    )
    assert _period_findings(clean_setup_project.model_copy(update={"time_sim": whole_year})) == []


def test_a_one_year_run_is_not_reported_here(clean_setup_project: TxtInOutProject) -> None:
    # A short run is the warm-up rule's to report.
    one_year = clean_setup_project.time_sim.model_copy(update={"yrc_start": 2005, "yrc_end": 2005})
    assert _period_findings(clean_setup_project.model_copy(update={"time_sim": one_year})) == []
