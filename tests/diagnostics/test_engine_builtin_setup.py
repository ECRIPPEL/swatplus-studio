"""End-to-end tests for ``DiagnosticEngine.from_builtin_rules()`` on the
bundled Module-1 rule set.

Covers what the per-rule files cannot: that no two rules collide, that a
clean project produces zero findings, that a deliberately-broken project
fires exactly the four expected ``setup.*`` ids, and that stage
filtering correctly separates pre-run (``setup``) from post-run
(``evaluation``) rules.
"""

from __future__ import annotations

from swatplus_ai.diagnostics import DiagnosticEngine
from swatplus_ai.parser.inputs.management_sch import (
    ManagementSchedule,
    ScheduledOp,
)
from swatplus_ai.parser.outputs import OutputsNamespace
from swatplus_ai.parser.txtinout import TxtInOutProject

_EXPECTED_RULE_IDS = {
    "cal.acceptance",
    "cal.failed_runs",
    "cal.morris_classes",
    "cal.narrowing",
    "cal.plan",
    "cal.step_progress",
    "cal.validation",
    "chan.routing_topology",
    "crop.harvest_zero_yield",
    "gauge.streamflow_fit",
    "hru.can_max_uniform",
    "hru.fk_consistency",
    "instream.nitrogen",
    "instream.phosphorus",
    "instream.sediment",
    "psrc.flow_without_load",
    "psrc.load_without_flow",
    "psrc.not_present",
    "psrc.np_ratio",
    "psrc.share",
    "res.evaporation",
    "res.nitrogen_trapping",
    "res.phosphorus_trapping",
    "res.sediment_trapping",
    "res.seepage",
    "lu.area",
    "lu.biomass",
    "lu.cn",
    "lu.et_ratio",
    "lu.hru_cn",
    "lu.name_lookup",
    "lu.no3_yield",
    "lu.precip",
    "lu.surq_ratio",
    "lu.surq_vs_cn",
    "lu.lai_curve",
    "mgt.harvest_zero_yield",
    "mgt.plant_already_growing",
    "ls.n_solubility",
    "ls.n_total",
    "ls.no3_surq",
    "ls.orgn",
    "ls.orgp",
    "ls.p_solubility",
    "ls.solp_surq",
    "nb.denitrification",
    "nb.n_uptake",
    "nb.p_uptake",
    "pw.biomass",
    "pw.n_stress",
    "pw.p_stress",
    "pw.water_stress",
    "pw.yield",
    "setup.bsn.day_lag_max_as_float",
    "setup.cal_parms.fused_limits",
    "setup.cha.min_width_depth",
    "setup.files_present",
    "setup.hru.data_ids",
    "setup.hru.few_per_subbasin",
    "setup.landuse_references",
    "setup.mgt_date_order",
    "setup.mgt_decision_tables",
    "setup.object_count_consistency",
    "setup.objects_switched_off",
    "setup.pet_method_vs_climate",
    "setup.printed_years_vs_observed",
    "setup.sft.plant_layout",
    "setup.sim_period_sanity",
    "setup.sol.null_values",
    "setup.warmup_length",
    "setup.weather_links",
    "wb.et_precip_ratio",
    "wb.gw_ratio",
    "wb.latq_vs_gw",
    "wb.precip_range",
    "wb.surq_ratio",
    "wb.surq_vs_cn",
    "wb.water_yield_ratio",
    "wx.lapse_elevations",
    "wx.missing_data",
    "wx.observed_ranges",
    "wx.observed_vs_wgn",
    "wx.precipitation_density",
    "wx.precipitation_generated",
    "wx.source_consistency",
    "wx.wgn_dew_point",
    "wx.wgn_missing",
    "wx.wgn_ranges",
    "wx.wgn_solar",
}


def test_from_builtin_rules_loads_expected_set() -> None:
    engine = DiagnosticEngine.from_builtin_rules()
    ids = {rule.id for rule in engine.rules}
    assert ids == _EXPECTED_RULE_IDS


