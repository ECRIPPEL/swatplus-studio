"""Tests for the ``gauge.streamflow_fit`` evaluation rule."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date
from pathlib import Path

import pytest

import swatplus_studio.observed as observed
from swatplus_studio.diagnostics import INTERNAL_ERROR_KEY, DiagnosticEngine
from swatplus_studio.diagnostics.finding import Finding
from swatplus_studio.metrics import classify
from swatplus_studio.observed import (
    ChannelProblem,
    GaugeFit,
    GaugeFitReport,
    GaugeIndex,
    MetricValue,
    Timestep,
    read_gauge_index,
)
from swatplus_studio.parser.txtinout import TxtInOutProject

RULE = "gauge.streamflow_fit"
OBS_DIR = Path(__file__).parent.parent / "observed" / "fixtures" / "hmscal_mini" / "obs"


@pytest.fixture
def index() -> GaugeIndex:
    return read_gauge_index(OBS_DIR)


def _gauge_findings(project: TxtInOutProject) -> list[Finding]:
    findings = DiagnosticEngine.from_builtin_rules().run(project, stage="evaluation")
    return [f for f in findings if f.rule_ref == RULE]


def _fit(code: str, timestep: Timestep, nse: float, pbias: float) -> GaugeFit:
    return GaugeFit(
        code=code,
        channel="cha002",
        timestep=timestep,
        window=(date(2020, 1, 1), date(2020, 3, 31)),
        n_pairs=89,
        n_dropped=2,
        metrics=(
            MetricValue(metric="NSE", value=nse, rating=classify("NSE", nse)),
            MetricValue(metric="KGE", value=0.5, rating=None),
            MetricValue(metric="PBIAS", value=pbias, rating=classify("PBIAS", pbias)),
            MetricValue(metric="R2", value=None, rating=None),
        ),
        note=None,
    )


def _skipped(code: str, timestep: Timestep) -> GaugeFit:
    return GaugeFit(
        code=code,
        channel="cha003",
        timestep=timestep,
        window=None,
        n_pairs=0,
        n_dropped=0,
        metrics=(),
        note=f"no {timestep} observed file",
    )


def _fake_fits(monkeypatch: pytest.MonkeyPatch, reports: dict[Timestep, GaugeFitReport]) -> None:
    def fake(
        project: TxtInOutProject, gauges: GaugeIndex | Iterable[object], *, timestep: Timestep
    ) -> GaugeFitReport:
        assert isinstance(gauges, GaugeIndex)
        return reports[timestep]

    monkeypatch.setattr(observed, "project_gauge_fits", fake)


def test_rule_is_skipped_without_observed_data(clean_setup_project: TxtInOutProject) -> None:
    assert clean_setup_project.observed is None
    assert _gauge_findings(clean_setup_project) == []


def test_with_observed_needs_a_gauge_index(clean_setup_project: TxtInOutProject) -> None:
    with pytest.raises(TypeError, match="GaugeIndex"):
        clean_setup_project.with_observed("obs_index.csv")  # type: ignore[arg-type]


def test_fits_become_findings(
    monkeypatch: pytest.MonkeyPatch, clean_setup_project: TxtInOutProject, index: GaugeIndex
) -> None:
    problem = ChannelProblem(
        gauge_code="33330000", channel_id=9, kind="missing", message="row 9 is missing"
    )
    _fake_fits(
        monkeypatch,
        {
            "daily": GaugeFitReport(
                timestep="daily",
                simulated_source="channel_sdmorph_day.txt",
                gauges=(_fit("11110000", "daily", 0.85, 3.0), _skipped("22220000", "daily")),
                problems=(problem,),
            ),
            "monthly": GaugeFitReport(
                timestep="monthly",
                simulated_source="channel_sdmorph_mon.txt",
                gauges=(_fit("11110000", "monthly", 0.30, 20.0),),
                problems=(problem,),
            ),
        },
    )
    found = _gauge_findings(clean_setup_project.with_observed(index))
    assert [f.id for f in found] == [f"{RULE}#1", f"{RULE}#2", f"{RULE}#3"]
    missing, good, poor = found
    assert (missing.severity, missing.message) == ("warning", "row 9 is missing")
    assert good.severity == "info"
    assert good.message == (
        "Gauge 11110000 (cha002), daily, 2020-01-01 to 2020-03-31, 89 steps: "
        "NSE 0.85, KGE 0.50, PBIAS 3.00 %, R2 n/a. "
        "No rated metric is unsatisfactory by Moriasi et al. (2015)."
    )
    assert poor.severity == "warning"
    assert poor.message.endswith("Unsatisfactory by Moriasi et al. (2015): NSE, PBIAS.")
    assert poor.evidence["metrics"]["PBIAS"] == {"value": 20.0, "rating": "unsatisfactory"}
    assert poor.evidence["simulated_source"] == "channel_sdmorph_mon.txt"
    assert poor.references == ("moriasi_2015",)


def test_missing_channel_output_is_one_info_per_step(
    monkeypatch: pytest.MonkeyPatch, clean_setup_project: TxtInOutProject, index: GaugeIndex
) -> None:
    _fake_fits(
        monkeypatch,
        {
            step: GaugeFitReport(timestep=step, simulated_source=None, gauges=(), problems=())
            for step in ("daily", "monthly")
        },
    )
    found = _gauge_findings(clean_setup_project.with_observed(index))
    assert [f.severity for f in found] == ["info", "info"]
    assert found[0].message.startswith("No channel_sdmorph output for the daily step")
    assert found[1].message.startswith("No channel_sdmorph output for the monthly step")


def test_runs_end_to_end_on_a_project_without_daily_outputs(
    clean_setup_project: TxtInOutProject, index: GaugeIndex
) -> None:
    # The minimal fixture has no channel_sdmorph files: the rule must still
    # run through the real fit code and report that, not crash.
    found = _gauge_findings(clean_setup_project.with_observed(index))
    assert found
    assert all(INTERNAL_ERROR_KEY not in f.evidence for f in found)
    assert any(f.message.startswith("No channel_sdmorph output") for f in found)
