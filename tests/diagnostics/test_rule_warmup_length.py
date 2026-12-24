"""Tests for rule ``setup.warmup_length``."""

from __future__ import annotations

import pytest

from swatplus_studio.diagnostics import DiagnosticEngine, Finding
from swatplus_studio.parser.txtinout import TxtInOutProject


def _warmup_findings(project: TxtInOutProject) -> list[Finding]:
    engine = DiagnosticEngine.from_builtin_rules()
    return [f for f in engine.run(project, stage="setup") if f.rule_ref == "setup.warmup_length"]


def _with(
    project: TxtInOutProject, *, nyskip: int, years: tuple[int, int] = (2000, 2009)
) -> TxtInOutProject:
    time_sim = project.time_sim.model_copy(update={"yrc_start": years[0], "yrc_end": years[1]})
    print_prt = project.print_prt.model_copy(update={"nyskip": nyskip})
    return project.model_copy(update={"time_sim": time_sim, "print_prt": print_prt})


@pytest.mark.parametrize("nyskip", [3, 5, 8])
def test_three_years_or_more_is_fine(clean_setup_project: TxtInOutProject, nyskip: int) -> None:
    # a long warm-up only costs run time: 8 of 10 years is not reported
    assert _warmup_findings(_with(clean_setup_project, nyskip=nyskip)) == []


def test_a_one_year_warm_up_is_too_short(clean_setup_project: TxtInOutProject) -> None:
    # the case that prompted the rule: a 2-year run with nyskip 1 (half the run)
    (f,) = _warmup_findings(_with(clean_setup_project, nyskip=1, years=(1979, 1980)))
    assert (f.severity, f.location) == ("warning", "print.prt")
    assert (f.evidence["nyskip"], f.evidence["span"]) == (1, 2)
    assert "a warm-up of 1 year (print.prt nyskip = 1)" in f.message
    assert "the minimum the SWAT+ documentation recommends" in f.message
    assert "3 or more are modelling practice" in f.message
    assert "start the run 2 years earlier" in f.message


def test_no_warm_up(clean_setup_project: TxtInOutProject) -> None:
    (f,) = _warmup_findings(_with(clean_setup_project, nyskip=0))
    assert f.severity == "warning"
    assert "The run has no warm-up" in f.message and "3 years earlier" in f.message
    assert "at least 1 year" in f.message


def test_a_later_daily_print_start_is_named(clean_setup_project: TxtInOutProject) -> None:
    project = _with(clean_setup_project, nyskip=1)
    prt = project.print_prt.model_copy(update={"yrc_start": 2004})
    (f,) = _warmup_findings(project.model_copy(update={"print_prt": prt}))
    assert "print.prt starts the daily outputs in 2004" in f.message
    assert "average annual outputs still start in 2001" in f.message


def test_a_warm_up_that_covers_the_run_prints_nothing(clean_setup_project: TxtInOutProject) -> None:
    for nyskip in (3, 4):
        (f,) = _warmup_findings(_with(clean_setup_project, nyskip=nyskip, years=(2001, 2003)))
        assert f.severity == "error"
        assert "covers the whole 3-year run (2001-2003)" in f.message
        assert "prints none" in f.message


def test_skips_when_span_non_positive(clean_setup_project: TxtInOutProject) -> None:
    # an inverted range is setup.sim_period_sanity's to report
    assert _warmup_findings(_with(clean_setup_project, nyskip=1, years=(2005, 2004))) == []
