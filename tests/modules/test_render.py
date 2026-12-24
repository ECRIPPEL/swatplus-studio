"""Tests for :func:`swatplus_studio.modules.setup_check.render_setup_check_result`.

Render tests assert on the printed *strings*, not on Rich's internal
object tree — the contract we care about is "modeler opens the terminal
and can read the report", so we grab the console output with
``Console(record=True)`` and inspect it.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from rich.console import Console

from swatplus_studio.diagnostics.drift import DriftRecord
from swatplus_studio.diagnostics.finding import Finding
from swatplus_studio.modules import SetupCheckResult, render_setup_check_result
from swatplus_studio.prompts import FormattedResponse, ProjectSummary
from swatplus_studio.prompts.formatter import Citation


def _result(
    *,
    findings: tuple[Finding, ...] = (),
    response: FormattedResponse | None = None,
    llm_error: str | None = None,
) -> SetupCheckResult:
    summary = ProjectSummary(
        sim_start_year=2001,
        sim_end_year=2010,
        warmup_years=2,
        n_hrus=12,
        n_channels=3,
        n_aquifers=2,
        n_subbasins=3,
        pet_method=1,
        basin_area_km2=45.2,
    )
    return SetupCheckResult(
        project_path=Path("tests/fixtures/txtinout_minimal"),
        summary=summary,
        findings=findings,
        response=response,
        duration_ms=42,
        llm_error=llm_error,
    )


def _render(result: SetupCheckResult) -> str:
    console = Console(record=True, width=120)
    render_setup_check_result(result, console)
    return console.export_text()


def test_render_prints_project_path_in_summary_panel() -> None:
    out = _render(_result())
    assert "txtinout_minimal" in out


def test_render_shows_summary_fields() -> None:
    out = _render(_result())
    # A couple of known summary rows must be present so the reader can
    # orient themselves on the project at a glance.
    assert "sim_start_year" in out
    assert "2001" in out
    assert "pet_method" in out


def test_render_empty_findings_section_prints_zero_header() -> None:
    out = _render(_result())
    assert "Diagnostic findings (0)" in out


def test_render_findings_table_lists_each_finding() -> None:
    findings = (
        Finding(
            id="setup.files_present",
            severity="error",
            location=None,
            evidence={},
            rule_ref="setup.files_present",
            message="Required file missing: time.sim",
            references=("swatplus_io_spec",),
        ),
        Finding(
            id="setup.warmup_length",
            severity="warning",
            location=None,
            evidence={},
            rule_ref="setup.warmup_length",
            message="Warm-up is 50% of the simulation span",
            references=(),
        ),
    )
    out = _render(_result(findings=findings))
    assert "setup.files_present" in out
    assert "setup.warmup_length" in out
    assert "Required file missing" in out
    assert "Warm-up is 50%" in out
    assert "error" in out
    assert "warning" in out


def test_render_omits_llm_panel_when_response_none() -> None:
    out = _render(_result(response=None))
    assert "LLM response" not in out


def test_render_llm_panel_appears_when_response_present() -> None:
    response = FormattedResponse(
        text="See [doc:alpha] for detail.",
        citations=(Citation(handle="alpha", start=4, end=15, marker="[doc:alpha]"),),
        unknown_citations=(),
    )
    out = _render(_result(response=response))
    assert "LLM response" in out
    assert "[doc:alpha]" in out


def test_render_llm_panel_flags_unknown_citations() -> None:
    response = FormattedResponse(
        text="See [doc:unknown_handle] for detail.",
        citations=(
            Citation(
                handle="unknown_handle",
                start=4,
                end=24,
                marker="[doc:unknown_handle]",
            ),
        ),
        unknown_citations=("unknown_handle",),
    )
    out = _render(_result(response=response))
    # The unknown-handle call-out sits in the panel title so a skim
    # catches citations pointing outside the allowlist.
    assert "unknown_handle" in out
    assert "unknown" in out.lower()


def test_render_shows_llm_error_panel_after_findings() -> None:
    out = _render(_result(llm_error="AuthError: invalid [x-api-key]"))
    # Brackets survive verbatim: the message is rendered as Text, not markup.
    assert "LLM unavailable: AuthError: invalid [x-api-key]" in out
    assert out.index("Project summary") < out.index("Diagnostic findings")
    assert out.index("Diagnostic findings") < out.index("LLM unavailable")
    assert "LLM response" not in out


def test_render_omits_llm_error_panel_when_no_error() -> None:
    out = _render(_result())
    assert "LLM unavailable" not in out


def test_render_prints_duration_footer() -> None:
    out = _render(_result())
    assert "42 ms" in out


def test_render_findings_table_shows_rule_not_finding_id() -> None:
    finding = Finding(
        id="hru.fk_consistency#7",
        severity="error",
        location="hru-data.hru:row=7",
        evidence={},
        rule_ref="hru.fk_consistency",
        message="soil='x' has no match in soils.sol",
    )
    out = _render(_result(findings=(finding,)))
    assert "hru.fk_consistency" in out
    assert "#7" not in out


def _unknown_column(file: str, column: str) -> DriftRecord:
    return DriftRecord(
        file=file,
        column=column,
        observed="0.0",
        expected_by_fortran="<pending source consultation>",
        category="unknown_column",
        source_ref="<pending>",
    )


def test_render_omits_parser_notes_when_there_is_nothing_to_show() -> None:
    tool_bug = DriftRecord(
        file="parameters.bsn",
        column="day_lag_max",
        observed="0.00000",
        expected_by_fortran="integer",
        category="tool_bug",
        source_ref="https://example.org/ref",
    )
    # A drift of another category feeds a rule, not the footer.
    out = _render(replace(_result(), drifts=(tool_bug,)))
    assert "Parser notes" not in out


def test_render_parser_notes_list_unknown_columns_by_file() -> None:
    drifts = (
        _unknown_column("hru-data.hru", "new_a"),
        _unknown_column("channel_sd_aa.txt", "flo_x"),
        _unknown_column("hru-data.hru", "new_b"),
        # Same column seen twice (e.g. two output tables) is listed once.
        _unknown_column("hru-data.hru", "new_a"),
    )
    out = _render(replace(_result(), drifts=drifts))
    assert "Parser notes" in out
    assert "Unknown columns" in out
    assert "hru-data.hru: new_a, new_b" in out
    assert "channel_sd_aa.txt: flo_x" in out
    # The footer comes after the findings and before the duration line.
    assert out.index("Diagnostic findings") < out.index("Parser notes") < out.index("42 ms")


def test_render_parser_notes_cap_long_column_lists() -> None:
    drifts = tuple(_unknown_column("basin_wb_aa.txt", f"col{i}") for i in range(10))
    out = _render(replace(_result(), drifts=drifts))
    assert "basin_wb_aa.txt: col0, col1, col2, col3, col4, col5 (+4 more)" in out
    assert "col6" not in out


def _read_differently(file: str, column: str, observed: str) -> DriftRecord:
    return DriftRecord(
        file=file,
        column=column,
        observed=observed,
        expected_by_fortran="exactly 2 rows; SWAT+ ignores what follows",
        category="user_invalid",
        source_ref="https://example.org/ref",
    )


def test_render_parser_notes_list_what_swat_reads_differently() -> None:
    drifts = (
        _read_differently("ls_unit.def", "<declared count>", "1 line(s) after the 2 declared rows"),
        _unknown_column("hru-data.hru", "new_a"),
    )
    out = _render(replace(_result(), drifts=drifts))
    assert "Read differently by SWAT+" in out
    assert "ls_unit.def, <declared count>: 1 line(s) after the 2 declared rows" in out
    assert "SWAT+: exactly 2 rows; SWAT+ ignores what follows" in out
    assert "Unknown columns" in out


def test_render_parser_notes_cap_what_swat_reads_differently() -> None:
    drifts = tuple(_read_differently("object.prt", "obj_typ", f"row {i}") for i in range(13))
    out = _render(replace(_result(), drifts=drifts))
    assert "object.prt, obj_typ: row 9" in out
    assert "row 10" not in out
    assert "(+3 more)" in out


def test_render_parser_notes_list_ignored_files_and_output_errors() -> None:
    result = replace(
        _result(),
        ignored_files=("reservoir.con", "reservoir.res"),
        output_errors=(("channel_sd_aa.txt", "row 3: expected 60 columns, got 12 [x]"),),
    )
    out = _render(result)
    assert "Not read" in out
    assert "reservoir.con, reservoir.res" in out
    assert "Output files that failed to parse" in out
    # Rendered as text, so brackets in a parser message survive.
    assert "channel_sd_aa.txt: row 3: expected 60 columns, got 12 [x]" in out
    assert "Unknown columns" not in out


def test_render_parser_notes_drop_the_folder_from_output_errors() -> None:
    # Output parse errors read ``<path>:<line>: <reason>``.
    error = str(Path("some", "project", "basin_wb_aa.txt")) + ":4: expected 32 columns"
    out = _render(replace(_result(), output_errors=(("basin_wb_aa.txt", error),)))
    assert "basin_wb_aa.txt:4: expected 32 columns" in out
    assert "project" not in out.split("Output files that failed to parse")[1]
