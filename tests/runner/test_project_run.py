"""Tests for running SWAT+ in a project's TxtInOut (the Run tab)."""

from __future__ import annotations

import datetime as dt
import json
import shutil
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import swatplus_studio.api.run_routes as run_routes
import swatplus_studio.api.server as server
from swatplus_studio.api.run_keep import keep_options
from swatplus_studio.parser.inputs.print_prt import parse_print_prt
from swatplus_studio.parser.inputs.time_sim import parse_time_sim
from swatplus_studio.parser.txtinout import TxtInOutProject
from swatplus_studio.project_state import user_state_dir
from swatplus_studio.runner import project_run
from swatplus_studio.runner.keep import KEEPABLE
from swatplus_studio.runner.project_run import (
    ProjectRun,
    editor_executables_folder,
    find_executables,
    read_run_setup,
    remember_executable,
    remembered_executable,
    write_run_setup,
)

FIXTURE = Path(__file__).parents[1] / "fixtures" / "txtinout_minimal"

_DAYS = [
    "  Original Simulation            1   1  2000 Yr    1 of    2 Time  12: 2:38",
    "  Original Simulation           12  31  2000 Yr    1 of    2 Time  12: 2:39",
    "  Original Simulation           12  31  2001 Yr    2 of    2 Time  12: 2:40",
]


def _fake_swat(folder: Path, lines: list[str], *, code: int = 0) -> Path:
    """A program that prints ``lines`` as SWAT+ prints its console, then exits with ``code``."""
    folder.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        exe = folder / "fake_swat.bat"
        body = "".join(f"echo {line}\n" for line in lines)
        exe.write_text(f"@echo off\n{body}exit /b {code}\n", encoding="utf-8")
    else:
        exe = folder / "fake_swat.sh"
        body = "".join(f"echo '{line}'\n" for line in lines)
        exe.write_text(f"#!/bin/sh\n{body}exit {code}\n", encoding="utf-8")
        exe.chmod(0o755)
    return exe


@pytest.fixture
def project(tmp_path: Path) -> Path:
    return Path(shutil.copytree(FIXTURE, tmp_path / "TxtInOut"))


def test_only_the_executable_the_user_chose_is_offered(project: Path, tmp_path: Path) -> None:
    # A SWAT+ executable lying in the project is never offered by itself.
    (project / "swatplus-61.0.2.61-ifx-win_amd64-Rel.exe").write_bytes(b"")
    assert find_executables(project) == ()
    chosen = tmp_path / "bin" / "rev61.0.1_64rel.exe"
    chosen.parent.mkdir()
    chosen.write_bytes(b"")
    remember_executable(project, chosen)
    (found,) = find_executables(project)
    assert (found.path, found.label, found.revision) == (chosen, "rev61.0.1_64rel.exe", "61.0.1")


def test_the_choice_is_kept_in_the_users_folder_not_the_project(
    project: Path, tmp_path: Path
) -> None:
    chosen = tmp_path / "rev61.0.1_64rel.exe"
    chosen.write_bytes(b"")
    remember_executable(project, chosen)
    assert not (project / "swatplus_studio_v1" / "run.json").exists()
    kept = json.loads((user_state_dir() / "executables.json").read_text(encoding="utf-8"))
    assert list(kept.values()) == [str(chosen)]


def test_a_choice_a_shared_project_carries_is_ignored(project: Path) -> None:
    # Versions up to 0.6.0 kept the choice in swatplus_studio_v1/run.json, inside the
    # project: a project from someone else could name any program there.
    planted = project / "swatplus-61.0.2.61-ifx-win_amd64-Rel.exe"
    planted.write_bytes(b"")
    state = project / "swatplus_studio_v1"
    state.mkdir(exist_ok=True)
    (state / "run.json").write_text(json.dumps({"executable": str(planted)}), encoding="utf-8")
    assert remembered_executable(project) is None
    assert find_executables(project) == ()


