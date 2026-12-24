"""Tests for rule ``setup.files_present``: every missing input file or data, in one finding."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from swatplus_studio.diagnostics import DiagnosticEngine, Finding
from swatplus_studio.parser.txtinout import TxtInOutProject

_RULE = "setup.files_present"


def _findings(project: TxtInOutProject, rule: str = _RULE) -> list[Finding]:
    engine = DiagnosticEngine.from_builtin_rules()
    return [f for f in engine.run(project, stage="setup") if f.rule_ref == rule]


def _with_slot(
    project: TxtInOutProject, section: str, index: int, value: str | None
) -> TxtInOutProject:
    """``project`` with slot ``index`` of file.cio line ``section`` set to ``value``."""
    sections = list(project.file_cio.sections)
    position = [s.name for s in sections].index(section)
    files = list(sections[position].files)
    files[index - 1] = value
    sections[position] = sections[position].model_copy(update={"files": tuple(files)})
    file_cio = project.file_cio.model_copy(update={"sections": tuple(sections)})
    return project.model_copy(update={"file_cio": file_cio})


def _stage(
    minimal_project: Path, tmp_path: Path, *deleted: str, nulls: tuple[str, ...] = ()
) -> Path:
    """A copy of the fixture without ``deleted`` and with ``nulls`` set to null in file.cio."""
    staging = tmp_path / "TxtInOut"
    shutil.copytree(minimal_project, staging)
    for name in deleted:
        (staging / name).unlink()
    if nulls:
        cio = staging / "file.cio"
        text = cio.read_text(encoding="utf-8")
        for name in nulls:
            text = text.replace(f" {name} ", " null ", 1).replace(f" {name}\n", " null\n", 1)
        cio.write_text(text, encoding="utf-8")
    return staging


def test_clean_project(clean_setup_project: TxtInOutProject) -> None:
    assert _findings(clean_setup_project) == []


def test_without_object_cnt_swatplus_stops(clean_setup_project: TxtInOutProject) -> None:
    project = _with_slot(clean_setup_project, "simulation", 4, None).model_copy(
        update={"object_cnt": None}
    )
    (f,) = _findings(project)
    assert f.severity == "error"
    assert f.message == (
        "Missing input files or data (1). Errors: object.cnt (null in file.cio): SWAT+ stops "
        "at startup."
    )


def test_a_file_named_in_file_cio_that_is_not_there_is_an_error(
    minimal_project: Path, tmp_path: Path
) -> None:
    # Case 2: even a complementary file (management.sch), and one SWAT+ Studio does not read.
    project = TxtInOutProject.read(_stage(minimal_project, tmp_path, "management.sch", "sweep.ops"))
    (f,) = _findings(project)
    assert f.severity == "error"
    assert (
        "management.sch (named in file.cio, not in the project folder): the HRUs run with no "
        "management schedule" in f.message
    )
    assert "sweep.ops (named in file.cio, not in the project folder)" in f.message
    # The land uses' schedules are not reported once per land use as well.
    links = _findings(project, "setup.landuse_references")
    assert all(f.evidence["field"] != "mgt" for f in links)


def test_a_complementary_file_switched_off_is_a_warning(
    minimal_project: Path, tmp_path: Path
) -> None:
    project = TxtInOutProject.read(_stage(minimal_project, tmp_path, nulls=("management.sch",)))
    (f,) = _findings(project)
    assert f.severity == "warning"
    assert f.message == (
        "Missing input files or data (1). management.sch (null in file.cio (lum line, slot 2)): "
        "the HRUs run with no management schedule."
    )


def test_one_finding_with_errors_first(minimal_project: Path, tmp_path: Path) -> None:
    staging = _stage(minimal_project, tmp_path, "soils.sol", nulls=("management.sch", "time.sim"))
    project = TxtInOutProject.read(staging)
    (f,) = _findings(project)
    assert f.severity == "error"
    assert f.evidence["count"] == 3
    assert f.message.startswith(
        "Missing input files or data (3). Errors: soils.sol (named in file.cio, not in the "
        "project folder): the HRUs have no soil; time.sim (null in file.cio"
    )
    assert "Warnings: management.sch" in f.message
    # The HRUs' soil names and the warm-up are not reported on top of it.
    assert all(f.evidence["field"] != "soil" for f in _findings(project, "hru.fk_consistency"))
    assert _findings(project, "setup.warmup_length") == []


def test_pet_from_files_without_pet_cli(clean_setup_project: TxtInOutProject) -> None:
    # Case 1: codes.bsn turns on an option whose file file.cio does not list.
    codes = clean_setup_project.codes_bsn.model_copy(update={"pet": 3})
    (f,) = _findings(clean_setup_project.model_copy(update={"codes_bsn": codes}))
    assert f.severity == "error"
    assert "codes.bsn pet = 3 reads the potential ET from files, but file.cio lists none" in (
        f.message
    )


def test_counted_objects_whose_files_are_switched_off(clean_setup_project: TxtInOutProject) -> None:
    # Case 4: object.cnt counts a reservoir, file.cio has its files null: a warning.
    project = _with_slot(clean_setup_project, "connect", 8, None)
    project = _with_slot(project, "reservoir", 2, None)
    (f,) = _findings(project)
    assert f.severity == "warning"
    assert (
        "reservoirs: object.cnt counts 1, but file.cio has null for reservoir.con, "
        "reservoir.res" in f.message
    )


def test_weather_generator_data(minimal_project: Path, tmp_path: Path) -> None:
    switched_off = TxtInOutProject.read(
        _stage(minimal_project, tmp_path / "a", nulls=("weather-wgn.cli",))
    )
    (f,) = _findings(switched_off)
    assert f.severity == "warning"
    assert (
        "weather-wgn.cli (null in file.cio): no weather generator data; import your weather "
        in (f.message)
    )
    named = TxtInOutProject.read(_stage(minimal_project, tmp_path / "b", "weather-wgn.cli"))
    (f,) = _findings(named)
    assert f.severity == "error"
    assert "weather-wgn.cli (named in file.cio, not in the project folder)" in f.message
    assert _findings(named, "setup.weather_links") == []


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


@pytest.mark.parametrize("name", ["pcp_path", "out_path"])
def test_path_lines_are_folders_not_files(clean_setup_project: TxtInOutProject, name: str) -> None:
    sections = [s.name for s in clean_setup_project.file_cio.sections]
    if name not in sections:
        pytest.skip(f"the fixture's file.cio has no {name} line")
    project = _with_slot(clean_setup_project, name, 1, "some_folder/")
    assert _findings(project) == []


def test_a_named_file_nothing_switched_on_uses_is_a_warning(
    minimal_project: Path, tmp_path: Path
) -> None:
    # The fixture's codes.bsn computes PET (pet != 3), so pet.cli is not needed, and the
    # plant soft-calibration files are read only for calibration.
    staging = _stage(minimal_project, tmp_path, "plant_parms.sft")
    cio = staging / "file.cio"
    text = cio.read_text(encoding="utf-8")
    climate = next(line for line in text.splitlines() if line.startswith("climate"))
    tokens = climate.split()
    tokens[3] = "pet.cli"  # climate slot 3
    cio.write_text(text.replace(climate, " ".join(tokens)), encoding="utf-8")
    project = TxtInOutProject.read(staging)
    assert project.codes_bsn.pet != 3
    (f,) = _findings(project)
    assert f.severity == "warning"
    assert (
        "pet.cli (named in file.cio, not in the project folder): not needed as the project is "
        f"set up, it is read only with codes.bsn pet = 3 (pet = {project.codes_bsn.pet})"
        in f.message
    )
    assert (
        "plant_parms.sft (named in file.cio, not in the project folder): not needed as the "
        "project is set up, it is read only for calibration" in f.message
    )
