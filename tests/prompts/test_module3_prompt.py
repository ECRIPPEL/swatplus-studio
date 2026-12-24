"""Tests for the Module 3 (evaluation) prompt and its selection by stage."""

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
    build_module1_prompt,
    build_module3_prompt,
)

MINIMAL = Path(__file__).parent.parent / "fixtures" / "txtinout_minimal"


def _finding() -> Finding:
    return Finding(
        id="gauge.streamflow_fit#1",
        severity="warning",
        location="gauge 11110000",
        evidence={},
        rule_ref="gauge.streamflow_fit",
        message="Gauge 11110000 (cha002), daily: NSE 0.30. Unsatisfactory: NSE.",
        references=("moriasi_2015",),
    )


def test_template_has_the_three_placeholders() -> None:
    text = (
        files("swatplus_studio.prompts").joinpath("module3_system.md").read_text(encoding="utf-8")
    )
    for placeholder in ("{{PROJECT_SUMMARY}}", "{{FINDINGS}}", "{{STATIC_PASSAGES}}"):
        assert text.count(placeholder) == 1


def test_module3_prompt_renders_the_findings() -> None:
    summary = ProjectSummary(n_channels=3)
    system, user = build_module3_prompt([_finding()], summary)
    assert system.role == "system"
    assert system.content.startswith("# SWAT+ Evaluation Assistant")
    assert "{{" not in system.content
    assert "### warning: gauge.streamflow_fit" in system.content
    assert "- n_channels: 3" in system.content
    assert user.role == "user"
    assert "evaluation report" in user.content
    # Same findings, different framing from the setup check.
    assert build_module1_prompt([_finding()], summary)[0].content != system.content


@pytest.mark.parametrize(("stage", "expected"), [("evaluation", 3), ("setup", 1)])
async def test_run_picks_the_prompt_by_stage(
    no_real_retrieval: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    stage: str,
    expected: int,
) -> None:
    del no_real_retrieval
    used: list[int] = []
    for module, name in (
        (1, "build_grounded_module1_prompt"),
        (3, "build_grounded_module3_prompt"),
    ):
        real = getattr(setup_check, name)

        def spy(*args: Any, _real: Any = real, _module: int = module, **kwargs: Any) -> Any:
            used.append(_module)
            return _real(*args, **kwargs)

        monkeypatch.setattr(setup_check, name, spy)
    result = await setup_check.run_setup_check(
        MINIMAL,
        backend=MockBackend(),
        stage=stage,
        retrieval_cache_dir=tmp_path,  # type: ignore[arg-type]
    )
    assert used == [expected]
    assert result.response is not None
