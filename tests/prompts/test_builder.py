"""Tests for :mod:`swatplus_ai.prompts.builder`."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from swatplus_ai.llm.interface import Message
from swatplus_ai.prompts.builder import (
    ProjectSummary,
    StaticPassage,
    build_module1_prompt,
)
from swatplus_studio.assistant.summary import summarize_project
from swatplus_studio.diagnostics.engine import INTERNAL_ERROR_KEY
from swatplus_studio.diagnostics.finding import Finding
from swatplus_studio.parser.txtinout import TxtInOutProject


def test_returns_two_messages_system_then_user(
    summary: ProjectSummary,
    error_a: Finding,
) -> None:
    messages = build_module1_prompt([error_a], summary)
    assert len(messages) == 2
    assert messages[0].role == "system"
    assert messages[1].role == "user"
    assert all(isinstance(m, Message) for m in messages)


def test_all_placeholders_substituted(
    summary: ProjectSummary,
    error_a: Finding,
    passage_a: StaticPassage,
) -> None:
    messages = build_module1_prompt([error_a], summary, [passage_a])
    system = messages[0].content
    # No {{VAR}} survives rendering.
    assert not re.search(r"\{\{[A-Z_]+\}\}", system)


def test_findings_errors_before_warnings(
    summary: ProjectSummary,
    error_a: Finding,
    error_b: Finding,
    warning_a: Finding,
) -> None:
    # Pass findings in an order that forces the builder to re-group.
    messages = build_module1_prompt([warning_a, error_b, error_a], summary)
    body = messages[0].content
    first_warning = body.index("### warning:")
    for rule_ref in (error_a.rule_ref, error_b.rule_ref):
        assert body.index(f"### error: {rule_ref}\n") < first_warning


def test_same_severity_sorted_by_rule(
    summary: ProjectSummary,
    error_a: Finding,
    error_b: Finding,
) -> None:
    # error_a is "setup.files_present", error_b "chan.routing_topology".
    # Expect chan.* before setup.* regardless of input order.
    messages = build_module1_prompt([error_a, error_b], summary)
    body = messages[0].content
    assert body.index(f"### error: {error_b.rule_ref}\n") < body.index(
        f"### error: {error_a.rule_ref}\n"
    )


def test_findings_of_one_rule_keep_emission_order_under_rule_heading(
    summary: ProjectSummary,
) -> None:
    # Per-finding ids (``rule#n``) would sort "#10" before "#2"; grouping
    # is by rule and keeps the engine's order, and headings name the rule.
    findings = [
        Finding(
            id=f"hru.fk_consistency#{n}",
            severity="error",
            location=f"hru-data.hru:row={n}",
            evidence={},
            rule_ref="hru.fk_consistency",
            message=f"row {n}",
        )
        for n in (2, 10)
    ]
    body = build_module1_prompt(findings, summary)[0].content
    assert body.index("hru-data.hru:row=2") < body.index("hru-data.hru:row=10")
    assert body.count("### error: hru.fk_consistency\n") == 2
    assert "#2" not in body and "#10" not in body


def test_static_passages_none_renders_literal(
    summary: ProjectSummary,
    error_a: Finding,
) -> None:
    messages = build_module1_prompt([error_a], summary, None)
    assert "None provided." in messages[0].content


def test_static_passages_empty_list_renders_literal(
    summary: ProjectSummary,
    error_a: Finding,
) -> None:
    messages = build_module1_prompt([error_a], summary, [])
    assert "None provided." in messages[0].content


def test_static_passages_two_blocks_in_order(
    summary: ProjectSummary,
    error_a: Finding,
    passage_a: StaticPassage,
    passage_b: StaticPassage,
) -> None:
    messages = build_module1_prompt([error_a], summary, [passage_a, passage_b])
    body = messages[0].content
    idx_a = body.index(f"## [{passage_a.id}] {passage_a.title}")
    idx_b = body.index(f"## [{passage_b.id}] {passage_b.title}")
    assert idx_a < idx_b
    assert passage_a.body in body
    assert passage_b.body in body
    assert f"source: {passage_a.source}" in body
    assert f"source: {passage_b.source}" in body


def test_project_summary_from_project_extracts_fields(minimal_project_path: Path) -> None:
    project = TxtInOutProject.read(minimal_project_path)
    s = summarize_project(project)
    assert s.sim_start_year == project.time_sim.yrc_start
    assert s.sim_end_year == project.time_sim.yrc_end
    assert s.warmup_years == project.print_prt.nyskip
    assert s.pet_method == project.codes_bsn.pet
    # The minimal fixture ships object.cnt, so count fields are populated.
    assert project.object_cnt is not None
    assert s.n_hrus == project.object_cnt.hru
    assert s.n_channels == project.object_cnt.cha
    assert s.n_aquifers == project.object_cnt.aqu
    assert s.n_subbasins == project.object_cnt.rtu
    assert s.basin_area_km2 == pytest.approx(project.object_cnt.tot_area / 100.0)


def test_project_summary_converts_tot_area_hectares_to_km2(minimal_project_path: Path) -> None:
    # object.cnt stores tot_area in hectares; the minimal fixture ships
    # 200.00 ha, which is 2.0 km2. Pinning the literal catches a
    # regression back to the raw hectare value (200.0).
    project = TxtInOutProject.read(minimal_project_path)
    assert project.object_cnt is not None
    assert project.object_cnt.tot_area == pytest.approx(200.0)
    s = summarize_project(project)
    assert s.basin_area_km2 == pytest.approx(2.0)


def test_project_summary_tolerates_missing_object_cnt(minimal_project_path: Path) -> None:
    project = TxtInOutProject.read(minimal_project_path)
    trimmed = project.model_copy(update={"object_cnt": None})
    s = summarize_project(trimmed)
    # Required fields still populated.
    assert s.sim_start_year == project.time_sim.yrc_start
    assert s.warmup_years == project.print_prt.nyskip
    assert s.pet_method == project.codes_bsn.pet
    # Counts degrade to None instead of raising.
    assert s.n_hrus is None
    assert s.n_channels is None
    assert s.n_aquifers is None
    assert s.n_subbasins is None
    assert s.basin_area_km2 is None


def test_template_contains_never_invent_guardrail(
    summary: ProjectSummary,
    error_a: Finding,
) -> None:
    messages = build_module1_prompt([error_a], summary)
    # The "never invent" ground rule must survive into the rendered prompt —
    # the template is data, so pinning its critical phrasing is fair game.
    assert "never invent" in messages[0].content.lower()


def test_user_message_mentions_diagnostic_report(
    summary: ProjectSummary,
    error_a: Finding,
) -> None:
    messages = build_module1_prompt([error_a], summary)
    user_content = messages[1].content.lower()
    assert "diagnostic" in user_content or "report" in user_content


def test_finding_without_references_renders_dash(
    summary: ProjectSummary,
    error_b: Finding,
) -> None:
    # error_b has references=() by construction.
    messages = build_module1_prompt([error_b], summary)
    body = messages[0].content
    # The block for this finding ends with "references: none", never an empty
    # string: otherwise the LLM sees a dangling label with no value.
    assert "references: none" in body
    assert "references: \n" not in body
    assert "references: ," not in body


def test_finding_sources_render_as_plain_links(
    summary: ProjectSummary,
    error_b: Finding,
) -> None:
    changelog = "https://github.com/swat-model/swatplus-editor/blob/main/CHANGELOG.md"
    with_sources = error_b.model_copy(update={"sources": (changelog,)})
    body = build_module1_prompt([with_sources], summary)[0].content
    # The builder renders an empty references list as "none".
    assert f"- references: none\n- sources: {changelog}" in body
    # Without sources the line is omitted rather than rendered empty.
    assert "- sources:" not in build_module1_prompt([error_b], summary)[0].content


def test_internal_error_reaches_the_llm_without_the_exception_text(
    summary: ProjectSummary,
    error_b: Finding,
) -> None:
    internal = error_b.model_copy(
        update={
            "evidence": {
                INTERNAL_ERROR_KEY: True,
                "exception": "KeyError",
                "detail": "KeyError: 'C:/x'",
            },
            "message": "Internal error in SWAT+ Studio: rule x could not be evaluated (KeyError: 'C:/x').",
        }
    )
    body = build_module1_prompt([internal], summary)[0].content
    assert "could not evaluate this rule (an internal error of the tool)" in body
    assert "KeyError" not in body
    assert "C:/x" not in body
