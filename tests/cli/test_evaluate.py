"""Tests for the ``swatplus-studio evaluate`` command."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from typer.testing import CliRunner

from swatplus_studio.cli import app as root_app

_ANSI = re.compile(r"\x1b\[[0-9;]*m")
OBS_DIR = Path(__file__).parent.parent / "observed" / "fixtures" / "hmscal_mini" / "obs"


def _session_events(project: Path) -> list[dict[str, Any]]:
    sessions = sorted((project / "swatplus_studio_v1" / "app" / "logs").glob("session-*.jsonl"))
    assert len(sessions) == 1, sessions
    lines = sessions[0].read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def _fired_rules(project: Path) -> set[str]:
    return {
        e["fields"]["rule_id"]
        for e in _session_events(project)
        if e["event_type"] == "finding_emitted"
    }


def test_evaluate_runs_the_evaluation_rules(minimal_project_path: Path) -> None:
    result = CliRunner().invoke(root_app, ["evaluate", str(minimal_project_path)])
    assert result.exit_code == 0, result.output
    events = _session_events(minimal_project_path)
    assert events[0]["fields"]["command"] == "evaluate"
    assert events[-1]["fields"]["exit_code"] == 0
    fired = _fired_rules(minimal_project_path)
    # The fixture's outputs trip SWAT+ Editor checks (water balance, nutrient
    # cycles); without --observed the gauge rule is skipped.
    assert fired
    assert all(
        rule.split(".")[0] in {"wb", "nb", "pw", "ls", "lu", "psrc", "instream", "res"}
        for rule in fired
    )


def test_evaluate_with_observed_runs_the_gauge_rule(minimal_project_path: Path) -> None:
    result = CliRunner().invoke(
        root_app, ["evaluate", str(minimal_project_path), "--observed", str(OBS_DIR)]
    )
    assert result.exit_code == 0, result.output
    assert "gauge.streamflow_fit" in _fired_rules(minimal_project_path)
    start = _session_events(minimal_project_path)[0]["fields"]
    assert start["observed"] is not None


def test_evaluate_rejects_a_missing_observed_path(
    minimal_project_path: Path, tmp_path: Path
) -> None:
    result = CliRunner().invoke(
        root_app,
        ["evaluate", str(minimal_project_path), "--observed", str(tmp_path / "nowhere")],
    )
    assert result.exit_code == 2


def test_evaluate_help_lists_observed() -> None:
    result = CliRunner().invoke(root_app, ["evaluate", "--help"])
    assert result.exit_code == 0
    assert "--observed" in _ANSI.sub("", result.stdout)


def test_evaluate_explains_with_the_llm_unless_skipped(minimal_project_path: Path) -> None:
    # No key is configured in the test home, so the mock backend answers.
    result = CliRunner().invoke(root_app, ["evaluate", str(minimal_project_path), "--no-stream"])
    assert result.exit_code == 0, result.output
    start = _session_events(minimal_project_path)[0]["fields"]
    assert start["skip_llm"] is False


def test_topology_writes_the_basin_tables(minimal_project_path: Path, tmp_path: Path) -> None:
    out = tmp_path / "tables"
    result = CliRunner().invoke(
        root_app, ["topology", str(minimal_project_path), "--out", str(out)]
    )
    assert result.exit_code == 0, result.output
    assert "channels" in _ANSI.sub("", result.output)
    written = {p.name for p in out.iterdir()}
    assert {"aquifers.csv", "channels.csv", "routing_units.csv", "subbasins.csv"} <= written
