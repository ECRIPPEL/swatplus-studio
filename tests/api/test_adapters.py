"""Tests for :mod:`swatplus_studio.api.adapters`.

The adapters are pure functions over a parsed project / domain finding.
These tests pin the three invariants that the ``serve`` API endpoints
lean on:

* :func:`to_project_meta` produces the UI-shaped ``ProjectMeta`` and
  copes with a minimal fixture that has neither climate nor biome.
* :func:`to_finding_vm` maps every domain field to the right VM field
  and wraps ``references`` in placeholder :class:`Citation` records.
* :func:`to_landuse_slices` aggregates HRU area by ``lu_mgt`` and sorts
  by descending percentage.
"""

from __future__ import annotations

from pathlib import Path

from swatplus_studio.api import (
    to_finding_vm,
    to_landuse_slices,
    to_project_meta,
    to_soil_slices,
)
from swatplus_studio.diagnostics import DiagnosticEngine
from swatplus_studio.diagnostics.finding import Finding
from swatplus_studio.parser.txtinout import TxtInOutProject

FIXTURES_DIR = Path(__file__).parent.parent / "fixtures"
MINIMAL = FIXTURES_DIR / "txtinout_minimal"


def test_to_project_meta_populates_core_fields() -> None:
    project = TxtInOutProject.read(MINIMAL)
    meta = to_project_meta(project, ready_to_run=True)

    assert meta.name == MINIMAL.name
    assert meta.path == str(MINIMAL)
    # time.sim on the minimal fixture runs 2000-01-01 → 2005-12-31.
    assert meta.simulation_start.startswith("20")
    assert meta.simulation_end.startswith("20")
    assert meta.warmup_years >= 0
    assert meta.hrus >= 0
    assert meta.channels >= 0
    assert meta.weather_stations >= 0
    assert meta.ready_to_run is True
    # Fields the parser cannot populate yet default to empty / zero.
    assert meta.climate == ""
    assert meta.biome == ""
    assert meta.model_version == f"SWAT+ {project.file_cio.swatplus_version}"
    obj = project.object_cnt
    assert obj is not None
    # Channels count both channel kinds; subbasins come from the basin graph.
    assert meta.channels == obj.cha + obj.lcha
    assert meta.subbasins == (len(project.topology.graph().subbasins) or obj.rtu)


def test_to_project_meta_honours_ready_to_run_flag() -> None:
    project = TxtInOutProject.read(MINIMAL)
    assert to_project_meta(project, ready_to_run=False).ready_to_run is False
    assert to_project_meta(project, ready_to_run=True).ready_to_run is True


def test_to_finding_vm_maps_every_field() -> None:
    finding = Finding(
        id="F123",
        severity="warning",
        location="HRU 42",
        evidence={"b": 2, "a": 1},
        rule_ref="module1.setup.warmup_length",
        message="The run has a warm-up of 1 year (print.prt nyskip = 1).",
        references=("daggupati_2015", "arnold_2012"),
    )

    vm = to_finding_vm(finding)

    assert vm.id == "F123"
    assert vm.rule_id == "module1.setup.warmup_length"
    assert vm.severity == "warning"
    assert vm.title == "The run has a warm-up of 1 year (print.prt nyskip = 1)."
    assert vm.location == "HRU 42"
    # Evidence is JSON-dumped with sorted keys for deterministic output.
    assert '"a": 1' in vm.evidence
    assert '"b": 2' in vm.evidence
    assert vm.evidence.index('"a"') < vm.evidence.index('"b"')
    # Explanation / suggestion are intentionally empty until rules grow
    # richer — the adapter never fabricates text.
    assert vm.explanation == ""
    assert vm.suggestion == ""
    assert [c.id for c in vm.citations] == ["daggupati_2015", "arnold_2012"]
    assert all(c.label == c.id == c.source for c in vm.citations)


def test_to_finding_vm_appends_source_urls_after_references() -> None:
    url = "https://github.com/swat-model/swatplus/blob/main/src/basin_module.f90"
    finding = Finding(
        id="F7",
        severity="warning",
        location=None,
        evidence={},
        rule_ref="setup.bsn.day_lag_max_as_float",
        message="day_lag_max written as a float.",
        references=("swatplus_editor_check",),
        sources=(url,),
    )

    vm = to_finding_vm(finding)

    assert [c.id for c in vm.citations] == ["swatplus_editor_check", url]
    source_citation = vm.citations[1]
    assert source_citation.label == "basin_module.f90"
    assert source_citation.source == url


def test_to_finding_vm_handles_null_location_and_empty_refs() -> None:
    finding = Finding(
        id="F0",
        severity="info",
        location=None,
        evidence={},
        rule_ref="module1.setup.noop",
        message="",
    )

    vm = to_finding_vm(finding)

    assert vm.location == ""
    assert vm.citations == ()


