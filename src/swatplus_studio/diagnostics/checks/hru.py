"""Pre-run ``hru.*`` diagnostic checks.

HRUs are the join table at the centre of a SWAT+ project — every row in
``hru-data.hru`` names four other files (``topography.hyd``,
``hydrology.hyd``, ``soils.sol``, ``landuse.lum``) by string key. A
typo or a hand-edit that deletes a referenced row leaves a dangling
foreign key that SWAT+ itself catches only at run time, after it has
allocated arrays and started consuming wall clock. This module
front-loads those FK checks into the pre-run stage.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from swatplus_studio.diagnostics.registry import CheckResult, register_check

if TYPE_CHECKING:
    from pathlib import Path

    from swatplus_studio.parser.txtinout import TxtInOutProject


# hru-data.hru column, the file it names a row of.
_HRU_LINKS: tuple[tuple[str, str], ...] = (
    ("lu_mgt", "landuse.lum"),
    ("soil", "soils.sol"),
    ("topo", "topography.hyd"),
    ("hydro", "hydrology.hyd"),
    ("soil_plant_init", "soil_plant.ini"),
    ("snow", "snow.sno"),
    ("field", "field.fld"),
)
_HRUS_NAMED = 5


def _first_column(path: Path) -> frozenset[str]:
    """Names in the first column of a SWAT+ table (after its title and header lines)."""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return frozenset()
    return frozenset(line.split()[0] for line in lines[2:] if line.strip())


def _table_names(
    project: TxtInOutProject, section: str, index: int, default: str
) -> frozenset[str]:
    """Row names of a table SWAT+ Studio does not parse (empty when file.cio has none)."""
    from swatplus_studio.parser.inputs.file_cio import CioSlot

    name = project.file_cio.file_for(CioSlot(section, index, default))
    return _first_column(project.folder / name) if name is not None else frozenset()


def _known_names(project: TxtInOutProject) -> Mapping[str, frozenset[str]]:
    # Name sets built once: a ``by_name`` scan per HRU made this check
    # quadratic (33 s on a 12,458-HRU project).
    spi = project.soil_plant_ini
    return {
        "landuse.lum": frozenset(r.name for r in project.landuse_lum.rows),
        "soils.sol": frozenset(s.name for s in project.soils_sol.soils),
        "topography.hyd": frozenset(r.name for r in project.topography_hyd.rows),
        "hydrology.hyd": frozenset(r.name for r in project.hydrology_hyd.rows),
        "soil_plant.ini": frozenset(r.name for r in spi.rows) if spi is not None else frozenset(),
        "snow.sno": _table_names(project, "hru_parm_db", 10, "snow.sno"),
        "field.fld": _table_names(project, "hydrology", 3, "field.fld"),
    }


@register_check("hru_fk_consistency")
def hru_fk_consistency(project: TxtInOutProject) -> list[CheckResult]:
    """Flag ``hru-data.hru`` names (land use, soil, topography, hydrology...) with no match.

    Columns checked: ``lu_mgt`` (``landuse.lum``), ``soil``
    (``soils.sol``), ``topo`` (``topography.hyd``), ``hydro``
    (``hydrology.hyd``), ``soil_plant_init`` (``soil_plant.ini``),
    ``snow`` (``snow.sno``) and ``field`` (``field.fld``); ``null`` is a
    legal empty slot. ``hru_read.f90`` leaves the index at 0 for a name
    it does not find, so the HRU runs with empty data for it. One
    finding per column and missing name, with the HRUs that use it. The
    weather station lives on ``hru.con`` (``setup.weather_links``).
    """
    known = _known_names(project)
    # A missing required file is setup.files_present's to report, once.
    missing = frozenset(m.default for m in project.missing_inputs)
    broken: dict[tuple[str, str, str], list[str]] = {}
    for row in project.hru_data.rows:
        for field, target in _HRU_LINKS:
            value = getattr(row, field)
            if value is None or value in known[target] or target in missing:
                continue
            broken.setdefault((field, value, target), []).append(row.name)
    results: list[CheckResult] = []
    for (field, value, target), hrus in broken.items():
        shown = ", ".join(hrus[:_HRUS_NAMED]) + (
            f" (+{len(hrus) - _HRUS_NAMED} more)" if len(hrus) > _HRUS_NAMED else ""
        )
        results.append(
            CheckResult(
                location=f"hru-data.hru:{hrus[0]}",
                evidence={
                    "field": field,
                    "value": value,
                    "target": target,
                    "count": len(hrus),
                    "hrus": shown,
                },
            ),
        )
    return results


_COMMUNITY_SAMPLE = 10
"""How many plant-community names ``hru.can_max_uniform`` lists in its evidence."""


@register_check("hru_can_max_uniform")
def hru_can_max_uniform(project: TxtInOutProject) -> CheckResult | None:
    """Warn when every HRU has the same ``can_max`` across several plant communities.

    ``can_max`` (``hydrology.hyd``) is the maximum canopy storage. SWAT+
    scales it by the day's LAI (``sq_canopyint.f90``) and evaporates the
    stored water first, at the potential rate (``et_act.f90``), so it
    should differ between, say, forest and pasture. One value shared by
    HRUs of different plant communities removes that difference, and
    calibration cannot bring it back: ``absval`` and ``pctchg`` changes
    keep a uniform baseline uniform.

    Links followed: ``hru-data.hru`` ``hydro`` -> ``hydrology.hyd`` for the
    value, ``lu_mgt`` -> ``landuse.lum`` ``plnt_com`` for the community.
    HRUs whose ``hydro`` does not resolve are left out (``hru.fk_consistency``
    reports them); HRUs without a resolvable community still count
    towards the uniform value but add no community.
    """
    # Dict lookups: ``by_name`` scans linearly and real projects have
    # 10k+ HRUs. ``setdefault`` keeps the first row, as ``by_name`` does.
    can_max_by_hydro: dict[str, float] = {}
    for hyd in project.hydrology_hyd.rows:
        can_max_by_hydro.setdefault(hyd.name, hyd.can_max)
    community_by_lum: dict[str, str | None] = {}
    for lum in project.landuse_lum.rows:
        community_by_lum.setdefault(lum.name, lum.plnt_com)

    # HRU areas from hru.con (by name); without it each HRU weighs 1.
    area_by_hru: dict[str, float] = {}
    if project.hru_con is not None:
        for con in project.hru_con.rows:
            area_by_hru.setdefault(con.name, con.area)

    values: set[float] = set()
    weight: dict[str, float] = {}
    hru_count = 0
    for hru in project.hru_data.rows:
        if hru.hydro is None or hru.hydro not in can_max_by_hydro:
            continue
        hru_count += 1
        values.add(can_max_by_hydro[hru.hydro])
        community = community_by_lum.get(hru.lu_mgt) if hru.lu_mgt is not None else None
        if community is not None:
            weight[community] = weight.get(community, 0.0) + area_by_hru.get(hru.name, 1.0)
    if len(values) != 1 or len(weight) < 2:
        return None
    (can_max,) = values
    total = sum(weight.values()) or 1.0
    largest = sorted(weight.items(), key=lambda item: (-item[1], item[0]))[:_COMMUNITY_SAMPLE]
    return CheckResult(
        location="hydrology.hyd",
        evidence={
            "can_max": can_max,
            "hru_count": hru_count,
            "community_count": len(weight),
            # The largest communities, by HRU area (hru.con) when known, with their share in %.
            "largest_communities": tuple(
                (name, round(100 * share / total, 1)) for name, share in largest
            ),
            "communities": ", ".join(
                f"{name} {100 * share / total:.0f}%" for name, share in largest[:5]
            ),
        },
    )


__all__ = ["hru_can_max_uniform", "hru_fk_consistency"]
