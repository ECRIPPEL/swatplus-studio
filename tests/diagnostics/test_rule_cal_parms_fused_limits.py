"""Tests for rule ``setup.cal_parms.fused_limits``.

The parser splits a ``cal_parms.cal`` pair written without a blank and
records the row as drift; the rule reports those records. The project is
read from disk so the drift travels the same way it does for a user.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from swatplus_studio.diagnostics import DiagnosticEngine, Finding
from swatplus_studio.parser.txtinout import TxtInOutProject

_RULE = "setup.cal_parms.fused_limits"


def _findings(project: TxtInOutProject) -> list[Finding]:
    engine = DiagnosticEngine.from_builtin_rules()
    return [f for f in engine.run(project, stage="setup") if f.rule_ref == _RULE]


def test_silent_when_every_row_has_five_values(clean_setup_project: TxtInOutProject) -> None:
    assert _findings(clean_setup_project) == []


def test_warns_about_the_rows_swat_cannot_read(minimal_project: Path, tmp_path: Path) -> None:
    project_dir = Path(shutil.copytree(minimal_project, tmp_path / "TxtInOut"))
    cal_parms = project_dir / "cal_parms.cal"
    text = cal_parms.read_text(encoding="utf-8").replace("3\n", "4\n", 1)
    cal_parms.write_text(
        text + "pst_solub      pst       0.0000011000000.00000   mg/L\n", encoding="utf-8"
    )
    project = TxtInOutProject.read(project_dir)
    assert project.cal_parms_cal is not None
    solub = project.cal_parms_cal.by_name("pst_solub")
    assert solub is not None and solub.abs_max == 11000000.0
    findings = _findings(project)
    assert len(findings) == 1
    f = findings[0]
    assert f.severity == "warning"
    assert f.location == "cal_parms.cal"
    assert f.evidence["count"] == 1
    assert f.evidence["rows"] == "pst_solub (line 7): 0.0000011000000.00000"
    assert "Put a blank between the two numbers" in f.message
