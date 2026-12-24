"""The project's headline numbers, for the assistant's :class:`ProjectSummary`."""

from __future__ import annotations

from swatplus_ai.prompts import ProjectSummary

from swatplus_studio.parser.txtinout import TxtInOutProject

# ``object.cnt`` reports ``tot_area`` in hectares (SWAT+ I/O docs).
_HA_PER_KM2 = 100.0


def summarize_project(project: TxtInOutProject) -> ProjectSummary:
    """Build the summary of a parsed project.

    ``object.cnt`` is optional on the project (a trimmed fixture may ship
    without it), so every count field gracefully degrades to ``None`` when
    it is absent rather than raising.
    """
    obj = project.object_cnt
    return ProjectSummary(
        sim_start_year=project.time_sim.yrc_start,
        sim_end_year=project.time_sim.yrc_end,
        warmup_years=project.print_prt.nyskip,
        n_hrus=obj.hru if obj is not None else None,
        n_channels=obj.cha + obj.lcha if obj is not None else None,
        n_aquifers=obj.aqu if obj is not None else None,
        n_subbasins=obj.rtu if obj is not None else None,
        pet_method=project.codes_bsn.pet,
        basin_area_km2=obj.tot_area / _HA_PER_KM2 if obj is not None else None,
    )


__all__ = ["summarize_project"]
