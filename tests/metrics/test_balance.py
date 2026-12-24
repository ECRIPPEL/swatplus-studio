"""Tests for the water, nutrient and carbon balance of the basin, a subbasin or an HRU.

The minimal fixture has two HRUs (``hru00001`` frse, ``hru00002`` corn)
in one routing unit of subbasin 0, with ``hru_wb_aa``, ``hru_nb_aa``,
``hru_ls_aa`` and ``aquifer_aa``; the carbon files are written by the
tests.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from swatplus_studio.metrics.balance import (
    CARBON,
    balance,
    balance_options,
    hru_subbasins,
    read_hru_carbon,
)
from swatplus_studio.parser.txtinout import TxtInOutProject

FIXTURE = Path(__file__).parents[1] / "fixtures" / "txtinout_minimal"
TITLE = " TestBasin SWAT+ 2026-01-16 MODULAR Rev 2026.61.0.2.61"


@pytest.fixture
def project_dir(tmp_path: Path) -> Path:
    return Path(shutil.copytree(FIXTURE, tmp_path / "TxtInOut"))


def _weighted(project: TxtInOutProject, output: str, column: str) -> float:
    table = getattr(project.outputs, output).set_index("unit")
    assert project.hru_con is not None
    areas = {r.id: r.area for r in project.hru_con.rows}
    total = sum(areas.values())
    return sum(float(table.at[u, column]) * a for u, a in areas.items()) / total


def _carbon_file(folder: Path, name: str, labels: str, values: list[list[float]]) -> None:
    lines = [TITLE, f"jday mon day yr unit gis_id name {labels}", "units"]
    for unit, row in enumerate(values, 1):
        numbers = " ".join(f"{v:.4f}" for v in row)
        lines.append(f"365 12 31 2001 {unit} {unit} hru{unit:05d} {numbers}")
    (folder / name).write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_hrus_belong_to_the_subbasin_of_their_routing_unit(project_dir: Path) -> None:
    project = TxtInOutProject.read(project_dir)
    assert hru_subbasins(project) == {1: 0, 2: 0}
    subbasins, hrus = balance_options(project)
    assert [(s.id, s.hrus) for s in subbasins] == [("0", 2)]
    assert [(h.id, h.land_use, h.subbasin) for h in hrus] == [
        ("hru00001", "frse", 0),
        ("hru00002", "corn", 0),
    ]


def test_the_basin_weights_its_hrus_by_area(project_dir: Path) -> None:
    project = TxtInOutProject.read(project_dir)
    result = balance(project, "basin", "basin")
    assert result.hrus == 2
    assert result.water["precip"] == pytest.approx(
        _weighted(project, "hru_wb_aa", "precip"), abs=1e-3
    )
    assert result.water["surface_runoff"] == pytest.approx(
        _weighted(project, "hru_wb_aa", "surq_gen"), abs=1e-3
    )
    assert result.nitrogen["leached_no3"] == pytest.approx(
        _weighted(project, "hru_ls_aa", "percn"), abs=1e-3
    )
    assert result.nitrogen["atmospheric_no3"] == pytest.approx(
        _weighted(project, "hru_nb_aa", "no3atmo"), abs=1e-3
    )
    assert {name for name, _ in result.land_uses} == {"frse", "corn"}
    assert sum(share for _, share in result.land_uses) == pytest.approx(100)


def test_aquifer_terms_are_fluxes_over_the_land_area(project_dir: Path) -> None:
    project = TxtInOutProject.read(project_dir)
    result = balance(project, "subbasin", "0")
    assert result.aquifer is not None
    aquifer = project.outputs.aquifer_aa
    assert project.aquifer_con is not None and project.hru_con is not None
    sub = project.topology.graph().subbasins[0]
    ids = [sub.floodplain_aquifer, *sub.upland_aquifers]
    areas = {r.id: r.area for r in project.aquifer_con.rows}
    land = sum(r.area for r in project.hru_con.rows)
    table = aquifer.set_index("unit")
    expected = sum(float(table.at[a, "flo"]) * areas[a] for a in ids) / land
    assert result.aquifer["return_flow"] == pytest.approx(expected, abs=1e-3)


def test_an_hru_has_no_aquifer_terms(project_dir: Path) -> None:
    project = TxtInOutProject.read(project_dir)
    result = balance(project, "hru", "hru00002")
    assert result.aquifer is None
    assert result.land_uses == (("corn", 100.0),)
    table = project.outputs.hru_wb_aa.set_index("unit")
    assert result.water["et"] == pytest.approx(float(table.at[2, "et"]), abs=1e-3)
    assert any("aquifers of its subbasin" in note for note in result.notes)


def test_unknown_subbasins_and_hrus_raise(project_dir: Path) -> None:
    project = TxtInOutProject.read(project_dir)
    with pytest.raises(KeyError, match="subbasin 9"):
        balance(project, "subbasin", "9")
    with pytest.raises(KeyError, match="hru00099"):
        balance(project, "hru", "hru00099")


def test_without_carbon_files_the_carbon_terms_are_none(project_dir: Path) -> None:
    result = balance(TxtInOutProject.read(project_dir), "basin", "basin")
    assert set(result.carbon) == set(CARBON)
    assert all(value is None for value in result.carbon.values())
    assert result.carbon_model == 0


def test_rev61_carbon_rows_are_read_in_type_order(project_dir: Path) -> None:
    # Rev 61 headers: 5 labels for the 6 plant members, 4 for the 6 residue members.
    _carbon_file(
        project_dir,
        "hru_plcarb_aa.txt",
        "npp_c harv_c drop_c grazeat_c emit_c",
        [[100, 10, 0, 40, 5, 0], [300, 30, 0, 60, 0, 1]],
    )
    _carbon_file(
        project_dir,
        "hru_rescarb_aa.txt",
        "plant_c rsd_decay_c harv_stov_c emit_c",
        [[40, 0, 30, 0, 0, 0], [60, 0, 50, 0, 2, 0]],
    )
    tables = read_hru_carbon(project_dir)
    assert list(tables["plcarb"].columns)[1:] == [
        "npp_c", "harv_abgr_c", "harv_root_c", "drop_c", "grazeat_c", "emit_c"
    ]  # fmt: skip
    project = TxtInOutProject.read(project_dir)
    hru = balance(project, "hru", "hru00002")
    assert hru.carbon["npp"] == 300
    assert hru.carbon["leaf_drop"] == 60
    assert hru.carbon["residue_harvest"] == 2
    assert hru.carbon["sediment"] is None  # no soil carbon file


def test_carbon_rows_matching_their_labels_are_read_by_label(project_dir: Path) -> None:
    labels = (
        "sed_c surq_c surq_doc surq_dic latq_c latq_doc latq_dic perc_c perc_doc perc_dic "
        "res_decay man_app_c man_graze_c rsp_c emit_c"
    )
    _carbon_file(
        project_dir, "hru_soilcarb_aa.txt", labels, [[1.0] * 15, [float(i) for i in range(15)]]
    )
    tables = read_hru_carbon(project_dir)
    assert "rsd_decay_c" in tables["soilcarb"].columns  # the rev 61 label res_decay, aliased
    hru = balance(TxtInOutProject.read(project_dir), "hru", "hru00002")
    assert hru.carbon["residue_to_soil"] == 10
    assert hru.carbon["soil_respiration"] == 13


def test_carbon_files_of_another_width_are_left_out(project_dir: Path) -> None:
    _carbon_file(project_dir, "hru_scf_aa.txt", "meta_micr str_micr", [[1, 2, 3], [4, 5, 6]])
    assert "scf" not in read_hru_carbon(project_dir)


def test_swatplus_62_merged_carbon_file_is_read_by_label(project_dir: Path) -> None:
    labels = (
        "sed_c surq_c latq_c perc_c res_decay man_app_c man_graze_c rsp_c soil_emit_c "
        "plant_surf_c plant_root_c rsd_surfdecay_c rsd_rootdecay_c harv_stov_c rsd_emit_c "
        "npp_c harv_abgr_c harv_root_c drop_c grazeat_c plant_emit_c"
    )
    values = [[float(i) for i in range(21)], [float(i + 100) for i in range(21)]]
    _carbon_file(project_dir, "hru_carb_gl_aa.txt", labels, values)
    # A 61 file next to it loses to the 62 one for the terms both have.
    _carbon_file(
        project_dir, "hru_plcarb_aa.txt", "npp_c harv_c drop_c grazeat_c emit_c", [[9] * 6, [9] * 6]
    )
    hru = balance(TxtInOutProject.read(project_dir), "hru", "hru00002")
    assert hru.carbon["sediment"] == 100
    assert hru.carbon["surface_dissolved"] == 101
    assert hru.carbon["residue_to_soil"] == 104  # res_decay
    assert hru.carbon["manure_grazing"] == 106  # man_graze_c
    assert hru.carbon["npp"] == 115
    assert hru.carbon["plant_burn"] == 120  # plant_emit_c
    assert hru.carbon["surface_doc"] is None  # 62 writes no DOC / DIC split