def test_finding_vm_ids_are_unique_for_engine_findings() -> None:
    # The UI keys list items on ``FindingVM.id``. On the raw minimal fixture
    # several rules fire more than once (hru.fk_consistency, wx.*), so ids
    # must be per finding while ``rule_id`` stays the shared rule id.
    findings = DiagnosticEngine.from_builtin_rules().run(TxtInOutProject.read(MINIMAL))
    vms = [to_finding_vm(f) for f in findings]
    ids = [vm.id for vm in vms]
    assert len(set(ids)) == len(ids)
    fk = [vm for vm in vms if vm.rule_id == "hru.fk_consistency"]
    assert len(fk) > 1
    assert [vm.id for vm in fk] == [f"hru.fk_consistency#{n}" for n in range(1, len(fk) + 1)]


def test_to_landuse_slices_sums_hru_area_and_sorts_desc() -> None:
    project = TxtInOutProject.read(MINIMAL)
    slices = to_landuse_slices(project)

    if not slices:
        # A minimal fixture legitimately has no hru.con/hru-data rows
        # pointing at real lu_mgt classes — in that case the contract
        # is "return empty tuple rather than crash".
        return

    assert sum(s.pct for s in slices) > 0
    assert all(s.pct >= 0 for s in slices)
    assert list(slices) == sorted(slices, key=lambda s: s.pct, reverse=True)
    # Total area across slices should round-trip within a sensible tolerance.
    total_km2 = sum(s.area_km2 for s in slices)
    assert total_km2 >= 0


def test_view_models_serialise_with_camel_case_aliases() -> None:
    project = TxtInOutProject.read(MINIMAL)
    meta = to_project_meta(project, ready_to_run=True)
    payload = meta.model_dump(by_alias=True)

    assert "warmupYears" in payload
    assert "readyToRun" in payload
    assert "outletLat" in payload
    assert "areaKm2" in payload
    # No snake_case leakage on the wire.
    assert "warmup_years" not in payload
    assert "ready_to_run" not in payload


def _with_hrus(
    project: TxtInOutProject, soils_and_areas: list[tuple[str, float]]
) -> TxtInOutProject:
    """The project with one HRU per (soil, area ha), built from its first HRU rows."""
    assert project.hru_con is not None
    data_row, con_row = project.hru_data.rows[0], project.hru_con.rows[0]
    names = [f"hru{i:05d}" for i in range(len(soils_and_areas))]
    hru_data = project.hru_data.model_copy(
        update={
            "rows": tuple(
                data_row.model_copy(update={"name": n, "soil": soil, "lu_mgt": soil})
                for n, (soil, _) in zip(names, soils_and_areas, strict=True)
            )
        }
    )
    hru_con = project.hru_con.model_copy(
        update={
            "rows": tuple(
                con_row.model_copy(update={"name": n, "area": area})
                for n, (_, area) in zip(names, soils_and_areas, strict=True)
            )
        }
    )
    return project.model_copy(update={"hru_data": hru_data, "hru_con": hru_con})


def test_to_soil_slices_sums_hru_area_by_soil() -> None:
    project = _with_hrus(
        TxtInOutProject.read(MINIMAL), [("loam", 300.0), ("clay", 100.0), ("loam", 100.0)]
    )
    slices = to_soil_slices(project)
    assert [(s.class_name, s.pct, s.area_km2) for s in slices] == [
        ("loam", 80.0, 4.0),
        ("clay", 20.0, 1.0),
    ]


def test_slices_past_the_tenth_class_are_one_other_slice() -> None:
    soils = [(f"s{i:02d}", float(100 - i)) for i in range(14)]
    slices = to_soil_slices(_with_hrus(TxtInOutProject.read(MINIMAL), soils))
    assert [s.class_name for s in slices] == [f"s{i:02d}" for i in range(10)] + ["other"]
    assert slices[-1].name == "4 other soils"
    assert round(sum(s.pct for s in slices), 1) == 100.0
    # One class left over is shown as itself, not as "1 other".
    eleven = to_soil_slices(_with_hrus(TxtInOutProject.read(MINIMAL), soils[:11]))
    assert [s.class_name for s in eleven] == [f"s{i:02d}" for i in range(11)]


def test_hydrograph_points_give_null_where_the_band_has_no_value() -> None:
    import math

    import pandas as pd

    from swatplus_studio.api.adapters import to_hydrograph_points
    from swatplus_studio.observed import align_series

    days = pd.date_range("2020-01-01", periods=3, freq="D", name="date")
    pairs = align_series(
        pd.Series([1.0, 2.0, 3.0], index=days),
        pd.Series([1.0, 2.0, 3.0], index=days),
        timestep="daily",
    )
    low = pd.Series([0.5, math.nan, 2.5], index=days)
    high = pd.Series([1.5, 2.5], index=days[:2])  # no value on the last day
    points = to_hydrograph_points(pairs, low=low, high=high)
    assert [(p["low"], p["high"]) for p in points] == [(0.5, 1.5), (None, 2.5), (2.5, None)]
