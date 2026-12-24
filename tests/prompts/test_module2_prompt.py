"""Tests for the Module 2 (calibration) prompt, its grounding and its selection by stage."""

from __future__ import annotations

from importlib.resources import files
from pathlib import Path
from typing import Any

import pytest

import swatplus_studio.modules.setup_check as setup_check
from swatplus_studio.diagnostics.finding import Finding
from swatplus_studio.llm.backends.mock import MockBackend
from swatplus_studio.prompts import (
    ProjectSummary,
    build_grounded_module2_prompt,
    build_module2_prompt,
    build_module3_prompt,
    retrieve_passages_for_terms,
)
from swatplus_studio.retrieval import RetrievedPassage


def _finding(rule: str, message: str, severity: str = "info") -> Finding:
    return Finding(
        id=f"{rule}#1",
        severity=severity,  # type: ignore[arg-type]
        location="iteration1/runs",
        evidence={},
        rule_ref=rule,
        message=message,
    )


def _passage(handle: str, text: str, score: float = 1.0) -> RetrievedPassage:
    return RetrievedPassage(
        handle=handle,
        text=text,
        score=score,
        source_ref="https://swatplus.gitbook.io/io-docs/llms-full.txt",
        metadata={"file": "hydrology.hyd", "section": handle},
    )


def _retriever(script: dict[str, tuple[RetrievedPassage, ...]], seen: list[str]) -> Any:
    def search(query: str, k: int = 3) -> tuple[RetrievedPassage, ...]:
        seen.append(query)
        return script.get(query, ())[:k]

    return search


def test_template_has_the_three_placeholders() -> None:
    text = (
        files("swatplus_studio.prompts").joinpath("module2_system.md").read_text(encoding="utf-8")
    )
    for placeholder in ("{{PROJECT_SUMMARY}}", "{{FINDINGS}}", "{{STATIC_PASSAGES}}"):
        assert text.count(placeholder) == 1
    assert chr(0x2014) not in text  # the house style writes no em-dashes


def test_module2_prompt_renders_the_findings() -> None:
    finding = _finding("cal.acceptance", "iteration1 (annual): 9 of 250 runs accepted")
    system, user = build_module2_prompt([finding], ProjectSummary(n_channels=3))
    assert system.content.startswith("# SWAT+ Calibration Assistant")
    assert "{{" not in system.content
    assert "### info: cal.acceptance" in system.content
    assert "calibration report" in user.content
    assert build_module3_prompt([finding], ProjectSummary())[0].content != system.content


def test_terms_keep_hits_that_name_them_breadth_first() -> None:
    seen: list[str] = []
    search = _retriever(
        {
            "esco": (
                _passage("doc:io:hydrology.hyd:esco", "esco: soil evaporation compensation", 9),
                _passage("doc:io:_general:rain", "half-hour rain, nothing about it", 8),
                _passage("doc:io:hydrology.hyd:hydrology-hyd", "esco and epco columns", 7),
            ),
            "alpha": (
                _passage("doc:io:aquifer.aqu:alpha", "alpha: baseflow recession", 3),
                _passage("doc:io:_general:alphabet", "alphabetical order", 2),
            ),
        },
        seen,
    )
    passages = retrieve_passages_for_terms(["esco", "alpha", "esco", " "], retriever=search)
    assert seen == ["esco", "alpha"]  # each term once, blanks skipped
    # each term's first hit, then the second ones; hits that do not name the term drop out
    assert [p.id for p in passages] == [
        "io:hydrology.hyd:esco",
        "io:aquifer.aqu:alpha",
        "io:hydrology.hyd:hydrology-hyd",
    ]


def test_a_failing_term_query_is_skipped() -> None:
    def search(query: str, k: int = 3) -> tuple[RetrievedPassage, ...]:
        if query == "cn2":
            raise OSError("index unreadable")
        return (_passage(f"doc:io:x:{query}", f"{query} text"),)

    assert [p.id for p in retrieve_passages_for_terms(["cn2", "esco"], retriever=search)] == [
        "io:x:esco"
    ]


def test_calibration_findings_query_nothing_and_setup_findings_come_first() -> None:
    seen: list[str] = []
    can_max = _finding("hru.can_max_uniform", "All HRUs share can_max", "warning")
    search = _retriever(
        {
            "hru.can_max_uniform All HRUs share can_max": (
                _passage("doc:io:_general:canopy-storage", "canopy storage"),
            ),
            "esco": (_passage("doc:io:hydrology.hyd:esco", "esco text"),),
        },
        seen,
    )
    findings = [_finding("cal.acceptance", "9 of 250 runs accepted"), can_max]
    messages, passages = build_grounded_module2_prompt(
        findings, ProjectSummary(), terms=["esco"], retriever=search
    )
    assert seen == ["hru.can_max_uniform All HRUs share can_max", "esco"]
    assert [p.id for p in passages] == ["io:_general:canopy-storage", "io:hydrology.hyd:esco"]
    assert "[io:hydrology.hyd:esco]" in messages[0].content


def test_the_passages_are_capped() -> None:
    def search(query: str, k: int = 3) -> tuple[RetrievedPassage, ...]:
        return (_passage(f"doc:io:x:{query}", f"{query} text"),)

    terms = [f"p{i}" for i in range(30)]
    _, passages = build_grounded_module2_prompt(
        [], ProjectSummary(), terms=terms, retriever=search, max_passages=5
    )
    assert [p.id for p in passages] == [f"io:x:p{i}" for i in range(5)]


async def test_run_reviews_a_calibration_with_the_module2_prompt(
    no_real_retrieval: None,
    monkeypatch: pytest.MonkeyPatch,
    finished_calibration: tuple[Path, Path],
    tmp_path: Path,
) -> None:
    del no_real_retrieval
    from swatplus_studio.calibration.results import read_stored_config

    root = finished_calibration[1]
    calls: list[dict[str, Any]] = []
    real = setup_check.build_grounded_module2_prompt

    def spy(*args: Any, **kwargs: Any) -> Any:
        calls.append(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(setup_check, "build_grounded_module2_prompt", spy)
    result = await setup_check.run_setup_check(
        Path(read_stored_config(root).project),
        backend=MockBackend(),
        stage="calibration",
        calibration=root,
        retrieval_cache_dir=tmp_path,
    )
    assert len(calls) == 1
    assert calls[0]["terms"] == ("cn2", "esco")
    assert result.response is not None
    assert "cal.plan" in {f.rule_ref for f in result.findings}


async def test_run_without_a_calibration_in_the_project_says_so(tmp_path: Path) -> None:
    from tests.calibration.project import write_setup

    project = write_setup(tmp_path).parent / "TxtInOut"
    with pytest.raises(ValueError, match="no calibration"):
        await setup_check.run_setup_check(
            project, backend=MockBackend(), stage="calibration", skip_llm=True
        )
