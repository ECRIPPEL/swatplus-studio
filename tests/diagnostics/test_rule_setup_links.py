"""Tests for the name-link rules: ``setup.weather_links``, ``setup.landuse_references``,
``setup.mgt_decision_tables`` and ``setup.objects_switched_off``."""

from __future__ import annotations

import pytest

from swatplus_ai.diagnostics import DiagnosticEngine, Finding
from swatplus_ai.parser.inputs.file_cio import CioSlot, FileCio
from swatplus_ai.parser.txtinout import TxtInOutProject


def _findings(project: TxtInOutProject, rule: str) -> list[Finding]:
    engine = DiagnosticEngine.from_builtin_rules()
    return [f for f in engine.run(project, stage="setup") if f.rule_ref == rule]


@pytest.mark.parametrize(
    "rule",
    [
        "setup.weather_links",
        "setup.landuse_references",
        "setup.mgt_decision_tables",
        "setup.objects_switched_off",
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


# --- setup.objects_switched_off ----------------------------------------------------------


def test_a_con_file_that_file_cio_switches_off(
    clean_setup_project: TxtInOutProject, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = FileCio.file_for

    def file_for(self: FileCio, slot: CioSlot) -> str | None:
        return None if slot.default == "reservoir.con" else original(self, slot)

    monkeypatch.setattr(FileCio, "file_for", file_for)
    # Switched off as the SWAT+ Editor does it: null in file.cio and a count of 0
    # (with a count above 0, setup.files_present reports a missing file instead).
    assert clean_setup_project.object_cnt is not None
    cnt = clean_setup_project.object_cnt.model_copy(update={"res": 0})
    project = clean_setup_project.model_copy(update={"object_cnt": cnt})
    (f,) = _findings(project, "setup.objects_switched_off")
    assert (f.severity, f.location) == ("warning", "reservoir.con")
    assert "reservoir.con holds 1 object(s) that SWAT+ will not simulate" in f.message
    assert "file.cio has null in its slot" in f.message
