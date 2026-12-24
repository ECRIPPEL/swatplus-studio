"""Tests for ``swatplus_studio.diagnostics.rule.Rule``."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from swatplus_studio.diagnostics import Rule


def test_rule_load_minimal(rule_fixtures_dir: Path) -> None:
    rule = Rule.load(rule_fixtures_dir / "always_flag.yaml")
    assert rule.id == "test.always_flag"
    assert rule.severity == "warning"
    assert rule.stage == ("setup",)
    assert rule.requires == ()
    assert rule.check == "_test_always_flag"
    assert "{value}" in rule.message
    assert rule.references == ("synthetic_ref",)


def test_rule_load_wrong_stage(rule_fixtures_dir: Path) -> None:
    rule = Rule.load(rule_fixtures_dir / "wrong_stage.yaml")
    assert rule.stage == ("calibration",)
    assert rule.references == ()


def test_rule_load_with_requires(rule_fixtures_dir: Path) -> None:
    rule = Rule.load(rule_fixtures_dir / "requires_missing.yaml")
    assert rule.requires == ("slr_cli",)


def test_rule_is_frozen(rule_fixtures_dir: Path) -> None:
    rule = Rule.load(rule_fixtures_dir / "always_flag.yaml")
    with pytest.raises(ValidationError):
        rule.id = "other"  # type: ignore[misc]


def test_rule_rejects_missing_field(tmp_path: Path) -> None:
    p = tmp_path / "bad.yaml"
    p.write_text(
        "\n".join(
            [
                "id: test.bad",
                "severity: warning",
                "stage: [setup]",
                # check: deliberately missing
                "message: hello",
            ]
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValidationError):
        Rule.load(p)


def test_rule_rejects_unknown_extra(tmp_path: Path) -> None:
    p = tmp_path / "extra.yaml"
    p.write_text(
        "\n".join(
            [
                "id: test.extra",
                "severity: warning",
                "stage: [setup]",
                "check: _test_always_flag",
                "message: hello",
                "not_a_field: 1",
            ]
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValidationError):
        Rule.load(p)


def test_rule_rejects_bad_severity(tmp_path: Path) -> None:
    p = tmp_path / "sev.yaml"
    p.write_text(
        "\n".join(
            [
                "id: test.sev",
                "severity: fatal",
                "stage: [setup]",
                "check: _test_always_flag",
                "message: hi",
            ]
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValidationError):
        Rule.load(p)


def test_rule_rejects_empty_stage(tmp_path: Path) -> None:
    p = tmp_path / "stage.yaml"
    p.write_text(
        "\n".join(
            [
                "id: test.stage",
                "severity: warning",
                "stage: []",
                "check: _test_always_flag",
                "message: hi",
            ]
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValidationError):
        Rule.load(p)


def test_rule_rejects_non_mapping_yaml(tmp_path: Path) -> None:
    p = tmp_path / "scalar.yaml"
    p.write_text("just a string\n", encoding="utf-8")
    with pytest.raises(ValueError, match="must contain a mapping"):
        Rule.load(p)


def _rule_yaml(tmp_path: Path, *extra: str) -> Path:
    p = tmp_path / "rule.yaml"
    p.write_text(
        "\n".join(
            [
                "id: test.refs",
                "severity: warning",
                "stage: [setup]",
                "check: _test_always_flag",
                "message: hi",
                *extra,
            ]
        ),
        encoding="utf-8",
    )
    return p


def test_rule_accepts_citation_handles_and_url_sources(tmp_path: Path) -> None:
    rule = Rule.load(
        _rule_yaml(
            tmp_path,
            "references: [io:parameters.bsn:surq-lag, moriasi_2015]",
            "sources: [https://github.com/swat-model/swatplus/blob/main/src/basin_module.f90]",
        )
    )
    assert rule.references == ("io:parameters.bsn:surq-lag", "moriasi_2015")
    assert rule.sources == (
        "https://github.com/swat-model/swatplus/blob/main/src/basin_module.f90",
    )


def test_rule_sources_default_empty(rule_fixtures_dir: Path) -> None:
    assert Rule.load(rule_fixtures_dir / "always_flag.yaml").sources == ()


def test_rule_rejects_url_in_references(tmp_path: Path) -> None:
    # A URL can never be matched by the [doc:<id>] citation pattern, so it
    # would be an uncitable reference; it belongs in ``sources``.
    p = _rule_yaml(tmp_path, "references: [https://github.com/swat-model/swatplus]")
    with pytest.raises(ValidationError, match="sources"):
        Rule.load(p)


def test_rule_rejects_doc_marker_in_references(tmp_path: Path) -> None:
    p = _rule_yaml(tmp_path, "references: ['doc:io:time.sim:day-start']")
    with pytest.raises(ValidationError, match="citation syntax"):
        Rule.load(p)


def test_rule_rejects_non_url_source(tmp_path: Path) -> None:
    p = _rule_yaml(tmp_path, "sources: [moriasi_2015]")
    with pytest.raises(ValidationError, match="not an http"):
        Rule.load(p)


def test_builtin_rule_references_are_citable(rule_fixtures_dir: Path) -> None:
    # Every bundled rule loads (validators run) and each reference matches
    # the formatter's citation pattern end to end.
    from swatplus_studio.diagnostics import DiagnosticEngine
    from swatplus_studio.prompts.formatter import format_module1_response

    rules = (
        *DiagnosticEngine.from_builtin_rules().rules,
        Rule.load(rule_fixtures_dir / "always_flag.yaml"),
    )
    refs = [ref for rule in rules for ref in rule.references]
    assert refs, "expected at least the fixture's synthetic_ref"
    for rule in rules:
        for ref in rule.references:
            reply = format_module1_response(f"see [doc:{ref}]", {ref})
            assert [c.handle for c in reply.citations] == [ref]
