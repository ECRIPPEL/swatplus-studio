"""Tests for the project's record (``swatplus_studio.project_record``)."""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest

from swatplus_studio.diagnostics.finding import Finding
from swatplus_studio.project_record import (
    note_analysis,
    note_opening,
    note_run,
    note_setup_check,
    read_input_files,
    render_for_assistant,
    same_revision,
)
from swatplus_studio.project_state import open_project_state

ROBIT_CIO = "file.cio: written by SWAT+ editor v4.0.1 on 2026-11-23 16:55 for SWAT+ rev. 62\n"


@pytest.fixture
def project(tmp_path: Path) -> Path:
    txtinout = tmp_path / "Robit"
    txtinout.mkdir()
    (txtinout / "file.cio").write_text(ROBIT_CIO + "simulation  time.sim\n", encoding="utf-8")
    open_project_state(txtinout, version="9.9")
    return txtinout


def _record(project: Path) -> dict:
    return json.loads((project / "swatplus_studio_v1" / "project.json").read_text(encoding="utf-8"))


def _finding(severity: str) -> Finding:
    return Finding(
        id=f"r:{severity}",
        severity=severity,
        location=None,
        evidence={},  # type: ignore[arg-type]
        rule_ref="r",
        message="m",
    )


def test_the_input_files_say_who_wrote_them_and_for_which_revision(tmp_path: Path) -> None:
    cio = tmp_path / "file.cio"
    cio.write_text(ROBIT_CIO, encoding="utf-8")
    assert read_input_files(tmp_path) == {
        "written_by": "SWAT+ Editor v4.0.1",
        "written_on": "2026-11-23 16:55",
        "swatplus_revision": "62",
    }
    cio.write_text(
        "file.cio: written by SWAT+ editor v3.1.4 on 2026-03-18 10:50 for SWAT+ rev.61.0.2\n"
    )
    assert read_input_files(tmp_path)["swatplus_revision"] == "61.0.2"
    cio.write_text("file.cio: written by SWAT+ editor v2.0.4 on 2022-04-29 19:17\n")
    assert "swatplus_revision" not in read_input_files(tmp_path)
    assert read_input_files(tmp_path / "nowhere") == {}


@pytest.mark.parametrize(
    ("files", "run", "same"),
    [
        ("62", "61.0.1", False),
        ("62", "62.0.1", True),
        ("61.0.2", "61.0.2.61", True),
        ("61.0.2", "61.0.1", False),
        (None, "61.0.1", None),
        ("62", None, None),
    ],
)
def test_revisions_compare_as_far_as_both_go(
    files: str | None, run: str | None, same: bool | None
) -> None:
    assert same_revision(files, run) is same


def test_every_run_is_kept_with_its_revision_against_the_files(project: Path) -> None:
    note_opening(project)
    assert _record(project)["input_files"]["swatplus_revision"] == "62"
    for state in ("done", "failed"):
        note_run(
            project,
            {"status": state, "executable": "rev61.0.1_64rel.exe", "swatplus_revision": "61.0.1"},
        )
    runs = _record(project)["runs"]
    assert [r["status"] for r in runs] == ["done", "failed"]
    assert runs[0]["input_files_swatplus_revision"] == "62"
    assert runs[0]["same_revision_as_input_files"] is False
    assert _record(project)["name"] == "Robit", "the rest of the record stays"


def test_a_calibration_keeps_each_block_and_an_analysis_is_updated_in_place(
    project: Path,
) -> None:
    entry = {"id": "v1", "folder": "runs/calibration/v1", "swatplus_revision": "62.0.1"}
    note_analysis(project, "calibrations", entry, block={"block": "iteration1/morris"})
    note_analysis(project, "calibrations", entry, block={"block": "iteration1/runs"})
    (calibration,) = _record(project)["calibrations"]
    assert [b["block"] for b in calibration["blocks"]] == ["iteration1/morris", "iteration1/runs"]
    assert calibration["same_revision_as_input_files"] is True
    note_analysis(project, "sensitivity_analyses", {"id": "v1", "status": "running"})
    note_analysis(project, "sensitivity_analyses", {"id": "v1", "status": "done"})
    assert [a["status"] for a in _record(project)["sensitivity_analyses"]] == ["done"]


def test_the_setup_check_is_kept_as_counts(project: Path) -> None:
    note_setup_check(project, [_finding("warning"), _finding("warning"), _finding("info")])
    check = _record(project)["setup_check"]
    assert (check["errors"], check["warnings"], check["notes"]) == (0, 2, 1)


def test_the_assistant_reads_no_folder_and_the_latest_runs(project: Path) -> None:
    note_opening(project)
    for i in range(7):
        note_run(project, {"status": "done", "finished_at": f"run {i}"})
    view = json.loads(render_for_assistant(project, latest=5) or "{}")
    assert str(project) not in json.dumps(view)
    assert view["versions"]["input_files_for_swatplus_revision"] == "62"
    assert [r["finished_at"] for r in view["runs"]] == [f"run {i}" for i in range(2, 7)]
    assert view["runs_before_these"] == 2
    assert render_for_assistant(project.parent / "never_opened") is None


def test_writers_in_several_threads_lose_nothing(project: Path) -> None:
    threads = [
        threading.Thread(target=note_run, args=(project, {"status": "done", "n": i}))
        for i in range(20)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(r["n"] for r in _record(project)["runs"]) == list(range(20))


def test_nothing_is_kept_in_a_project_swatplus_studio_did_not_open(tmp_path: Path) -> None:
    # Opening creates swatplus_studio_v1/; keeping never does (a test opening a
    # committed fixture must not leave a record in it either).
    txtinout = tmp_path / "Never"
    txtinout.mkdir()
    (txtinout / "file.cio").write_text(ROBIT_CIO, encoding="utf-8")
    note_opening(txtinout)
    note_setup_check(txtinout, [_finding("warning")])
    note_run(txtinout, {"status": "done"})
    note_analysis(txtinout, "calibrations", {"id": "v1"}, block={"block": "b"})
    assert not (txtinout / "swatplus_studio_v1").exists()


def test_the_assistant_reads_the_top_of_each_ranking(project: Path) -> None:
    ranking = [{"parameter": f"p{i}", "mu_star": 10 - i} for i in range(8)]
    results = {"responses": [{"response": "Gauge G1: flow", "ranking": ranking}]}
    note_analysis(project, "sensitivity_analyses", {"id": "v1", "results": results})
    view = json.loads(render_for_assistant(project) or "{}")
    (response,) = view["sensitivity_analyses"][0]["results"]["responses"]
    assert [r["parameter"] for r in response["ranking"]] == ["p0", "p1", "p2", "p3", "p4"]
    assert response["parameters_after_these"] == 3
    kept = _record(project)["sensitivity_analyses"][0]["results"]["responses"][0]["ranking"]
    assert len(kept) == 8, "the record itself keeps the whole ranking"
