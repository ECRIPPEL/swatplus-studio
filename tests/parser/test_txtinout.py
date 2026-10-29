"""Tests for ``swatplus_ai.parser.txtinout`` — the whole-project orchestrator."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest

import swatplus_ai.telemetry as telemetry
from swatplus_ai.parser._base import ParseError
from swatplus_ai.parser.txtinout import TxtInOutProject


def _stage(tmp_path: Path, minimal_project: Path) -> Path:
    staging = tmp_path / "staging"
    shutil.copytree(minimal_project, staging)
    return staging


def _set_slot(folder: Path, section: str, index: int, value: str) -> None:
    """Rewrite slot ``index`` (1-based) of the ``section`` line of ``file.cio``."""
    cio = folder / "file.cio"
    lines = cio.read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(lines):
        tokens = line.split()
        if i > 0 and tokens and tokens[0] == section:
            tokens[index] = value
            lines[i] = "  ".join(tokens)
            break
    else:
        raise AssertionError(f"no {section!r} line in {cio}")
    cio.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_read_minimal(minimal_project: Path) -> None:
    p = TxtInOutProject.read(minimal_project)
    assert p.folder == minimal_project

    # Required files resolve to real parser models.
    assert p.time_sim.yrc_start > 0
    assert len(p.print_prt.objects) > 0
    assert p.codes_bsn.pet in {0, 1, 2, 3, 4}
    assert p.parameters_bsn.co2 > 0
    assert len(p.hru_data.rows) > 0
    assert len(p.topography_hyd.rows) > 0
    assert len(p.landuse_lum.rows) > 0
    assert len(p.plant_ini.communities) > 0
    assert len(p.soils_sol.soils) > 0
    assert len(p.management_sch.schedules) > 0
    assert len(p.weather_sta.rows) > 0
    assert len(p.weather_wgn.stations) > 0

    # Minimal fixture ships object.cnt; it should parse to a non-None model.
    assert p.object_cnt is not None
    assert p.object_cnt.obj > 0

    # Minimal fixture ships nutrients.sol; it should parse to a non-None model.
    assert p.nutrients_sol is not None
    assert len(p.nutrients_sol.rows) > 0

    # Minimal fixture ships the slice-4 parameter / operation / lookup DBs.
    assert p.fertilizer_frt is not None
    assert p.tillage_til is not None
    assert p.pesticide_pes is not None
    assert p.harv_ops is not None
    assert p.graze_ops is not None
    assert p.irr_ops is not None
    assert p.fire_ops is not None
    assert p.sweep_ops is not None
    assert p.chem_app_ops is not None
    assert p.cntable_lum is not None
    assert p.cons_practice_lum is not None
    assert p.ovn_table_lum is not None

    # Minimal fixture ships the slice-5 connectivity / topology files.
    assert p.hru_con is not None
    assert p.aquifer_con is not None
    assert p.chandeg_con is not None
    assert p.reservoir_con is not None
    assert p.rout_unit_con is not None
    assert p.ls_unit_def is not None
    assert p.ls_unit_ele is not None
    assert p.rout_unit_def is not None
    assert p.rout_unit_ele is not None
    assert p.rout_unit_rtu is not None
    assert p.aqu_catunit_ele is not None

    # Minimal fixture ships the slice-6 routing-body files.
    assert p.aquifer_aqu is not None
    assert p.initial_aqu is not None
    assert p.channel_lte_cha is not None
    assert p.hyd_sed_lte_cha is not None
    assert p.nutrients_cha is not None
    assert p.initial_cha is not None
    assert p.reservoir_res is not None
    assert p.hydrology_res is not None
    assert p.nutrients_res is not None
    assert p.sediment_res is not None
    assert p.initial_res is not None
    assert p.wetland_wet is not None
    assert p.hydrology_wet is not None

    # Minimal fixture ships the slice-7 HRU initial / chemistry files.
    assert p.soil_plant_ini is not None
    assert p.soil_plant_ini.by_name("soilplant1") is not None
    assert p.om_water_ini is not None
    assert p.om_water_ini.by_name("no_init") is not None

    # Minimal fixture ships the slice-8 calibration / change files.
    assert p.cal_parms_cal is not None
    assert len(p.cal_parms_cal.rows) > 0
    assert p.codes_sft is not None
    assert p.wb_parms_sft is not None
    assert len(p.wb_parms_sft.rows) > 0
    assert p.water_balance_sft is not None
    assert len(p.water_balance_sft.groups) > 0
    assert p.plant_gro_sft is not None
    assert p.plant_parms_sft is not None

    # Minimal fixture ships the slice-9 decision tables.
    assert p.lum_dtl is not None
    assert len(p.lum_dtl.tables) > 0
    assert p.res_rel_dtl is not None
    assert len(p.res_rel_dtl.tables) > 0

    # Minimal fixture ships pcp.cli but not the other four observed files.
    assert p.pcp_cli is not None
    assert len(p.pcp_cli.filenames) > 0
    assert p.tmp_cli is None
    assert p.slr_cli is None
    assert p.hmd_cli is None
    assert p.wnd_cli is None

    # Slice A outputs are wired and tolerant of missing files.
    assert p.outputs.folder == minimal_project
    assert p.outputs.basin_wb_aa is not None
    assert len(p.outputs.basin_wb_aa) == 1
    assert p.outputs.hru_wb_aa is not None
    assert p.outputs.channel_sd_aa is not None
    assert p.outputs.aquifer_aa is not None

    # Topology accessor reads already-parsed chandeg.con.
    outfalls = p.topology.outfall_channels()
    assert all(isinstance(n, str) for n in outfalls)

    # file.cio lists every input file the fixture ships, and every output parses.
    assert p.ignored_files == ()
    assert p.outputs.errors == ()


def test_read_uru(uru_project: Path) -> None:
    p = TxtInOutProject.read(uru_project)
    # URU is driven by real pcp + simulated (WGN) for everything else.
    assert p.pcp_cli is not None
    # Cross-file wiring sanity: hru-data.hru.lu_mgt must resolve in landuse.lum.
    for row in p.hru_data.rows:
        if row.lu_mgt is not None:
            assert p.landuse_lum.by_name(row.lu_mgt) is not None, (
                f"hru-data references landuse {row.lu_mgt!r} missing from landuse.lum"
            )
    # hru-data.hru.soil must resolve in soils.sol.
    for row in p.hru_data.rows:
        if row.soil is not None:
            assert p.soils_sol.by_name(row.soil) is not None

    # URU ships annual-average outputs; the namespace wires them all.
    assert p.outputs.basin_wb_aa is not None
    assert p.outputs.hru_wb_aa is not None and len(p.outputs.hru_wb_aa) > 10_000
    assert p.outputs.channel_sd_aa is not None
    assert p.outputs.aquifer_aa is not None
    assert p.outputs.reservoir_aa is not None
    assert p.outputs.wetland_aa is not None

    # URU has exactly one outfall channel (cha033).
    assert p.topology.outfall_channels() == ("cha033",)

    # URU's file.cio sets reservoir.con (connect slot 8) and reservoir.res /
    # hydrology.res (reservoir slots 2-3) to null although the files sit in
    # the folder: SWAT+ does not read them, so neither do we.
    assert p.reservoir_con is None
    assert p.reservoir_res is None
    assert p.hydrology_res is None
    assert p.ignored_files == ("reservoir.con", "reservoir.res", "hydrology.res")
    assert p.outputs.errors == ()


def test_read_missing_folder_raises(tmp_path: Path) -> None:
    missing = tmp_path / "does_not_exist"
    with pytest.raises(NotADirectoryError, match="TxtInOut folder not found"):
        TxtInOutProject.read(missing)


def test_read_missing_required_file_raises(tmp_path: Path, minimal_project: Path) -> None:
    # file.cio lists time.sim but the file is gone: fail loudly, naming the slot.
    staging = _stage(tmp_path, minimal_project)
    (staging / "time.sim").unlink()
    with pytest.raises(ParseError) as info:
        TxtInOutProject.read(staging)
    assert info.value.path == staging / "time.sim"
    assert "required input file not found (file.cio slot 1 of the 'simulation' line)" in str(
        info.value
    )


def test_read_null_required_slot_raises(tmp_path: Path, minimal_project: Path) -> None:
    # A required file switched off in file.cio is as fatal as a missing one,
    # even though time.sim is still on disk.
    staging = _stage(tmp_path, minimal_project)
    _set_slot(staging, "simulation", 1, "null")
    with pytest.raises(ParseError) as info:
        TxtInOutProject.read(staging)
    assert info.value.path == staging / "file.cio"
    assert info.value.line_no == 2
    assert "required input 'time.sim' is switched off" in str(info.value)


def test_read_missing_file_cio_raises(tmp_path: Path, minimal_project: Path) -> None:
    staging = _stage(tmp_path, minimal_project)
    (staging / "file.cio").unlink()
    with pytest.raises(ParseError, match=r"file\.cio not found"):
        TxtInOutProject.read(staging)


def test_null_slot_hides_existing_file(tmp_path: Path, minimal_project: Path) -> None:
    # reservoir.con stays on disk, but connect slot 8 is null: SWAT+ skips it.
    staging = _stage(tmp_path, minimal_project)
    _set_slot(staging, "connect", 8, "null")
    p = TxtInOutProject.read(staging)
    assert (staging / "reservoir.con").is_file()
    assert p.reservoir_con is None
    assert p.ignored_files == ("reservoir.con",)


def test_unlisted_file_on_disk_is_ignored(tmp_path: Path, minimal_project: Path) -> None:
    # A tmp.cli dropped into the folder is not read while climate slot 5 is null.
    staging = _stage(tmp_path, minimal_project)
    shutil.copy(staging / "pcp.cli", staging / "tmp.cli")
    p = TxtInOutProject.read(staging)
    assert p.tmp_cli is None
    assert p.ignored_files == ("tmp.cli",)


def test_renamed_slot_is_read_under_new_name(tmp_path: Path, minimal_project: Path) -> None:
    # A calibrator writes hydrology_cal.hyd and points file.cio at it; the
    # original hydrology.hyd is left behind and must not be the one parsed.
    staging = _stage(tmp_path, minimal_project)
    shutil.copy(staging / "hydrology.hyd", staging / "hydrology_cal.hyd")
    (staging / "hydrology.hyd").write_text("not a hydrology file\n", encoding="utf-8")
    _set_slot(staging, "hydrology", 1, "hydrology_cal.hyd")
    p = TxtInOutProject.read(staging)
    assert p.hydrology_hyd.source_path == staging / "hydrology_cal.hyd"
    assert len(p.hydrology_hyd.rows) > 0
    assert p.ignored_files == ("hydrology.hyd",)


def test_renamed_optional_slot_is_read_under_new_name(
    tmp_path: Path, minimal_project: Path
) -> None:
    staging = _stage(tmp_path, minimal_project)
    (staging / "pcp.cli").rename(staging / "pcp_obs.cli")
    _set_slot(staging, "climate", 4, "pcp_obs.cli")
    p = TxtInOutProject.read(staging)
    assert p.pcp_cli is not None
    assert p.pcp_cli.source_path.name == "pcp_obs.cli"
    assert p.ignored_files == ()


def test_file_cio_drift_is_kept(tmp_path: Path, minimal_project: Path) -> None:
    # file.cio is parsed inside the project's DriftRegistry, so a label that
    # disagrees with its position (SWAT+ reads line 3 as "basin" regardless)
    # reaches project.drifts.
    staging = _stage(tmp_path, minimal_project)
    cio = staging / "file.cio"
    lines = cio.read_text(encoding="utf-8").splitlines()
    lines[2] = lines[2].replace("basin", "bsn", 1)
    cio.write_text("\n".join(lines) + "\n", encoding="utf-8")
    p = TxtInOutProject.read(staging)
    cio_drifts = [d for d in p.drifts if d.file == "file.cio"]
    assert len(cio_drifts) == 1
    assert cio_drifts[0].column == "basin"
    assert cio_drifts[0].observed == "bsn"
    assert cio_drifts[0].category == "user_invalid"
    # The line is still read positionally.
    assert p.codes_bsn.source_path.name == "codes.bsn"


def test_truncated_output_does_not_abort_read(
    tmp_path: Path, minimal_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A run that aborted early leaves a 2-line output behind. The pre-run
    # setup check must still get a project; the broken output is None and
    # its error is reported on the namespace and in telemetry.
    staging = _stage(tmp_path, minimal_project)
    wb = staging / "basin_wb_aa.txt"
    wb.write_text("\n".join(wb.read_text(encoding="utf-8").splitlines()[:2]) + "\n")
    events: list[tuple[str, dict[str, Any]]] = []

    def _record(event_type: str, **fields: Any) -> None:
        events.append((event_type, fields))

    monkeypatch.setattr(telemetry, "emit", _record)

    p = TxtInOutProject.read(staging)

    assert p.outputs.basin_wb_aa is None
    assert p.outputs.hru_wb_aa is not None
    ((name, message),) = p.outputs.errors
    assert name == "basin_wb_aa.txt"
    assert "file has 2 line(s); expected at least 3" in message
    expected_event = {"filename": "basin_wb_aa.txt", "exception": "OutputParseError", "line": 0}
    assert ("parse_error", expected_event) in events
    assert len(p.hru_data.rows) > 0


def test_broken_input_still_raises(tmp_path: Path, minimal_project: Path) -> None:
    # Only output errors are tolerated; a malformed input aborts the read.
    staging = _stage(tmp_path, minimal_project)
    (staging / "codes.bsn").write_text("codes.bsn: broken\nnot a header\n", encoding="utf-8")
    with pytest.raises(ParseError, match=r"codes\.bsn"):
        TxtInOutProject.read(staging)


def test_read_absent_optional_weather_cli_is_ok(tmp_path: Path, minimal_project: Path) -> None:
    # Copy the minimal fixture and remove pcp.cli to simulate a WGN-only project.
    staging = tmp_path / "staging"
    shutil.copytree(minimal_project, staging)
    (staging / "pcp.cli").unlink()
    p = TxtInOutProject.read(staging)
    assert p.pcp_cli is None
    # Other required fields still load.
    assert len(p.weather_wgn.stations) > 0


def test_read_absent_object_cnt_is_ok(tmp_path: Path, minimal_project: Path) -> None:
    # object.cnt is a sanity-check inventory file; absence should not fail.
    staging = tmp_path / "staging"
    shutil.copytree(minimal_project, staging)
    (staging / "object.cnt").unlink()
    p = TxtInOutProject.read(staging)
    assert p.object_cnt is None
    # Required fields still load.
    assert p.time_sim.yrc_start > 0


def test_read_absent_nutrients_sol_is_ok(tmp_path: Path, minimal_project: Path) -> None:
    # nutrients.sol is a soil-nutrient reference database; absence should not fail.
    staging = tmp_path / "staging"
    shutil.copytree(minimal_project, staging)
    (staging / "nutrients.sol").unlink()
    p = TxtInOutProject.read(staging)
    assert p.nutrients_sol is None
    # Required fields still load.
    assert len(p.soils_sol.soils) > 0


def test_read_absent_slice5_topology_is_ok(tmp_path: Path, minimal_project: Path) -> None:
    # Projects may ship without connectivity files (e.g. pre-editor state).
    staging = tmp_path / "staging"
    shutil.copytree(minimal_project, staging)
    for name in (
        "hru.con",
        "aquifer.con",
        "chandeg.con",
        "reservoir.con",
        "rout_unit.con",
        "ls_unit.def",
        "ls_unit.ele",
        "rout_unit.def",
        "rout_unit.ele",
        "rout_unit.rtu",
        "aqu_catunit.ele",
    ):
        (staging / name).unlink()
    p = TxtInOutProject.read(staging)
    assert p.hru_con is None
    assert p.aquifer_con is None
    assert p.chandeg_con is None
    assert p.reservoir_con is None
    assert p.rout_unit_con is None
    assert p.ls_unit_def is None
    assert p.ls_unit_ele is None
    assert p.rout_unit_def is None
    assert p.rout_unit_ele is None
    assert p.rout_unit_rtu is None
    assert p.aqu_catunit_ele is None
    # Required fields still load.
    assert len(p.hru_data.rows) > 0


def test_read_absent_slice6_routing_bodies_is_ok(tmp_path: Path, minimal_project: Path) -> None:
    # HRU-only sketches or channels-only projects may ship without routing bodies.
    staging = tmp_path / "staging"
    shutil.copytree(minimal_project, staging)
    for name in (
        "aquifer.aqu",
        "initial.aqu",
        "channel-lte.cha",
        "hyd-sed-lte.cha",
        "nutrients.cha",
        "initial.cha",
        "reservoir.res",
        "hydrology.res",
        "nutrients.res",
        "sediment.res",
        "initial.res",
        "wetland.wet",
        "hydrology.wet",
    ):
        (staging / name).unlink()
    p = TxtInOutProject.read(staging)
    assert p.aquifer_aqu is None
    assert p.initial_aqu is None
    assert p.channel_lte_cha is None
    assert p.hyd_sed_lte_cha is None
    assert p.nutrients_cha is None
    assert p.initial_cha is None
    assert p.reservoir_res is None
    assert p.hydrology_res is None
    assert p.nutrients_res is None
    assert p.sediment_res is None
    assert p.initial_res is None
    assert p.wetland_wet is None
    assert p.hydrology_wet is None
    # Required fields still load.
    assert len(p.hru_data.rows) > 0


def test_read_absent_slice4_dbs_is_ok(tmp_path: Path, minimal_project: Path) -> None:
    # Trimmed-down projects often omit unreferenced parameter / operation / lookup DBs.
    staging = tmp_path / "staging"
    shutil.copytree(minimal_project, staging)
    for name in (
        "fertilizer.frt",
        "tillage.til",
        "pesticide.pes",
        "harv.ops",
        "graze.ops",
        "irr.ops",
        "fire.ops",
        "sweep.ops",
        "chem_app.ops",
        "cntable.lum",
        "cons_practice.lum",
        "ovn_table.lum",
    ):
        (staging / name).unlink()
    p = TxtInOutProject.read(staging)
    assert p.fertilizer_frt is None
    assert p.tillage_til is None
    assert p.pesticide_pes is None
    assert p.harv_ops is None
    assert p.graze_ops is None
    assert p.irr_ops is None
    assert p.fire_ops is None
    assert p.sweep_ops is None
    assert p.chem_app_ops is None
    assert p.cntable_lum is None
    assert p.cons_practice_lum is None
    assert p.ovn_table_lum is None
    # Required fields still load.
    assert len(p.hru_data.rows) > 0


def test_read_absent_slice7_hru_initial_is_ok(tmp_path: Path, minimal_project: Path) -> None:
    # Projects that don't use HRU soil/plant initial-condition sets or
    # organic-matter water states may ship without these files.
    staging = tmp_path / "staging"
    shutil.copytree(minimal_project, staging)
    (staging / "soil_plant.ini").unlink()
    (staging / "om_water.ini").unlink()
    p = TxtInOutProject.read(staging)
    assert p.soil_plant_ini is None
    assert p.om_water_ini is None
    # Required fields still load.
    assert len(p.hru_data.rows) > 0


def test_read_absent_slice8_calibration_is_ok(tmp_path: Path, minimal_project: Path) -> None:
    # Forward-sim-only projects may ship without any calibration files.
    staging = tmp_path / "staging"
    shutil.copytree(minimal_project, staging)
    for name in (
        "cal_parms.cal",
        "codes.sft",
        "wb_parms.sft",
        "water_balance.sft",
        "plant_gro.sft",
        "plant_parms.sft",
    ):
        (staging / name).unlink()
    p = TxtInOutProject.read(staging)
    assert p.cal_parms_cal is None
    assert p.codes_sft is None
    assert p.wb_parms_sft is None
    assert p.water_balance_sft is None
    assert p.plant_gro_sft is None
    assert p.plant_parms_sft is None
    # Required fields still load.
    assert len(p.hru_data.rows) > 0


def test_read_absent_slice9_dtls_is_ok(tmp_path: Path, minimal_project: Path) -> None:
    # Schedule-only projects and reservoir-free sketches may ship without
    # either decision-table file.
    staging = tmp_path / "staging"
    shutil.copytree(minimal_project, staging)
    (staging / "lum.dtl").unlink()
    (staging / "res_rel.dtl").unlink()
    p = TxtInOutProject.read(staging)
    assert p.lum_dtl is None
    assert p.res_rel_dtl is None
    # Required fields still load.
    assert len(p.hru_data.rows) > 0
