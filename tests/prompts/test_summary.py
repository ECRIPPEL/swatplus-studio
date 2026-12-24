"""The project's summary the Studio gives its assistant (``swatplus_studio.assistant.summary``)."""

from __future__ import annotations

from pathlib import Path

import pytest

from swatplus_studio.assistant.summary import summarize_project
from swatplus_studio.parser.txtinout import TxtInOutProject


def test_project_summary_from_project_extracts_fields(minimal_project_path: Path) -> None:
    project = TxtInOutProject.read(minimal_project_path)
    s = summarize_project(project)
    assert s.sim_start_year == project.time_sim.yrc_start
    assert s.sim_end_year == project.time_sim.yrc_end
    assert s.warmup_years == project.print_prt.nyskip
    assert s.pet_method == project.codes_bsn.pet
    # The minimal fixture ships object.cnt, so count fields are populated.
    assert project.object_cnt is not None
    assert s.n_hrus == project.object_cnt.hru
    assert s.n_channels == project.object_cnt.cha
    assert s.n_aquifers == project.object_cnt.aqu
    assert s.n_subbasins == project.object_cnt.rtu
    assert s.basin_area_km2 == pytest.approx(project.object_cnt.tot_area / 100.0)


def test_project_summary_converts_tot_area_hectares_to_km2(minimal_project_path: Path) -> None:
    # object.cnt stores tot_area in hectares; the minimal fixture ships
    # 200.00 ha, which is 2.0 km2. Pinning the literal catches a
    # regression back to the raw hectare value (200.0).
    project = TxtInOutProject.read(minimal_project_path)
    assert project.object_cnt is not None
    assert project.object_cnt.tot_area == pytest.approx(200.0)
    s = summarize_project(project)
    assert s.basin_area_km2 == pytest.approx(2.0)


def test_project_summary_tolerates_missing_object_cnt(minimal_project_path: Path) -> None:
    project = TxtInOutProject.read(minimal_project_path)
    trimmed = project.model_copy(update={"object_cnt": None})
    s = summarize_project(trimmed)
    # Required fields still populated.
    assert s.sim_start_year == project.time_sim.yrc_start
    assert s.warmup_years == project.print_prt.nyskip
    assert s.pet_method == project.codes_bsn.pet
    # Counts degrade to None instead of raising.
    assert s.n_hrus is None
    assert s.n_channels is None
    assert s.n_aquifers is None
    assert s.n_subbasins is None
    assert s.basin_area_km2 is None