def test_the_browse_dialog_opens_in_the_editors_executables(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(project_run, "_editor_roots", lambda: [tmp_path / "none", tmp_path])
    assert editor_executables_folder() is None
    folder = tmp_path / "SWATPlusEditor/resources/app.asar.unpacked/static/swat_exe"
    folder.mkdir(parents=True)
    assert editor_executables_folder() == folder


def test_the_period_warm_up_and_prints_are_written_back(project: Path) -> None:
    setup = read_run_setup(project)
    assert (setup.start, setup.end, setup.warmup_years) == (
        dt.date(2000, 1, 1),
        dt.date(2001, 12, 31),
        1,
    )
    basin_nb = next(o for o in setup.outputs if o.name == "basin_nb")
    assert (basin_nb.daily, basin_nb.avann) == (True, True)
    rows = tuple(
        o.model_copy(update={"daily": True, "monthly": False}) if o.name == "basin_wb" else o
        for o in setup.outputs
    )
    chosen = setup.model_copy(
        update={
            "start": dt.date(2000, 3, 1),
            "end": dt.date(2001, 12, 31),
            "warmup_years": 0,
            "outputs": rows,
            "options": setup.options.model_copy(update={"csvout": True, "crop_yld": True}),
        }
    )
    write_run_setup(project, chosen)
    sim = parse_time_sim(project / "time.sim")
    assert (sim.day_start, sim.yrc_start, sim.day_end, sim.yrc_end) == (61, 2000, 0, 2001)
    prints = parse_print_prt(project / "print.prt")
    assert (prints.nyskip, prints.csvout, prints.crop_yld, prints.mgtout) == (0, True, True, True)
    wb = next(o for o in prints.objects if o.name == "basin_wb")
    assert (wb.daily, wb.monthly, wb.yearly, wb.avann) == (True, False, False, True)
    assert [o.name for o in prints.objects] == [o.name for o in setup.outputs]
    original = project / "swatplus_studio_v1" / "runs" / "simulation" / "original"
    assert "1          2000        365       2001" in (original / "time.sim").read_text()
    # The originals are kept from the first writing only.
    write_run_setup(project, setup)
    assert "1          2000        365       2001" in (original / "time.sim").read_text()
    with pytest.raises(ValueError, match="no year to print"):
        write_run_setup(project, setup.model_copy(update={"warmup_years": 2}))


def _wait(run: ProjectRun, seconds: float = 20.0) -> None:
    end = time.monotonic() + seconds
    while run.running() and time.monotonic() < end:
        time.sleep(0.05)


def test_a_run_can_be_stopped(project: Path, tmp_path: Path) -> None:
    # The Run screen's red Stop button: SWAT+ is ended, the run says stopped.
    slow = tmp_path / "slow_swat.py"
    slow.write_text(f"import time\nprint({_DAYS[0]!r}, flush=True)\ntime.sleep(60)\n")
    run = ProjectRun()
    ended: list[str] = []
    assert run.start([sys.executable, str(slow)], project, on_end=lambda s: ended.append(s.state))
    end = time.monotonic() + 20
    while run.status().year is None and time.monotonic() < end:
        time.sleep(0.05)
    assert run.status().state == "running" and run.status().year == 2000
    started = time.monotonic()
    run.stop()
    _wait(run, 15)
    assert run.status().state == "stopped"
    assert time.monotonic() - started < 10, "stopped at once, not when SWAT+ would have ended"
    assert ended == ["stopped"]


def test_a_run_follows_the_swat_console_and_reads_the_outputs(
    project: Path, tmp_path: Path
) -> None:
    console = [" SWAT+", " Revision 61.0.1", *_DAYS, " Execution successfully completed "]
    exe = _fake_swat(tmp_path / "bin", console)
    run = ProjectRun()
    read: list[bool] = []
    ended: list[str] = []
    assert run.start(
        [str(exe)], project, after=lambda: read.append(True), on_end=lambda s: ended.append(s.state)
    )
    _wait(run)
    status = run.status()
    assert status.state == "done", status
    assert status.swatplus_revision == "61.0.1", "the revision SWAT+ prints first"
    assert ended == ["done"], "told once, with the last status"
    assert (status.year, status.year_index, status.years, status.fraction) == (2001, 2, 2, 1.0)
    assert read == [True]
    assert any("Execution successfully completed" in line for line in status.log)
    assert (
        project / "swatplus_studio_v1" / "runs" / "simulation" / "swatplus_stdout.txt"
    ).is_file()


def test_a_run_that_stops_before_simulating_says_why(project: Path, tmp_path: Path) -> None:
    """An older SWAT+ stops while reading print.prt: its message, not only the exit code."""
    lines = [
        "                 SWAT+",
        "          Revision 61.0.2.61",
        "     Program reading . . . executing",
        " Error: The output object gwflow_wb       in the input file print.prt is not a valid object.",
        "       and cannot be processed",
    ]
    exe = _fake_swat(tmp_path / "bin", lines, code=128)
    run = ProjectRun()
    run.start([str(exe)], project)
    _wait(run)
    status = run.status()
    assert status.state == "failed"
    assert status.error is not None and "exit code 128" in status.error
    assert "gwflow_wb" in status.error and "not a valid object" in status.error


def test_a_failed_run_says_why(project: Path, tmp_path: Path) -> None:
    exe = _fake_swat(tmp_path / "bin", [_DAYS[0], " ERROR: soil file missing"], code=1)
    run = ProjectRun()
    run.start([str(exe)], project)
    _wait(run)
    status = run.status()
    assert status.state == "failed"
    assert status.error is not None and "exit code 1" in status.error
    assert "soil file missing" in status.error
    missing = ProjectRun()
    ended: list[str] = []
    missing.start([str(tmp_path / "nope.exe")], project, on_end=lambda s: ended.append(s.state))
    assert missing.status().state == "failed"
    assert ended == ["failed"], "a program that does not start is a run that ended too"


def test_the_run_through_the_api(project: Path, tmp_path: Path) -> None:
    client = TestClient(server.create_app(project))
    setup = client.get("/api/run").json()
    assert (setup["start"], setup["end"], setup["warmupYears"]) == ("2000-01-01", "2001-12-31", 1)
    assert setup["options"]["mgtout"] is True
    exe = _fake_swat(tmp_path / "bin", [*_DAYS, " Execution successfully completed "])
    body = {
        "executable": str(exe),
        "start": "2000-01-01",
        "end": "2001-12-31",
        "warmupYears": 1,
        "outputs": setup["outputs"],
        "options": {**setup["options"], "cropYld": True},
    }
    res = client.post("/api/run", json=body)
    assert res.status_code == 202, res.text
    end = time.monotonic() + 30
    while client.get("/api/run/status").json()["state"] in ("running", "reading"):
        assert time.monotonic() < end
        time.sleep(0.1)
    assert client.get("/api/run/status").json()["state"] == "done"
    assert parse_print_prt(project / "print.prt").crop_yld is True
    record = json.loads(
        (project / "swatplus_studio_v1" / "project.json").read_text(encoding="utf-8")
    )
    (kept,) = record["runs"]
    assert (kept["status"], kept["executable"]) == ("done", exe.name)
    assert kept["period"] == {"start": "2000-01-01", "end": "2001-12-31"}
    assert kept["warmup_years"] == 1
    assert "same_revision_as_input_files" in kept
    again = client.get("/api/run").json()
    assert again["executable"] == body["executable"], "the executable run is the one offered next"
    bad = client.post("/api/run", json={**body, "executable": str(tmp_path / "nope.exe")})
    assert bad.status_code == 422
    late = client.post("/api/run", json={**body, "warmupYears": 5})
    assert late.status_code == 422


def test_the_keep_column_is_kept_and_reaches_the_batches(project: Path) -> None:
    client = TestClient(server.create_app(project))
    setup = client.get("/api/run").json()
    basin = next(r for r in setup["outputs"] if r["name"] == "basin_wb")
    assert basin["keep"] == {"variables": "all", "objects": "all", "kept": True}, "All by default"
    assert set(setup["keepOptions"]) == {"basin_wb", "basin_nb"}, (
        "the printed rows SWAT+ Studio keeps"
    )
    options = setup["keepOptions"]["basin_wb"]
    assert {"precip", "et"} <= set(options["variables"]) and "name" not in options["variables"]
    assert options["objects"] == [], "one basin: nothing to choose"
    txtinout = TxtInOutProject.read(project)
    channels = keep_options(txtinout, txtinout.topology.graph())["channel_sd"]["objects"]
    assert channels and all(c.startswith("cha") for c in channels), "the project's channels"
    rows = [
        {**r, "avann": True, "keep": {"variables": ["precip", "et"], "objects": "all"}}
        if r["name"] == "basin_wb"
        else r
        for r in setup["outputs"]
    ]
    draft = {
        "start": setup["start"],
        "end": setup["end"],
        "warmupYears": setup["warmupYears"],
        "outputs": rows,
        "options": setup["options"],
    }
    assert client.post("/api/run/draft", json=draft).status_code == 200
    (
        project / "swatplus_studio_v1" / "app" / "settings" / "run_setup.json"
    ).unlink()  # no draft now
    again = client.get("/api/run").json()
    kept_row = next(r for r in again["outputs"] if r["name"] == "basin_wb")
    assert kept_row["keep"]["variables"] == ["precip", "et"], "read back without the draft"
    kept = {k.name: k for k in run_routes._kept_for_batches(project)}
    assert kept["basin_wb"].variables == ("precip", "et") and kept["basin_wb"].objects is None
    assert set(kept) <= set(KEEPABLE), "only the rows SWAT+ Studio can keep"
    off = [{**r, "keep": {"kept": False}} if r["name"] == "basin_wb" else r for r in rows]
    assert client.post("/api/run/draft", json={**draft, "outputs": off}).status_code == 200
    assert "basin_wb" not in {k.name for k in run_routes._kept_for_batches(project)}, "not kept"


def test_the_run_screen_is_kept_as_it_changes(project: Path, tmp_path: Path) -> None:
    client = TestClient(server.create_app(project))
    setup = client.get("/api/run").json()
    assert setup["draft"] is None and setup["executable"] is None
    time_sim = (project / "time.sim").read_bytes()
    exe = _fake_swat(tmp_path / "bin", [*_DAYS, " Execution successfully completed "])
    draft = {
        "executable": str(exe),
        "start": "2000-01-01",
        "end": "2000-12-31",
        "warmupYears": 0,
        "outputs": setup["outputs"],
        "options": setup["options"],
        "modelOptions": {"pet": "2"},
    }
    saved = client.post("/api/run/draft", json=draft)
    assert saved.status_code == 200, saved.text
    assert (project / "time.sim").read_bytes() == time_sim, "the project's files wait for the run"
    again = client.get("/api/run").json()
    assert again["end"] == "2001-12-31", "the project as it is"
    assert again["draft"]["end"] == "2000-12-31" and again["draft"]["warmupYears"] == 0
    assert again["draft"]["modelOptions"] == {"pet": "2"}
    assert "executable" not in again["draft"], "no program is kept in the project"
    assert again["executable"] == str(exe), "remembered in the user's folder, as Run does"
    kept = project / "swatplus_studio_v1" / "app" / "settings" / "run_setup.json"
    assert str(exe) not in kept.read_text(encoding="utf-8")
    assert client.post("/api/run/draft", json={**draft, "start": "nope"}).status_code == 422
    res = client.post("/api/run", json={**draft, "modelOptions": {}})
    assert res.status_code == 202, res.text
    assert not kept.exists(), "once SWAT+ runs, the project's files hold the choice"
    end = time.monotonic() + 30
    while client.get("/api/run/status").json()["state"] in ("running", "reading"):
        assert time.monotonic() < end
        time.sleep(0.1)
