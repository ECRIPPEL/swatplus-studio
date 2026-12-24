"""Tests for the management-log rules ``mgt.harvest_zero_yield`` and ``mgt.plant_already_growing``."""

from __future__ import annotations

from pathlib import Path

from swatplus_studio.diagnostics import DiagnosticEngine
from swatplus_studio.diagnostics.finding import Finding
from swatplus_studio.parser.inputs.harv_ops import HarvOps, HarvOpsRow
from swatplus_studio.parser.inputs.management_sch import (
    ManagementSch,
    ManagementSchedule,
    ScheduledOp,
)
from swatplus_studio.parser.inputs.plants_plt import PlantsPlt, PlantsPltRow
from swatplus_studio.parser.txtinout import TxtInOutProject

HEADER = " title\n header\n units\n"


def _harvest(hru: int, year: int, plant: str, biomass: float, yld: float) -> str:
    values = f"0.5 0.0 250.0 {biomass} 100.0 10.0 5.0 {yld} 0.0 0.0 0.0 0.0 0.0"
    return f"{hru} {year} 6 1 {plant} HARV/KILL {values}\n"


def _already_growing(hru: int, year: int, plant: str) -> str:
    return f"{hru} {year} 10 1 {plant} PLANT_ALREADY_GROWING 0.1 0.5 250.0 900.0 10.0 5.0 1.0 2.0 3.0\n"


def _project_with_log(
    project: TxtInOutProject, folder: Path, body: str, files_out: str | None
) -> TxtInOutProject:
    (folder / "mgt_out.txt").write_text(HEADER + body, encoding="utf-8")
    if files_out is not None:
        (folder / "files_out.out").write_text(" files_out.out\n" + files_out, encoding="utf-8")
    outputs = project.outputs.model_copy(update={"folder": folder})
    return project.model_copy(update={"outputs": outputs})


def _findings(project: TxtInOutProject, rule: str) -> list[Finding]:
    found = DiagnosticEngine.from_builtin_rules().run(project, stage="evaluation")
    return [f for f in found if f.rule_ref == rule]


def test_rules_do_nothing_without_a_log(
    clean_setup_project: TxtInOutProject, tmp_path: Path
) -> None:
    outputs = clean_setup_project.outputs.model_copy(update={"folder": tmp_path})
    project = clean_setup_project.model_copy(update={"outputs": outputs})
    assert _findings(project, "mgt.harvest_zero_yield") == []
    assert _findings(project, "mgt.plant_already_growing") == []


def test_zero_yield_harvests_are_split_by_cause(
    clean_setup_project: TxtInOutProject, tmp_path: Path
) -> None:
    body = (
        _harvest(1, 1980, "corn", 9000.0, 4000.0)
        + _harvest(2, 1980, "wwht", 5000.0, 0.0)
        + _harvest(3, 1981, "wwht", 0.0, 0.0)
        + _harvest(2, 1982, "wwht", 4000.0, 0.0)
        + _harvest(4, 1980, "barl", 0.0, 0.0)
    )
    project = _project_with_log(clean_setup_project, tmp_path, body, "MGT  mgt_out.txt\n")
    wheat, barley = _findings(project, "mgt.harvest_zero_yield")
    assert wheat.message == (
        "3 of wwht's 3 harvests removed nothing (2 HRUs, 1980-1982): 2 with biomass but no"
        " yield, which points to the harvest itself (harvest index, harvest type or timing);"
        " 1 with no plant biomass, so the plant had not grown before the harvest."
    )
    assert barley.message == (
        "1 of barl's 1 harvests removed nothing (1 HRUs, 1980): 1 with no plant biomass,"
        " so the plant had not grown before the harvest."
    )


def test_skipped_plantings_and_an_unlisted_log(
    clean_setup_project: TxtInOutProject, tmp_path: Path
) -> None:
    body = (
        _already_growing(5, 1980, "soyb")
        + _already_growing(5, 1981, "soyb")
        + _already_growing(6, 1981, "soyb")
    )
    project = _project_with_log(clean_setup_project, tmp_path, body, "BASIN_WB  basin_wb_aa.txt\n")
    (finding,) = _findings(project, "mgt.plant_already_growing")
    assert finding.message.startswith(
        "3 scheduled plantings of soyb were skipped (2 HRUs, 1980-1981) because the plant"
    )
    assert finding.message.endswith(
        "mgt_out.txt is not listed in files_out.out, so it may come from an earlier run."
    )


def test_a_grain_harvest_without_yield_names_its_inputs(
    clean_setup_project: TxtInOutProject, tmp_path: Path
) -> None:
    here = Path("test")
    hvkl = ScheduledOp(
        op_typ="hvkl", mon=9, day=30, hu_sch=0.0, op_data1="wwht", op_data2="grain", op_data3=0.0
    )
    schedule = ManagementSchedule(name="rot", numb_ops=1, numb_auto=0, ops=(hvkl,), autos=())
    project = clean_setup_project.model_copy(
        update={
            "management_sch": ManagementSch(source_path=here, title="", schedules=(schedule,)),
            "harv_ops": HarvOps(
                source_path=here,
                title="",
                rows=(
                    HarvOpsRow(
                        name="grain",
                        harv_typ="grain",
                        harv_idx=0.0,
                        harv_eff=0.95,
                        harv_bm_min=0.0,
                        description=None,
                    ),
                ),
            ),
            "plants_plt": PlantsPlt(
                source_path=here,
                title="",
                rows=(
                    PlantsPltRow(
                        name="wwht",
                        plnt_typ="cold_annual",
                        days_mat=160.0,
                        harv_idx=0.4,
                        lai_pot=4.0,
                        lai_min=0.0,
                    ),
                ),
            ),
        }
    )
    project = _project_with_log(project, tmp_path, _harvest(1, 1980, "wwht", 5000.0, 0.0), None)
    (finding,) = _findings(project, "mgt.harvest_zero_yield")
    assert (
        " Inputs: plants.plt has wwht as plnt_typ cold_annual, days_mat 160, harv_idx 0.4;"
        " it is harvested with grain (grain, harv_eff 0.95)."
    ) in finding.message
    assert finding.message.endswith(
        "so the plant most likely had not reached that point when it was harvested."
    )
