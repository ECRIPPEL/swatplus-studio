"""Tests for rule ``setup.sft.plant_layout``.

The plant soft-calibration parsers record the group layouts SWAT+ reads
differently as drift; the rule reports those records. The project is
read from disk so the drift travels the same way it does for a user.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from swatplus_studio.diagnostics import DiagnosticEngine, Finding
from swatplus_studio.parser.txtinout import TxtInOutProject

_RULE = "setup.sft.plant_layout"


def _findings(project: TxtInOutProject) -> list[Finding]:
    engine = DiagnosticEngine.from_builtin_rules()
    return [f for f in engine.run(project, stage="setup") if f.rule_ref == _RULE]


def test_silent_on_the_editor_defaults(clean_setup_project: TxtInOutProject) -> None:
    assert _findings(clean_setup_project) == []


def test_warns_about_a_two_value_group_line_with_targets(
    minimal_project: Path, tmp_path: Path
) -> None:
    project_dir = Path(shutil.copytree(minimal_project, tmp_path / "TxtInOut"))
    (project_dir / "plant_gro.sft").write_text(
        "plant_gro.sft: synthetic\n1\nname num\ncrops 1\n"
        "  name  yld  npp  lai_mx  wstress  astress  tstress\n"
        "  corn  8.0  12.0  4.5  0.1  0.0  0.2\n",
        encoding="utf-8",
    )
    project = TxtInOutProject.read(project_dir)
    assert project.plant_gro_sft is not None
    assert len(project.plant_gro_sft.groups[0].targets) == 1
    (f,) = _findings(project)
    assert f.severity == "warning"
    assert f.location == "plant_gro.sft"
    assert f.evidence["count"] == 1
    assert "group crops (line 4) gives name and num only" in f.message
    assert "the group line is name, lum_num and nspu" in f.message
