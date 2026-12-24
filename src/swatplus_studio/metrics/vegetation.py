"""The leaf area index through the seasons, by land use: a growth and senescence curve.

:func:`lai_curves` reads the HRU plant outputs (``hru_pw_mon``, else
``hru_pw_day`` averaged by month) and gives, for every land use, the
area-weighted mean LAI of each month and its mean seasonal cycle (the
mean of each calendar month over the printed years). The curve shows
whether plants green up, peak and senesce when and as much as they
should: a signal of whether the simulated plant growth makes physical
sense. No threshold is applied here.

Land uses are the ``hru-data.hru`` ``lu_mgt`` names without ``_lum``
(as the SWAT+ Editor's land-use summary names them), each HRU weighted
by its ``hru.con`` area. The HRU outputs name HRUs by their ``hru.con``
name. :func:`land_uses` also lists each land use's plants: the members
of its ``landuse.lum`` ``plnt_com`` community in ``plant.ini``, with
their ``plants.plt`` type, potential LAI (``lai_pot``) and dormant LAI
(``lai_min``) when those files are parsed.

At a monthly step SWAT+ prints ``lai`` as the mean of the daily values
over the month (``hruout_plantweather_ave`` in
``output_landscape_module.f90``, rev 61.0.2.61).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

import pandas as pd

if TYPE_CHECKING:
    from swatplus_studio.parser.inputs.plants_plt import PlantsPltRow
    from swatplus_studio.parser.txtinout import TxtInOutProject

LaiSource = Literal["hru_pw_mon", "hru_pw_day"]


@dataclass(frozen=True)
class LandUse:
    name: str  # the lu_mgt name without "_lum"
    lu_mgt: str
    community: str | None  # landuse.lum plnt_com
    plants: tuple[PlantsPltRow, ...]  # the community's plants found in plants.plt
    hrus: tuple[str, ...]  # hru.con names
    area_ha: float


@dataclass(frozen=True, eq=False)
class LaiCurves:
    source: LaiSource
    listed_in_files_out: bool | None  # whether the last run listed the source file
    land_uses: tuple[LandUse, ...]
    monthly: pd.DataFrame  # land_use, date (the month's last day), lai
    seasonal: pd.DataFrame  # land_use, month (1-12), lai, years


def land_uses(project: TxtInOutProject) -> tuple[LandUse, ...]:
    """Every land use of the project's HRUs, with its HRUs, area and plants."""
    con, data = project.hru_con, project.hru_data
    if con is None or data is None:
        return ()
    by_id = {row.id: row for row in data.rows}
    communities: dict[str, str | None] = {}
    if project.landuse_lum is not None:
        communities = {row.name: row.plnt_com for row in project.landuse_lum.rows}
    members: dict[str, tuple[str, ...]] = {}
    if project.plant_ini is not None:
        members = {
            com.pcom_name: tuple(m.plt_name for m in com.members)
            for com in project.plant_ini.communities
        }
    plants = (
        {} if project.plants_plt is None else {row.name: row for row in project.plants_plt.rows}
    )

    hrus: dict[str, list[tuple[str, float]]] = {}
    for row in con.rows:
        hru = by_id.get(row.hru)
        lu_mgt = "" if hru is None or hru.lu_mgt is None else hru.lu_mgt
        hrus.setdefault(lu_mgt, []).append((row.name, row.area))
    result = []
    for lu_mgt, rows in hrus.items():
        community = communities.get(lu_mgt)
        names = members.get(community, ()) if community else ()
        result.append(
            LandUse(
                name=lu_mgt.replace("_lum", "") or "No Land Use",  # as the Editor names them
                lu_mgt=lu_mgt,
                community=community,
                plants=tuple(plants[n] for n in names if n in plants),
                hrus=tuple(name for name, _ in rows),
                area_ha=float(sum(area for _, area in rows)),
            )
        )
    return tuple(sorted(result, key=lambda lu: -lu.area_ha))


def lai_curves(project: TxtInOutProject) -> LaiCurves | None:
    """The monthly and seasonal LAI of every land use, or ``None`` without HRU plant outputs."""
    source: LaiSource
    for source in ("hru_pw_mon", "hru_pw_day"):
        series = project.series.get(source)
        if series is not None:
            break
    else:
        return None
    uses = land_uses(project)
    table = series.query(variables=["lai"], date_range=series.date_span())
    if source == "hru_pw_day":  # monthly means, dated at the month's last day as SWAT+ does
        table = (
            table.groupby(["name", pd.Grouper(key="date", freq="ME")])["lai"].mean().reset_index()
        )
    hru_use = pd.DataFrame(
        [(hru, lu.name) for lu in uses for hru in lu.hrus], columns=["name", "land_use"]
    )
    areas = pd.DataFrame(
        [(name, area) for name, area in _hru_areas(project).items()], columns=["name", "area"]
    )
    frame = table[["name", "date", "lai"]].merge(hru_use, on="name").merge(areas, on="name")
    frame["weighted"] = frame["lai"] * frame["area"]
    grouped = frame.groupby(["land_use", "date"])[["weighted", "area"]].sum()
    monthly = (grouped["weighted"] / grouped["area"]).rename("lai").reset_index()
    seasonal = (
        monthly.assign(month=monthly["date"].dt.month)
        .groupby(["land_use", "month"])["lai"]
        .agg(lai="mean", years="count")
        .reset_index()
    )
    return LaiCurves(
        source=source,
        listed_in_files_out=series.listed_in_files_out,
        land_uses=uses,
        monthly=monthly,
        seasonal=seasonal,
    )


def _hru_areas(project: TxtInOutProject) -> dict[str, float]:
    assert project.hru_con is not None
    return {row.name: row.area for row in project.hru_con.rows}


__all__ = ["LaiCurves", "LaiSource", "LandUse", "lai_curves", "land_uses"]
