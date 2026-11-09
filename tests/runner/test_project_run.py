"""Tests for running SWAT+ in a project's TxtInOut (the Run tab)."""

from __future__ import annotations

import datetime as dt
import shutil
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import swatplus_ai.api.server as server
from swatplus_ai.parser.inputs.print_prt import parse_print_prt
from swatplus_ai.parser.inputs.time_sim import parse_time_sim
from swatplus_ai.runner.project_run import (
    ProjectRun,
    find_executables,
    read_run_setup,
    remember_executable,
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


def test_executables_of_the_editor_the_project_and_the_last_choice(
    project: Path, tmp_path: Path
) -> None:
    editor = tmp_path / "SWATPlus" / "SWATPlusEditor/resources/app.asar.unpacked/static/swat_exe"
    editor.mkdir(parents=True)
    for name in ("rev61.0.1_64debug.exe", "rev61.0.1_64rel.exe", "rev60.5.7_64rel.exe"):
        (editor / name).write_bytes(b"")
    (project / "swatplus-61.0.2.61-ifx-win_amd64-Rel.exe").write_bytes(b"")
    (project / "gridgen_x64.exe").write_bytes(b"")  # not SWAT+
    found = find_executables(project, roots=[tmp_path / "SWATPlus"])
    assert [(e.path.name, e.revision) for e in found][:3] == [
        ("rev61.0.1_64rel.exe", "61.0.1"),
        ("rev61.0.1_64debug.exe", "61.0.1"),
        ("rev60.5.7_64rel.exe", "60.5.7"),
    ]
    assert found[3].label == "TxtInOut · swatplus-61.0.2.61-ifx-win_amd64-Rel.exe"
    assert found[3].revision == "61.0.2.61"
    assert len(found) == 4
    remember_executable(project, editor / "rev60.5.7_64rel.exe")
    again = find_executables(project, roots=[tmp_path / "SWATPlus"])
    assert again[0].label == "Chosen before · rev60.5.7_64rel.exe"
    assert len(again) == 4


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
    original = project / "swatplusai" / "run" / "original"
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


def test_a_run_follows_the_swat_console_and_reads_the_outputs(
    project: Path, tmp_path: Path
) -> None:
    exe = _fake_swat(tmp_path / "bin", [" SWAT+", *_DAYS, " Execution successfully completed "])
    run = ProjectRun()
    read: list[bool] = []
    assert run.start([str(exe)], project, after=lambda: read.append(True))
    _wait(run)
    status = run.status()
    assert status.state == "done", status
    assert (status.year, status.year_index, status.years, status.fraction) == (2001, 2, 2, 1.0)
    assert read == [True]
    assert any("Execution successfully completed" in line for line in status.log)
    assert (project / "swatplusai" / "run" / "swatplus_stdout.txt").is_file()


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
    missing.start([str(tmp_path / "nope.exe")], project)
    assert missing.status().state == "failed"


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
    assert client.get("/api/run").json()["executables"][0]["label"].startswith("Chosen before")
    bad = client.post("/api/run", json={**body, "executable": str(tmp_path / "nope.exe")})
    assert bad.status_code == 422
    late = client.post("/api/run", json={**body, "warmupYears": 5})
    assert late.status_code == 422
