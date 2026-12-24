"""Tests for the name-link rules: ``setup.weather_links``, ``setup.landuse_references``,
``setup.mgt_decision_tables``, ``setup.unused_inputs`` and
``setup.reservoir_connections``."""

from __future__ import annotations

from pathlib import Path

import pytest

from swatplus_studio.diagnostics import DiagnosticEngine, Finding
from swatplus_studio.parser.txtinout import TxtInOutProject


def _findings(project: TxtInOutProject, rule: str) -> list[Finding]:
    engine = DiagnosticEngine.from_builtin_rules()
    return [f for f in engine.run(project, stage="setup") if f.rule_ref == rule]


@pytest.mark.parametrize(
    "rule",
    [
        "setup.weather_links",
        "setup.landuse_references",
        "setup.mgt_decision_tables",
        "setup.unused_inputs",
        "setup.reservoir_connections",
    ],
)
def test_clean_project_is_silent(clean_setup_project: TxtInOutProject, rule: str) -> None:
    assert _findings(clean_setup_project, rule) == []


# --- setup.weather_links -----------------------------------------------------------------


def test_an_object_on_a_station_that_does_not_exist(clean_setup_project: TxtInOutProject) -> None:
    assert clean_setup_project.hru_con is not None
    rows = clean_setup_project.hru_con.rows
    con = clean_setup_project.hru_con.model_copy(
        update={"rows": (rows[0].model_copy(update={"wst": "sta999"}), *rows[1:])}
    )
    (f,) = _findings(clean_setup_project.model_copy(update={"hru_con": con}), "setup.weather_links")
    assert (f.severity, f.location) == ("error", "hru.con")
    assert f.evidence["stations"] == ["sta999"]
    assert "1 object(s) of hru.con name a weather station that weather-sta.cli does not have" in (
        f.message
    )


def test_a_station_on_a_generator_that_does_not_exist(clean_setup_project: TxtInOutProject) -> None:
    sta = clean_setup_project.weather_sta
    assert sta is not None
    rows = (sta.rows[0].model_copy(update={"wgn": "wgn999"}), *sta.rows[1:])
    project = clean_setup_project.model_copy(
        update={"weather_sta": sta.model_copy(update={"rows": rows})}
    )
    (f,) = _findings(project, "setup.weather_links")
    assert f.location == "weather-sta.cli"
    assert "weather-wgn.cli does not have (wgn999): sta001" in f.message
    assert "diagnostics.out" in f.message


# --- setup.landuse_references ------------------------------------------------------------


def test_a_land_use_on_a_schedule_that_does_not_exist(clean_setup_project: TxtInOutProject) -> None:
    lum = clean_setup_project.landuse_lum
    rows = tuple(
        r.model_copy(update={"mgt": "no_such_sched"}) if r.name == "corn_lum" else r
        for r in lum.rows
    )
    project = clean_setup_project.model_copy(
        update={"landuse_lum": lum.model_copy(update={"rows": rows})}
    )
    (f,) = _findings(project, "setup.landuse_references")
    assert (f.evidence["field"], f.evidence["target"]) == ("mgt", "management.sch")
    assert "management schedule (mgt) that management.sch does not have" in f.message
    assert "corn_lum -> no_such_sched" in f.message
    assert "run with no management schedule" in f.message


def test_unused_land_uses_are_not_checked(clean_setup_project: TxtInOutProject) -> None:
    lum = clean_setup_project.landuse_lum
    spare = lum.rows[0].model_copy(update={"name": "spare_lum", "cn2": "no_such_cn"})
    project = clean_setup_project.model_copy(
        update={"landuse_lum": lum.model_copy(update={"rows": (*lum.rows, spare)})}
    )
    assert _findings(project, "setup.landuse_references") == []


# --- setup.mgt_decision_tables -----------------------------------------------------------


def test_an_automatic_operation_on_a_missing_table(clean_setup_project: TxtInOutProject) -> None:
    mgt = clean_setup_project.management_sch
    schedules = tuple(
        s.model_copy(
            update={"autos": tuple(a.model_copy(update={"op_typ": "no_table"}) for a in s.autos)}
        )
        for s in mgt.schedules
    )
    project = clean_setup_project.model_copy(
        update={"management_sch": mgt.model_copy(update={"schedules": schedules})}
    )
    (f,) = _findings(project, "setup.mgt_decision_tables")
    assert f.severity == "error"
    assert "no_table (in corn_rot)" in f.message
    assert "never run" in f.message
    (f,) = _findings(project.model_copy(update={"lum_dtl": None}), "setup.mgt_decision_tables")
    assert "lum.dtl (not read: file.cio has none)" in f.message


