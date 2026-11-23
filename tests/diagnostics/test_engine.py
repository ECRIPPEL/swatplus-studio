"""Tests for ``swatplus_ai.diagnostics.engine.DiagnosticEngine``."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

import swatplus_ai.diagnostics.engine as engine_module
import swatplus_ai.telemetry as telemetry
from swatplus_ai.diagnostics import (
    INTERNAL_ERROR_KEY,
    CheckResult,
    DiagnosticEngine,
    Rule,
    register_check,
)
from swatplus_ai.parser.txtinout import TxtInOutProject
from swatplus_ai.telemetry import InMemorySink


def _read_without_slr(folder: Path) -> TxtInOutProject:
    """Parse ``folder`` and drop ``slr_cli``, the attribute ``requires_missing`` needs.

    Nulling it explicitly keeps the skip test independent of whether the
    committed fixture happens to ship an ``slr.cli``.
    """
    return TxtInOutProject.read(folder).model_copy(update={"slr_cli": None})


def _register_synthetic_checks() -> None:
    @register_check("_test_always_flag")
    def _flag(project: TxtInOutProject) -> CheckResult:
        return CheckResult(location="test.location", evidence={"value": 42})

    @register_check("_test_never_runs")
    def _never(project: TxtInOutProject) -> CheckResult:
        raise AssertionError("_test_never_runs should have been skipped by requires")

    @register_check("_test_multi_result")
    def _multi(project: TxtInOutProject) -> list[CheckResult]:
        return [
            CheckResult(location="item-a", evidence={"name": "alpha"}),
            CheckResult(location="item-b", evidence={"name": "beta"}),
        ]


@pytest.fixture
def engine(
    clean_registry: None,
    rule_fixtures_dir: Path,
) -> DiagnosticEngine:
    _register_synthetic_checks()
    return DiagnosticEngine.from_directory(rule_fixtures_dir)


def test_engine_loads_rules_sorted(engine: DiagnosticEngine) -> None:
    ids = [r.id for r in engine.rules]
    assert ids == [
        "test.always_flag",
        "test.multi_result",
        "test.requires_missing",
        "test.wrong_stage",
    ]


def test_engine_runs_flag_and_multi_skip_others(
    engine: DiagnosticEngine, minimal_project: Path
) -> None:
    project = _read_without_slr(minimal_project)
    findings = engine.run(project, stage="setup")

    rule_refs = sorted(f.rule_ref for f in findings)
    # always_flag + two multi_result findings; wrong_stage and requires_missing skipped.
    assert rule_refs == ["test.always_flag", "test.multi_result", "test.multi_result"]

    always = next(f for f in findings if f.rule_ref == "test.always_flag")
    assert always.severity == "warning"
    assert always.location == "test.location"
    assert "42" in always.message
    assert always.references == ("synthetic_ref",)
    assert always.rule_ref == "test.always_flag"

    multi = [f for f in findings if f.rule_ref == "test.multi_result"]
    names = sorted(f.evidence["name"] for f in multi)
    assert names == ["alpha", "beta"]


def test_engine_stage_filter(engine: DiagnosticEngine, minimal_project: Path) -> None:
    project = TxtInOutProject.read(minimal_project)
    findings = engine.run(project, stage="calibration")
    # Only wrong_stage is tagged calibration, and its check is _test_always_flag
    # which is registered — so it fires exactly once.
    assert [f.rule_ref for f in findings] == ["test.wrong_stage"]


def test_engine_unknown_check_raises_at_construction(clean_registry: None, tmp_path: Path) -> None:
    (tmp_path / "orphan.yaml").write_text(
        "\n".join(
            [
                "id: test.orphan",
                "severity: error",
                "stage: [setup]",
                "check: _test_not_registered",
                "message: orphan rule",
            ]
        ),
        encoding="utf-8",
    )
    with pytest.raises(KeyError, match="No check registered"):
        DiagnosticEngine.from_directory(tmp_path)


def test_engine_duplicate_rule_id_raises(clean_registry: None, tmp_path: Path) -> None:
    @register_check("_dup_check")
    def _fn(project: TxtInOutProject) -> None:
        return None

    body = "\n".join(
        [
            "id: test.dup",
            "severity: warning",
            "stage: [setup]",
            "check: _dup_check",
            "message: hi",
        ]
    )
    (tmp_path / "a.yaml").write_text(body, encoding="utf-8")
    (tmp_path / "b.yaml").write_text(body, encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate rule id"):
        DiagnosticEngine.from_directory(tmp_path)


def test_from_directory_missing_dir_raises(clean_registry: None, tmp_path: Path) -> None:
    with pytest.raises(NotADirectoryError):
        DiagnosticEngine.from_directory(tmp_path / "nope")


def test_from_builtin_rules_loads_module_1_set(clean_registry: None) -> None:
    engine = DiagnosticEngine.from_builtin_rules()
    # The initial Module-1 set had ten rules; a later revision retired the
    # false-premise ``setup.print.crop_yld_nonstandard_value`` (Fortran
    # source explicitly documents ``a|y|b|n``) and added
    # ``setup.bsn.day_lag_max_as_float`` (Editor < v3.1.0 tool-bug drift).
    # The SWAT+ Editor check port added six ``wb.*`` hydrology rules (and
    # took over ``wb.et_precip_ratio``) plus ``hru.can_max_uniform``, and the
    # observed-flow evaluation added ``gauge.streamflow_fit``, and the
    # calibration review (``review``) the seven ``cal.*`` rules; the Editor
    # check port went on with its nutrient, plant growth and landscape
    # losses sections (``nb.*``, ``pw.*``, ``ls.*``).
    # Assert the exact set so accidental additions or deletions fail this
    # test loudly; per-rule detail lives in dedicated test files.
    ids = {rule.id for rule in engine.rules}
    assert ids == {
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
        "setup.pet_method_vs_climate",
        "setup.printed_years_vs_observed",
        "setup.reservoir_connections",
        "setup.sft.plant_layout",
        "setup.sim_period_sanity",
        "setup.sol.null_values",
        "setup.unused_inputs",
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
        "wx.source_consistency",
        "wx.wgn_dew_point",
        "wx.wgn_ranges",
        "wx.wgn_solar",
    }


def test_every_shipped_rule_file_loads_strictly() -> None:
    # from_builtin_rules skips a file it cannot use; this keeps a broken
    # shipped rule from going unnoticed.
    rules_dir = engine_module._builtin_rules_dir()
    engine = DiagnosticEngine.from_directory(rules_dir)
    assert len(engine.rules) == len(list(rules_dir.glob("*.yaml")))


def test_from_builtin_rules_skips_files_this_version_cannot_use(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # An install unzipped over an older one keeps the rule files that
    # version dropped (setup_hru_subbasins_with_few_hrus.yaml, removed in
    # 1.0, named a check 1.0 no longer registers).
    shipped = engine_module._builtin_rules_dir() / "setup_hru_few_per_subbasin.yaml"
    (tmp_path / shipped.name).write_text(shipped.read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "setup_hru_subbasins_with_few_hrus.yaml").write_text(
        "id: setup.hru.subbasins_with_few_hrus\nseverity: warning\nstage: [setup]\n"
        "check: setup_hru_subbasins_with_few_hrus\nmessage: old\n",
        encoding="utf-8",
    )
    (tmp_path / "broken.yaml").write_text("id: [unclosed\n", encoding="utf-8")
    monkeypatch.setattr(engine_module, "_builtin_rules_dir", lambda: tmp_path)
    with caplog.at_level("WARNING", logger=engine_module.__name__):
        engine = DiagnosticEngine.from_builtin_rules()
    assert [rule.id for rule in engine.rules] == ["setup.hru.few_per_subbasin"]
    skipped = " ".join(record.getMessage() for record in caplog.records)
    assert "setup_hru_subbasins_with_few_hrus.yaml" in skipped
    assert "broken.yaml" in skipped


def test_engine_skips_rule_whose_requires_is_unresolved(
    engine: DiagnosticEngine, minimal_project: Path
) -> None:
    project = _read_without_slr(minimal_project)
    findings = engine.run(project, stage="setup")
    # test.requires_missing needs slr_cli, which is None here: skipped.
    assert not any(f.rule_ref == "test.requires_missing" for f in findings)


def test_engine_unknown_requires_raises_at_construction(
    clean_registry: None, tmp_path: Path
) -> None:
    @register_check("_test_typo_requires")
    def _fn(project: TxtInOutProject) -> None:
        return None

    (tmp_path / "typo.yaml").write_text(
        "\n".join(
            [
                "id: test.typo_requires",
                "severity: warning",
                "stage: [setup]",
                "requires: [time_sim, tim_sim]",
                "check: _test_typo_requires",
                "message: never",
            ]
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError) as exc:
        DiagnosticEngine.from_directory(tmp_path)
    message = str(exc.value)
    # The error names the rule, the bad entry, and the closest real field.
    assert "test.typo_requires" in message
    assert "'tim_sim'" in message
    assert "did you mean 'time_sim'" in message


@pytest.mark.parametrize(
    ("entry", "bad_part"),
    [
        ("outputs.basin_wb_aa_typo", "basin_wb_aa_typo"),
        ("time_sim.dya_start", "dya_start"),
        ("no_such_namespace.basin_wb_aa", "no_such_namespace"),
    ],
)
def test_engine_unknown_dotted_requires_raises(
    clean_registry: None, tmp_path: Path, entry: str, bad_part: str
) -> None:
    @register_check("_test_dotted_typo")
    def _fn(project: TxtInOutProject) -> None:
        return None

    (tmp_path / "dotted.yaml").write_text(
        "\n".join(
            [
                "id: test.dotted_typo",
                "severity: warning",
                "stage: [setup]",
                f"requires: [{entry}]",
                "check: _test_dotted_typo",
                "message: never",
            ]
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match=f"test.dotted_typo.*'{bad_part}'"):
        DiagnosticEngine.from_directory(tmp_path)


@pytest.mark.parametrize(
    "entry",
    ["time_sim", "basin_wb_aa", "outputs.basin_wb_aa", "time_sim.day_start", "topology"],
)
def test_engine_accepts_real_requires(clean_registry: None, entry: str) -> None:
    @register_check("_test_real_requires")
    def _fn(project: TxtInOutProject) -> None:
        return None

    rule = Rule(
        id="test.real_requires",
        severity="info",
        stage=("setup",),
        requires=(entry,),
        check="_test_real_requires",
        message="ok",
    )
    assert DiagnosticEngine((rule,)).rules == (rule,)


@pytest.fixture
def engine_events(monkeypatch: pytest.MonkeyPatch) -> InMemorySink:
    """Fresh telemetry state, telemetry forced on, events captured in memory."""
    monkeypatch.setattr(telemetry, "_DEFAULT_SINK", None)
    monkeypatch.setattr(telemetry, "_SESSION_ID", None)
    monkeypatch.setattr(telemetry, "_BUFFER", deque(maxlen=telemetry._BUFFER_MAXLEN))
    monkeypatch.setattr(telemetry, "_SINK_FAILURE_WARNED", False)

    def _always_enabled(*_args: Any, **_kwargs: Any) -> bool:
        return True

    monkeypatch.setattr("swatplus_ai.telemetry.config.is_enabled", _always_enabled)
    sink = InMemorySink()
    telemetry.configure(sink)
    return sink


def _rule(rule_id: str, check: str, message: str = "ok {value}") -> Rule:
    return Rule(id=rule_id, severity="warning", stage=("setup",), check=check, message=message)


def _boom(project: TxtInOutProject) -> CheckResult:
    raise RuntimeError("boom")


def _ok(project: TxtInOutProject) -> CheckResult:
    return CheckResult(location="ok.location", evidence={"value": 1})


def _evidence_without_placeholder(project: TxtInOutProject) -> CheckResult:
    return CheckResult(evidence={"other": 1})


@pytest.mark.parametrize(
    ("check", "error", "detail"),
    [
        (_boom, "RuntimeError", "RuntimeError: boom"),
        (
            _evidence_without_placeholder,
            "MessageTemplateError",
            "message placeholder {value} is not in the check's evidence",
        ),
    ],
    ids=["check-raises", "template-placeholder-missing"],
)
def test_engine_isolates_a_failing_rule(
    clean_registry: None,
    minimal_project: Path,
    engine_events: InMemorySink,
    check: Callable[[TxtInOutProject], CheckResult],
    error: str,
    detail: str,
) -> None:
    register_check("_test_failing")(check)
    register_check("_test_ok_before")(_ok)
    register_check("_test_ok_after")(_ok)
    engine = DiagnosticEngine(
        (
            _rule("test.ok_before", "_test_ok_before"),
            _rule("test.failing", "_test_failing"),
            _rule("test.ok_after", "_test_ok_after"),
        )
    )
    project = TxtInOutProject.read(minimal_project)
    engine_events.events.clear()

    findings = engine.run(project, stage="setup")

    # The rules around the failing one still report.
    assert [f.rule_ref for f in findings] == ["test.ok_before", "test.failing", "test.ok_after"]
    assert findings[0].message == "ok 1"
    assert findings[2].message == "ok 1"
    # The failing rule yields one error finding, labelled as a tool problem.
    internal = findings[1]
    assert internal.id == "test.failing#1"
    assert internal.severity == "error"
    assert internal.location is None
    assert internal.evidence[INTERNAL_ERROR_KEY] is True
    assert detail in internal.evidence["detail"]
    assert "Internal error in swatplus-ai" in internal.message
    assert "test.failing" in internal.message
    assert "not a problem found in your project" in internal.message
    # Telemetry: a rule_evaluated carrying the error marker, and the usual
    # finding accounting (one finding_emitted per finding returned).
    evaluated = {
        e.fields["rule_id"]: e.fields
        for e in engine_events.events
        if e.event_type == "rule_evaluated"
    }
    assert evaluated["test.failing"]["error"] == error
    assert internal.evidence["exception"] == error
    assert evaluated["test.failing"]["finding_count"] == 1
    assert "error" not in evaluated["test.ok_before"]
    assert "error" not in evaluated["test.ok_after"]
    emitted = [e for e in engine_events.events if e.event_type == "finding_emitted"]
    assert len(emitted) == len(findings)


def test_engine_failing_rule_drops_its_partial_results(
    clean_registry: None, minimal_project: Path
) -> None:
    # One good result and one whose evidence cannot fill the template:
    # the rule reports the internal error only, never half its results.
    @register_check("_test_half_bad")
    def _half_bad(project: TxtInOutProject) -> list[CheckResult]:
        return [CheckResult(evidence={"value": 1}), CheckResult(evidence={})]

    engine = DiagnosticEngine((_rule("test.half_bad", "_test_half_bad"),))
    findings = engine.run(TxtInOutProject.read(minimal_project), stage="setup")
    assert len(findings) == 1
    assert findings[0].evidence[INTERNAL_ERROR_KEY] is True


def test_engine_finding_ids_are_unique_and_keep_rule_ref(
    engine: DiagnosticEngine, minimal_project: Path
) -> None:
    findings = engine.run(_read_without_slr(minimal_project), stage="setup")
    ids = [f.id for f in findings]
    assert len(set(ids)) == len(ids)
    # ``<rule id>#<n>``, n counting each rule's findings from 1 in emission order.
    multi = [f for f in findings if f.rule_ref == "test.multi_result"]
    assert [f.id for f in multi] == ["test.multi_result#1", "test.multi_result#2"]
    assert [f.evidence["name"] for f in multi] == ["alpha", "beta"]
    always = next(f for f in findings if f.rule_ref == "test.always_flag")
    assert always.id == "test.always_flag#1"


def test_engine_finding_ids_are_stable_across_runs(
    engine: DiagnosticEngine, minimal_project: Path
) -> None:
    project = _read_without_slr(minimal_project)
    first = engine.run(project, stage="setup")
    second = engine.run(project, stage="setup")
    assert [f.id for f in first] == [f.id for f in second]


def test_engine_check_requires_resolves_outputs_namespace(
    clean_registry: None, tmp_path: Path, minimal_project: Path
) -> None:
    fired: list[str] = []

    @register_check("_test_needs_basin_wb_aa")
    def _needs(project: TxtInOutProject) -> CheckResult:
        fired.append(project.folder.name)
        return CheckResult(evidence={})

    (tmp_path / "needs.yaml").write_text(
        "\n".join(
            [
                "id: test.needs_basin_wb_aa",
                "severity: info",
                "stage: [setup]",
                "requires: [basin_wb_aa]",
                "check: _test_needs_basin_wb_aa",
                "message: basin_wb_aa resolved",
            ]
        ),
        encoding="utf-8",
    )
    engine = DiagnosticEngine.from_directory(tmp_path)
    project = TxtInOutProject.read(minimal_project)
    findings = engine.run(project)
    # The minimal fixture ships basin_wb_aa.txt, so the requires resolves and
    # the check fires exactly once.
    assert len(findings) == 1
    assert fired == [minimal_project.name]


def test_engine_check_requires_dotted_path_runs_and_skips(
    clean_registry: None, tmp_path: Path, minimal_project: Path
) -> None:
    fired: list[str] = []

    @register_check("_test_needs_dotted")
    def _needs(project: TxtInOutProject) -> CheckResult:
        fired.append("ran")
        return CheckResult(evidence={})

    body_present = "\n".join(
        [
            "id: test.needs_dotted_present",
            "severity: info",
            "stage: [setup]",
            "requires: [outputs.basin_wb_aa]",
            "check: _test_needs_dotted",
            "message: dotted present",
        ]
    )
    body_absent = "\n".join(
        [
            "id: test.needs_dotted_absent",
            "severity: info",
            "stage: [setup]",
            "requires: [outputs.wetland_aa]",
            "check: _test_needs_dotted",
            "message: dotted absent",
        ]
    )
    (tmp_path / "present.yaml").write_text(body_present, encoding="utf-8")
    (tmp_path / "absent.yaml").write_text(body_absent, encoding="utf-8")
    engine = DiagnosticEngine.from_directory(tmp_path)
    project = TxtInOutProject.read(minimal_project)
    project = project.model_copy(
        update={"outputs": project.outputs.model_copy(update={"wetland_aa": None})}
    )
    findings = engine.run(project)
    # Dotted path to an existing DataFrame resolves → check fires; dotted
    # path to an output that is None on this project bails out in the
    # requires gate, so the second rule is skipped.
    assert [f.rule_ref for f in findings] == ["test.needs_dotted_present"]
    assert fired == ["ran"]