def test_clean_project_produces_no_findings(
    clean_setup_project: TxtInOutProject,
) -> None:
    engine = DiagnosticEngine.from_builtin_rules()
    findings = engine.run(clean_setup_project, stage="setup")
    assert findings == []


def test_broken_project_fires_four_setup_rules(
    clean_setup_project: TxtInOutProject,
) -> None:
    # A single project with all these setup.* mismatches can't also invert
    # the years (that would disable warmup_length). Instead, use a
    # warm-up longer than the run so warm-up fires, zero-length
    # single year for sim-period, mismatched object counts, and an
    # out-of-order schedule. setup.files_present is left out: it fires
    # only when object.cnt is not read, and then object_count_consistency
    # (which requires object.cnt) cannot fire; its own test file covers it.
    bad_time = clean_setup_project.time_sim.model_copy(
        update={"yrc_start": 2005, "yrc_end": 2005, "day_start": 200, "day_end": 100}
    )
    assert clean_setup_project.object_cnt is not None
    bad_cnt = clean_setup_project.object_cnt.model_copy(update={"hru": 99})
    bad_schedule = ManagementSchedule(
        name="bad_sched",
        numb_ops=2,
        numb_auto=0,
        ops=(
            ScheduledOp(
                op_typ="plnt",
                mon=9,
                day=1,
                hu_sch=0.0,
                op_data1=None,
                op_data2=None,
                op_data3=0.0,
            ),
            ScheduledOp(
                op_typ="hvkl",
                mon=4,
                day=1,
                hu_sch=0.0,
                op_data1=None,
                op_data2=None,
                op_data3=0.0,
            ),
        ),
        autos=(),
    )
    bad_mgt = clean_setup_project.management_sch.model_copy(
        update={"schedules": (*clean_setup_project.management_sch.schedules, bad_schedule)}
    )
    broken = clean_setup_project.model_copy(
        update={
            "time_sim": bad_time,
            "print_prt": clean_setup_project.print_prt.model_copy(update={"nyskip": 20}),
            "object_cnt": bad_cnt,
            "management_sch": bad_mgt,
        }
    )
    engine = DiagnosticEngine.from_builtin_rules()
    findings = engine.run(broken, stage="setup")
    rule_refs = {f.rule_ref for f in findings}
    assert rule_refs == {
        "setup.mgt_date_order",
        "setup.object_count_consistency",
        "setup.sim_period_sanity",
        "setup.warmup_length",
    }


def test_evaluation_stage_only_runs_evaluation_rules(
    clean_setup_project: TxtInOutProject,
) -> None:
    # The fixture's synthetic outputs are not a consistent run (object.cnt
    # tot_area of 200 ha against a 40,744 ha aquifer, among others), so the
    # SWAT+ Editor hydrology checks flag them; every finding must still
    # come from an evaluation-stage rule.
    engine = DiagnosticEngine.from_builtin_rules()
    evaluation_ids = {r.id for r in engine.rules if "evaluation" in r.stage}
    findings = engine.run(clean_setup_project, stage="evaluation")
    assert findings
    assert {f.rule_ref for f in findings} <= evaluation_ids


def test_evaluation_stage_emits_nothing_without_outputs(
    clean_setup_project: TxtInOutProject,
) -> None:
    # On a project with no outputs loaded, every evaluation-stage rule's
    # `requires` gate skips it, so the stage filter produces an empty
    # list exactly like setup did on a clean project.
    no_outputs = clean_setup_project.model_copy(
        update={"outputs": OutputsNamespace(folder=clean_setup_project.folder)}
    )
    engine = DiagnosticEngine.from_builtin_rules()
    assert engine.run(no_outputs, stage="evaluation") == []


def test_calibration_stage_emits_nothing(
    clean_setup_project: TxtInOutProject,
) -> None:
    engine = DiagnosticEngine.from_builtin_rules()
    assert engine.run(clean_setup_project, stage="calibration") == []
