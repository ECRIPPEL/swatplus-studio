"""Tests for rule ``setup.files_present``: every missing input file or data, in one finding."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from swatplus_ai.diagnostics import DiagnosticEngine, Finding
from swatplus_ai.parser.inputs.file_cio import CioSlot, FileCio
from swatplus_ai.parser.txtinout import TxtInOutProject

_RULE = "setup.files_present"


def _findings(project: TxtInOutProject, rule: str = _RULE) -> list[Finding]:
    engine = DiagnosticEngine.from_builtin_rules()
    return [f for f in engine.run(project, stage="setup") if f.rule_ref == rule]


def _without_object_cnt(project: TxtInOutProject, slot: str | None) -> TxtInOutProject:
    """``project`` with no parsed object.cnt and file.cio slot 4 of 'simulation' set to ``slot``."""
    sections = list(project.file_cio.sections)
    files = list(sections[0].files)
    files[3] = slot
    sections[0] = sections[0].model_copy(update={"files": tuple(files)})
    file_cio = project.file_cio.model_copy(update={"sections": tuple(sections)})
    return project.model_copy(update={"file_cio": file_cio, "object_cnt": None})


def _read_without(minimal_project: Path, tmp_path: Path, *names: str) -> TxtInOutProject:
    staging = tmp_path / "TxtInOut"
    shutil.copytree(minimal_project, staging)
    for name in names:
        (staging / name).unlink()
    return TxtInOutProject.read(staging)


def test_clean_project(clean_setup_project: TxtInOutProject) -> None:
    assert _findings(clean_setup_project) == []


@pytest.mark.parametrize(
    ("slot", "text"),
    [
        (None, "object.cnt (null in file.cio): SWAT+ stops at startup"),
        ("objs.cnt", "objs.cnt (not in the project folder): SWAT+ stops at startup"),
    ],
    ids=["slot-null", "named-file-absent"],
)
def test_without_object_cnt_swatplus_stops(
    clean_setup_project: TxtInOutProject, slot: str | None, text: str
) -> None:
    (f,) = _findings(_without_object_cnt(clean_setup_project, slot))
    assert f.severity == "error"
    assert f.message == f"Missing input files or data (1). Errors: {text}."


def test_a_complementary_file_is_a_warning(minimal_project: Path, tmp_path: Path) -> None:
    project = _read_without(minimal_project, tmp_path, "management.sch")
    assert [m.default for m in project.missing_inputs] == ["management.sch"]
    (f,) = _findings(project)
    assert f.severity == "warning"
    assert f.message == (
        "Missing input files or data (1). management.sch (not in the project folder): "
        "the HRUs run with no management schedule."
    )
    # The land uses' schedules are not reported once per land use as well.
    links = _findings(project, "setup.landuse_references")
    assert all(f.evidence["field"] != "mgt" for f in links)


def test_one_finding_with_errors_first(minimal_project: Path, tmp_path: Path) -> None:
    project = _read_without(minimal_project, tmp_path, "management.sch", "soils.sol", "time.sim")
    (f,) = _findings(project)
    assert f.severity == "error"
    assert f.evidence["count"] == 3
    assert f.message.startswith(
        "Missing input files or data (3). Errors: time.sim (not in the project folder): SWAT+ "
        "falls back to its default period, year 0, and simulates no real year; soils.sol"
    )
    assert "Warnings: management.sch" in f.message
    # The HRUs' soil names and the warm-up are not reported on top of it.
    assert all(f.evidence["field"] != "soil" for f in _findings(project, "hru.fk_consistency"))
    assert _findings(project, "setup.warmup_length") == []


def test_no_weather_generator_data(clean_setup_project: TxtInOutProject) -> None:
    project = clean_setup_project.model_copy(update={"weather_wgn": None})
    (f,) = _findings(project)
    assert f.severity == "warning"
    assert f.message == (
        "Missing input files or data (1). weather-wgn.cli (not in the project folder): no "
        "weather generator data; import your weather generator data in the SWAT+ Editor."
    )
    assert _findings(project, "setup.weather_links") == []


def test_stations_without_a_generator(clean_setup_project: TxtInOutProject) -> None:
    sta = clean_setup_project.weather_sta
    assert sta is not None
    rows = (sta.rows[0].model_copy(update={"wgn": None}), *sta.rows[1:])
    project = clean_setup_project.model_copy(
        update={"weather_sta": sta.model_copy(update={"rows": rows})}
    )
    (f,) = _findings(project)
    assert "weather generator: 1 weather station(s) name none (sta001)" in f.message


def test_no_observed_precipitation(clean_setup_project: TxtInOutProject) -> None:
    sta = clean_setup_project.weather_sta
    assert sta is not None
    rows = tuple(r.model_copy(update={"pcp": "sim"}) for r in sta.rows)
    project = clean_setup_project.model_copy(
        update={"weather_sta": sta.model_copy(update={"rows": rows})}
    )
    (f,) = _findings(project)
    assert f.severity == "warning"
    assert "observed precipitation: none, every weather station (2) generates it" in f.message


def test_objects_counted_without_their_file(
    clean_setup_project: TxtInOutProject, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = FileCio.file_for

    def file_for(self: FileCio, slot: CioSlot) -> str | None:
        return None if slot.default == "reservoir.con" else original(self, slot)

    monkeypatch.setattr(FileCio, "file_for", file_for)
    (f,) = _findings(clean_setup_project)
    assert f.severity == "error"
    assert (
        "reservoir.con (null in file.cio): object.cnt counts 1 res objects, but SWAT+ has no "
        "file to read them from" in f.message
    )
    # Counted objects are not "switched off" on purpose.
    assert _findings(clean_setup_project, "setup.objects_switched_off") == []
