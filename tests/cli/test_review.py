"""Tests for the ``swatplus-studio review`` command (Module 2, a calibration's review)."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

from typer.testing import CliRunner

from swatplus_studio.calibration.results import read_stored_config
from swatplus_studio.cli import app as root_app
from tests.calibration.project import write_setup

_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def _output(result_output: str) -> str:
    return _ANSI.sub("", result_output)


def _copy(finished_calibration: tuple[Path, Path], tmp_path: Path) -> tuple[Path, Path]:
    """The calibration project and folder copied, so the session log stays out of the shared one."""
    yaml_path, root = finished_calibration
    base = Path(shutil.copytree(yaml_path.parent, tmp_path / "copy"))
    return base / "calibration.yaml", base / root.relative_to(yaml_path.parent)


def test_review_a_calibration_folder_without_the_llm(
    finished_calibration: tuple[Path, Path], tmp_path: Path
) -> None:
    _, root = _copy(finished_calibration, tmp_path)
    result = CliRunner().invoke(
        root_app, ["review", str(root), "--skip-llm"], env={"COLUMNS": "200"}
    )
    assert result.exit_code == 0, result.output
    text = _output(result.output)
    for rule in ("cal.plan", "cal.morris_classes", "cal.acceptance", "cal.narrowing"):
        assert rule in text
    assert "LLM response" not in text
    project = Path(read_stored_config(root).project)
    sessions = sorted((project / "swatplus_studio_v1" / "app" / "logs").glob("session-*.jsonl"))
    start = json.loads(sessions[-1].read_text(encoding="utf-8").splitlines()[0])
    assert start["fields"]["command"] == "review"


def test_review_a_yaml_reads_the_folder_it_runs_in(
    finished_calibration: tuple[Path, Path],
) -> None:
    yaml_path, _ = finished_calibration
    result = CliRunner().invoke(
        root_app, ["review", str(yaml_path), "--skip-llm"], env={"COLUMNS": "200"}
    )
    assert result.exit_code == 0, result.output
    assert "cal.acceptance" in _output(result.output)


def test_review_a_yaml_not_started_shows_the_plan(tmp_path: Path) -> None:
    yaml_path = write_setup(tmp_path)
    result = CliRunner().invoke(
        root_app, ["review", str(yaml_path), "--skip-llm"], env={"COLUMNS": "200"}
    )
    assert result.exit_code == 0, result.output
    text = _output(result.output)
    assert "cal.plan" in text and "status waiting / waiting" in text
    assert "cal.acceptance" not in text


def test_review_with_the_mock_llm_explains_the_findings(
    finished_calibration: tuple[Path, Path], tmp_path: Path
) -> None:
    _, root = _copy(finished_calibration, tmp_path)
    result = CliRunner().invoke(
        root_app, ["review", str(root), "--provider", "mock", "--no-stream"]
    )
    assert result.exit_code == 0, result.output
    assert "LLM response" in _output(result.output)


def test_review_a_bad_yaml_fails_with_the_reason(tmp_path: Path) -> None:
    bad = tmp_path / "calibration.yaml"
    bad.write_text("name: test\nseed: 1\n", encoding="utf-8")
    result = CliRunner().invoke(root_app, ["review", str(bad), "--skip-llm"])
    assert result.exit_code == 1
    assert "review failed" in _output(result.output)
