"""Tests for the project's status the assistant reads first (``swatplus_studio.assistant.project_status``)."""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import time
from pathlib import Path

import pytest

from swatplus_studio.assistant.project_status import (
    ProjectStatus,
    documentation_terms,
    project_status,
    render_status,
    swatplus_names,
)
from swatplus_studio.diagnostics.finding import Finding
from swatplus_studio.parser.txtinout import TxtInOutProject
from swatplus_studio.project_record import note_run, note_setup_check
from swatplus_studio.project_state import open_project_state, project_setup_check_file
from swatplus_studio.runner.model_options import read_model_options, write_model_options

MINIMAL = Path(__file__).parents[1] / "fixtures" / "txtinout_minimal"


def _finding(rule: str, severity: str, location: str | None = None) -> Finding:
    return Finding(
        id=f"{rule}#1", severity=severity, location=location, evidence={},  # type: ignore[arg-type]
        rule_ref=rule, message=f"{rule} says so",
    )  # fmt: skip


@pytest.fixture
def project(tmp_path: Path) -> Path:
    copy = Path(shutil.copytree(MINIMAL, tmp_path / "TxtInOut"))
    open_project_state(copy, version="9.9")
    return copy


def _checked(project: Path, when: dt.datetime | None = None) -> None:
    """A Setup Check saved as the screen saves it, with the model options it checked."""
    stamp = (when or dt.datetime.now()).isoformat(timespec="seconds")
    path = project_setup_check_file(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"state": "done", "findings": [], "checkedAt": stamp}))
    note_setup_check(project, [], model_options=read_model_options(project))


def test_a_project_never_checked_is_blocked(project: Path) -> None:
    status = project_status(project, (), ())
    assert len(status.blocking) == 1
    assert status.blocking[0].startswith("The Setup Check has not run on this project")


def test_a_checked_project_with_nothing_found_has_nothing_to_raise(project: Path) -> None:
    _checked(project)
    status = project_status(project, (), ())
    assert status == ProjectStatus()
    assert render_status(status).startswith("Nothing blocks the work on this project")


def test_errors_block_and_warnings_ask_for_attention(project: Path) -> None:
    _checked(project)
    setup = (
        _finding("setup.files_present", "error"),
        _finding("hru.can_max_uniform", "warning", "hydrology.hyd"),
    )
    outputs = (_finding("wb.surq_vs_cn", "warning"),)
    status = project_status(project, setup, outputs)
    (blocking,) = status.blocking
    assert "1 errors (setup.files_present)" in blocking and "may not run" in blocking
    assert status.attention == (
        "The Setup Check found 1 warnings (hru.can_max_uniform).",
        "The rules on the last run's outputs found 1 warnings (wb.surq_vs_cn).",
    )
    text = render_status(status)
    assert text.index("Blocking (raise these first") < text.index("Attention (raise only")


def test_input_files_changed_after_the_check_make_it_out_of_date(project: Path) -> None:
    # A fresh checkout (CI) dates every file now, after the check: date them before it.
    hour_ago = time.time() - 3600
    for path in project.iterdir():
        if path.is_file():
            os.utime(path, (hour_ago, hour_ago))
    _checked(project, dt.datetime.now() - dt.timedelta(minutes=10))
    later = time.time()
    os.utime(project / "time.sim", (later, later))  # the Run screen writes it: not counted
    assert project_status(project, (), ()).blocking == ()
    os.utime(project / "hydrology.hyd", (later, later))
    (blocking,) = project_status(project, (), ()).blocking
    assert blocking.startswith("1 input files changed after the last Setup Check (hydrology.hyd)")


def test_model_options_changed_after_the_check_make_it_out_of_date(project: Path) -> None:
    _checked(project)
    write_model_options(project, {"carbon": "2"})
    (blocking,) = project_status(project, (), ()).blocking
    assert blocking.startswith("The model options changed after the last Setup Check")
    assert "Soil carbon model" in blocking


def test_a_failed_run_and_another_revision_block(project: Path) -> None:
    _checked(project)
    note_run(
        project,
        {
            "status": "failed",
            "finished_at": "2026-11-23T17:16:21",
            "error": "soil file missing",
            "executable": "rev61.0.1_64rel.exe",
            "swatplus_revision": "61.0.1",
        },
    )
    record_path = project / "swatplus_studio_v1" / "project.json"
    record = json.loads(record_path.read_text(encoding="utf-8"))
    record["runs"][-1]["input_files_swatplus_revision"] = "62"
    record["runs"][-1]["same_revision_as_input_files"] = False
    record_path.write_text(json.dumps(record), encoding="utf-8")
    failed, revision = project_status(project, (), ()).blocking
    assert "failed" in failed and "soil file missing" in failed
    assert "SWAT+ 61.0.1 (rev61.0.1_64rel.exe)" in revision and "rev 62" in revision
    assert "latest SWAT+" in revision


def test_the_documentation_is_searched_for_swat_names_not_plain_words(project: Path) -> None:
    names = swatplus_names(TxtInOutProject.read(project))
    assert {"hydrology.hyd", "carbon"} <= names
    setup = (_finding("hru.can_max_uniform", "warning", "hydrology.hyd:row=3"),)
    record = {
        "calibrations": [
            {"id": "v1", "blocks": [{"results": {"ranges": [{"parameter": "alpha_bf"}]}}]}
        ]
    }
    terms = documentation_terms(
        "posso começar a calibração? o que muda no carbon?", setup, names | {"esco"}, record
    )
    assert terms == ["carbon", "hydrology.hyd", "alpha_bf"]
    assert documentation_terms("posso começar a calibração?", (), names) == []