# --- setup.unused_inputs ----------------------------------------------------------------


def _with_slot(
    project: TxtInOutProject, section: str, index: int, value: str | None
) -> TxtInOutProject:
    sections = list(project.file_cio.sections)
    position = [s.name for s in sections].index(section)
    files = list(sections[position].files)
    files[index - 1] = value
    sections[position] = sections[position].model_copy(update={"files": tuple(files)})
    return project.model_copy(
        update={"file_cio": project.file_cio.model_copy(update={"sections": tuple(sections)})}
    )


def test_files_in_the_folder_that_swatplus_will_not_use(
    clean_setup_project: TxtInOutProject,
) -> None:
    # Switched off as the SWAT+ Editor does it: null in file.cio and a count of 0.
    assert clean_setup_project.object_cnt is not None
    cnt = clean_setup_project.object_cnt.model_copy(update={"res": 0})
    project = _with_slot(clean_setup_project, "connect", 8, None).model_copy(
        update={"object_cnt": cnt}
    )
    project = _with_slot(project, "reservoir", 3, None)
    (f,) = _findings(project, "setup.unused_inputs")
    assert (f.severity, f.location) == ("info", "file.cio")
    assert f.message == (
        "2 input file(s) in the project folder that SWAT+ will not use: reservoir.con (null in "
        "file.cio; 1 object(s), 1 connection(s) of other objects lead to them), hydrology.res "
        "(null in file.cio). If any should be used, switch it on in the SWAT+ Editor."
    )


def test_counted_objects_are_left_to_the_missing_files(
    clean_setup_project: TxtInOutProject,
) -> None:
    # object.cnt counts the reservoir: its file being off is setup.files_present's.
    project = _with_slot(clean_setup_project, "connect", 8, None)
    assert _findings(project, "setup.unused_inputs") == []


# --- setup.reservoir_connections ---------------------------------------------------------


def test_a_reservoir_no_channel_flows_into(clean_setup_project: TxtInOutProject) -> None:
    chandeg = clean_setup_project.chandeg_con
    assert chandeg is not None
    project = clean_setup_project.model_copy(
        update={"chandeg_con": chandeg.model_copy(update={"rows": chandeg.rows[:1]})}
    )
    (f,) = _findings(project, "setup.reservoir_connections")
    assert f.severity == "warning"
    assert f.message.startswith(
        "1 of the 1 reservoir(s) of reservoir.con are not connected: res001 (no channel flows "
        "into it)."
    )


def test_a_reservoir_without_a_channel_outlet(clean_setup_project: TxtInOutProject) -> None:
    res = clean_setup_project.reservoir_con
    assert res is not None
    rows = (res.rows[0].model_copy(update={"out_tot": 0, "connections": ()}),)
    project = clean_setup_project.model_copy(
        update={"reservoir_con": res.model_copy(update={"rows": rows})}
    )
    (f,) = _findings(project, "setup.reservoir_connections")
    assert "res001 (no channel as its outlet)" in f.message


def test_switched_off_reservoirs_are_checked_too(clean_setup_project: TxtInOutProject) -> None:
    # As in a project whose reservoirs were disconnected by hand and switched off.
    chandeg = clean_setup_project.chandeg_con
    assert chandeg is not None
    project = clean_setup_project.model_copy(
        update={
            "reservoir_con": None,
            "chandeg_con": chandeg.model_copy(update={"rows": chandeg.rows[:1]}),
        }
    )
    (f,) = _findings(project, "setup.reservoir_connections")
    assert "res001 (no channel flows into it)" in f.message


def test_salt_hru_ini_is_not_listed(clean_setup_project: TxtInOutProject, tmp_path: Path) -> None:
    # The SWAT+ Editor writes salt_hru.ini in every project, with its slot null.
    import shutil

    folder = tmp_path / "TxtInOut"
    shutil.copytree(clean_setup_project.folder, folder)
    (folder / "salt_hru.ini").write_text("salt_hru.ini: written by the Editor\n", encoding="utf-8")
    project = clean_setup_project.model_copy(update={"folder": folder})
    assert _findings(project, "setup.unused_inputs") == []
