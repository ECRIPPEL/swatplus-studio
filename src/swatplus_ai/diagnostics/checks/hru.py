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

from swatplus_ai.diagnostics.registry import CheckResult, register_check

if TYPE_CHECKING:
    from swatplus_ai.parser.inputs.hru_data import HruDataRow
    from swatplus_ai.parser.txtinout import TxtInOutProject


def _collect_broken_fks(
    row: HruDataRow,
    known: Mapping[str, frozenset[str]],
) -> list[CheckResult]:
    """Emit one :class:`CheckResult` per unresolved FK on a single HRU row.

    Columns checked: ``lu_mgt`` → ``landuse.lum``, ``soil`` → ``soils.sol``,
    ``topo`` → ``topography.hyd``, ``hydro`` → ``hydrology.hyd``. A
    ``None`` on the row is a legal "unused slot" and is skipped.
    The weather-station FK lives on ``hru.con`` rather than
    ``hru-data.hru`` (the parser's :class:`HruDataRow` has no ``wst``
    field), so checking it belongs to a different rule.
    """
    location = f"hru-data.hru:row={row.id}"
    checks: tuple[tuple[str | None, str, str], ...] = (
        (row.lu_mgt, "lu_mgt", "landuse.lum"),
        (row.soil, "soil", "soils.sol"),
        (row.topo, "topo", "topography.hyd"),
        (row.hydro, "hydro", "hydrology.hyd"),
    )
    results: list[CheckResult] = []
    for value, field, target in checks:
        if value is None:
            continue
        if value not in known[target]:
            results.append(
                CheckResult(
                    location=location,
                    evidence={
                        "row_id": row.id,
                        "field": field,
                        "value": value,
                        "target": target,
                    },
                ),
            )
    return results


@register_check("hru_fk_consistency")
def hru_fk_consistency(project: TxtInOutProject) -> list[CheckResult]:
    """Flag every ``hru-data.hru`` reference (land use, soil, topography, hydrology...) with no match."""
    # Name sets built once: a ``by_name`` scan per HRU made this check
    # quadratic (33 s on a 12,458-HRU project).
    known = {
        "landuse.lum": frozenset(r.name for r in project.landuse_lum.rows),
        "soils.sol": frozenset(s.name for s in project.soils_sol.soils),
        "topography.hyd": frozenset(r.name for r in project.topography_hyd.rows),
        "hydrology.hyd": frozenset(r.name for r in project.hydrology_hyd.rows),
    }
    results: list[CheckResult] = []
    for row in project.hru_data.rows:
        results.extend(_collect_broken_fks(row, known))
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
        },
    )


__all__ = ["hru_can_max_uniform", "hru_fk_consistency"]
