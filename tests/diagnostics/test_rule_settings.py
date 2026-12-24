"""The rules' metadata and a project's own choices about them.

Every built-in rule names its origin (the SWAT+ Editor's model check, or
SWAT+ Studio) and its category; a rule that tests a value against limits
declares them as thresholds, which a project may change, and any rule can
be turned off (``swatplus_studio_v1/app/settings/rules.json``).
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from swatplus_studio.diagnostics.engine import INTERNAL_ERROR_KEY, DiagnosticEngine
from swatplus_studio.diagnostics.rule_settings import (
    RuleSettings,
    problems,
    read_rule_settings,
    values_in_force,
    write_rule_settings,
)
from swatplus_studio.parser.txtinout import TxtInOutProject

FIXTURES = Path(__file__).parents[1] / "fixtures"
URU = FIXTURES / "txtinout_uru_min"


@pytest.fixture(scope="module")
def engine() -> DiagnosticEngine:
    return DiagnosticEngine.from_builtin_rules()


def _rule_ids(findings: list) -> list[str]:  # type: ignore[type-arg]
    return [f.rule_ref for f in findings]


def test_every_builtin_rule_names_its_origin_and_category(engine: DiagnosticEngine) -> None:
    assert len(engine.rules) == 87
    for rule in engine.rules:
        assert rule.category is not None, rule.id
        from_editor = "swatplus_editor_check" in rule.references
        assert (rule.origin == "swatplus_check_editor_original") == from_editor, rule.id
    origins = [r.origin for r in engine.rules]
    assert origins.count("swatplus_check_editor_original") == 45


def test_no_check_asks_for_a_threshold_its_rule_does_not_declare(
    engine: DiagnosticEngine, tmp_path: Path
) -> None:
    projects = [FIXTURES / "txtinout_minimal"] + ([URU] if URU.is_dir() else [])
    for source in projects:
        project = TxtInOutProject.read(Path(shutil.copytree(source, tmp_path / source.name)))
        for stage in ("setup", "evaluation"):
            broken = [
                f.rule_ref
                for f in engine.run(project, stage=stage)
                if f.evidence.get(INTERNAL_ERROR_KEY)
            ]
            assert broken == [], f"{source.name} {stage}: {broken}"


def test_the_editor_thresholds_are_the_editors(engine: DiagnosticEngine) -> None:
    by_id = {r.id: r for r in engine.rules}
    assert by_id["wb.gw_ratio"].defaults == {"low": 0.22, "high": 0.69}
    assert by_id["wb.surq_ratio"].defaults == {"low": 0.31, "high": 0.78}
    assert by_id["pw.n_stress"].defaults == {"low": 1.0, "high": 60.0}
    assert by_id["res.seepage"].defaults == {"high": 25.0}
    assert by_id["psrc.share"].defaults["phosphorus_high"] == 55.0


def test_a_changed_threshold_changes_the_findings(
    engine: DiagnosticEngine, clean_setup_project: TxtInOutProject
) -> None:
    # The clean project has a 1-year warm-up: under the recommended 3.
    raw = clean_setup_project.print_prt.model_copy(update={"nyskip": 1})
    project = clean_setup_project.model_copy(update={"print_prt": raw})
    default = engine.run(project, settings=RuleSettings())
    assert "setup.warmup_length" in _rule_ids(default)
    one_year = RuleSettings(thresholds={"setup.warmup_length": {"recommended": 1}})
    assert "setup.warmup_length" not in _rule_ids(engine.run(project, settings=one_year))


def test_a_rule_turned_off_does_not_run(
    engine: DiagnosticEngine, clean_setup_project: TxtInOutProject
) -> None:
    raw = clean_setup_project.print_prt.model_copy(update={"nyskip": 1})
    project = clean_setup_project.model_copy(update={"print_prt": raw})
    off = RuleSettings(disabled=frozenset({"setup.warmup_length"}))
    assert "setup.warmup_length" not in _rule_ids(engine.run(project, settings=off))


def test_the_choices_travel_with_the_project(engine: DiagnosticEngine, tmp_path: Path) -> None:
    folder = Path(shutil.copytree(FIXTURES / "txtinout_minimal", tmp_path / "TxtInOut"))
    project = TxtInOutProject.read(folder)
    assert "setup.unused_inputs" in _rule_ids(engine.run(project))
    write_rule_settings(folder, RuleSettings(disabled=frozenset({"setup.unused_inputs"})))
    assert (folder / "swatplus_studio_v1" / "app" / "settings" / "rules.json").is_file()
    assert read_rule_settings(folder).disabled == {"setup.unused_inputs"}
    assert "setup.unused_inputs" not in _rule_ids(engine.run(project))


def test_an_unreadable_settings_file_changes_nothing(tmp_path: Path) -> None:
    path = tmp_path / "swatplus_studio_v1" / "app" / "settings" / "rules.json"
    path.parent.mkdir(parents=True)
    path.write_text("{not json", encoding="utf-8")
    assert read_rule_settings(tmp_path).empty


def test_values_in_force_keep_only_the_rules_thresholds(engine: DiagnosticEngine) -> None:
    rule = next(r for r in engine.rules if r.id == "wb.gw_ratio")
    settings = RuleSettings(
        thresholds={"wb.gw_ratio": {"low": 0.1, "made_up": 5.0, "high": float("inf")}}
    )
    assert values_in_force(rule, settings) == {"low": 0.1, "high": 0.69}


def test_settings_that_cannot_be_kept_say_why(engine: DiagnosticEngine) -> None:
    settings = RuleSettings(
        disabled=frozenset({"no.such_rule"}),
        thresholds={
            "wb.gw_ratio": {"low": 0.9},  # above the high limit, 0.69
            "lu.cn": {"middle": 50.0},
            "wx.wgn_ranges": {"pcp_ave_low": 700.0},  # above pcp_ave_high, 600
        },
    )
    found = problems(engine.rules, settings)
    assert "no rule 'no.such_rule'" in found
    assert "wb.gw_ratio: low (0.9) is above high (0.69)" in found
    assert "lu.cn has no threshold 'middle'" in found
    assert "wx.wgn_ranges: pcp_ave_low (700) is above pcp_ave_high (600)" in found
    assert problems(engine.rules, RuleSettings(thresholds={"lu.cn": {"high": 97.0}})) == []


def test_the_assistant_is_told_what_the_project_changed(tmp_path: Path) -> None:
    from swatplus_studio.assistant.app_context import render_project_settings

    folder = Path(shutil.copytree(FIXTURES / "txtinout_minimal", tmp_path / "TxtInOut"))
    assert "Rules this project" not in render_project_settings(folder)
    write_rule_settings(
        folder,
        RuleSettings(
            disabled=frozenset({"wb.gw_ratio"}), thresholds={"lu.cn": {"high": 97.0, "low": 35.0}}
        ),
    )
    text = render_project_settings(folder)
    assert "Rules this project turned off (they do not run): wb.gw_ratio." in text
    assert "Thresholds this project changed: lu.cn high 97 curve number (default 95)." in text
