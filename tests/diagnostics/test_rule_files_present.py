"""Tests for rule ``setup.files_present``."""

from __future__ import annotations

import pytest

from swatplus_ai.diagnostics import DiagnosticEngine, Finding
from swatplus_ai.parser.txtinout import TxtInOutProject


def _engine() -> DiagnosticEngine:
    return DiagnosticEngine.from_builtin_rules()


def _findings(project: TxtInOutProject) -> list[Finding]:
    return [f for f in _engine().run(project, stage="setup") if f.rule_ref == "setup.files_present"]


def _without_object_cnt(project: TxtInOutProject, slot: str | None) -> TxtInOutProject:
    """``project`` with no parsed object.cnt and file.cio slot 4 of 'simulation' set to ``slot``."""
    sections = list(project.file_cio.sections)
    files = list(sections[0].files)
    files[3] = slot
    sections[0] = sections[0].model_copy(update={"files": tuple(files)})
    file_cio = project.file_cio.model_copy(update={"sections": tuple(sections)})
    return project.model_copy(update={"file_cio": file_cio, "object_cnt": None})


def test_files_present_clean_project_no_findings(
    clean_setup_project: TxtInOutProject,
) -> None:
    assert _findings(clean_setup_project) == []


@pytest.mark.parametrize(
    ("slot", "file", "reason"),
    [
        (None, "object.cnt", "slot 4 of the 'simulation' line is null"),
        ("objs.cnt", "objs.cnt", "file.cio names 'objs.cnt', which is not in the project folder"),
    ],
    ids=["slot-null", "named-file-absent"],
)
def test_files_present_fires_when_swatplus_cannot_find_object_cnt(
    clean_setup_project: TxtInOutProject, slot: str | None, file: str, reason: str
) -> None:
    # object.cnt is the one control file ``TxtInOutProject.read`` tolerates
    # as absent; SWAT+ itself stops at startup without it.
    findings = _findings(_without_object_cnt(clean_setup_project, slot))
    assert len(findings) == 1
    finding = findings[0]
    assert finding.severity == "error"
    assert finding.location == file
    assert finding.evidence["file"] == file
    assert reason in finding.evidence["reason"]
    assert finding.message.startswith("SWAT+ will not find object.cnt")
    assert reason in finding.message
    assert "unparseable" not in finding.message
