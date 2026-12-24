"""Average annual water, nitrogen, phosphorus and carbon balance of the basin, a subbasin or an HRU.

The Evaluation screen draws these as cycle diagrams. Every term comes from
the SWAT+ average annual outputs of the HRUs, weighted by their
``hru.con`` area over the chosen land:

* water (mm): ``hru_wb_aa``;
* nitrogen and phosphorus (kg/ha): ``hru_nb_aa`` and ``hru_ls_aa``;
* carbon (kg C/ha): the HRU carbon files, read here on demand (they are
  not part of the project read): ``hru_carb_gl_aa`` and ``hru_scf_aa``
  from SWAT+ 62 (``print.prt`` rows ``hru_cb_gl`` and ``hru_cb_trf``), or
  ``hru_plcarb_aa``, ``hru_rescarb_aa``, ``hru_soilcarb_aa`` and
  ``hru_scf_aa`` from 61.0.2.61 (``print.prt`` row ``hru_nb``);
* the aquifer terms of a subbasin or the basin (mm over its land):
  ``aquifer_aa`` fluxes times the ``aquifer.con`` area of its aquifers.
  An HRU has no aquifer of its own.

An HRU belongs to the subbasin of its routing unit: ``rout_unit.def``
lists each routing unit's elements (expanded as SWAT+ does) and the basin
graph gives the routing unit's subbasin. A term whose column the run did
not write is ``None``.

Carbon file layouts (``hru_carbon_output.f90``): each row holds every
member of the written Fortran type, in type order. At 62.0.1 the merged
``hru_carb_gl`` header names all 21 members; at 61.0.2.61 the ``plcarb``
and ``rescarb`` headers have fewer labels than members. A row whose values
match its header labels is read by label; a row with as many values as the
type members is read by that order; any other width leaves the file out.
Each carbon term takes the first file that has its column, the 62 file
first. SWAT+ 62 writes the dissolved carbon of surface runoff, lateral
flow and percolation as totals; 61 also splits them into DOC and DIC.
With ``codes.bsn`` ``carbon`` other than 2 (Century), the soil carbon
fluxes are not simulated and read 0.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import pandas as pd

from swatplus_studio.parser.inputs.calibration_cal import expand_elements

if TYPE_CHECKING:
    from swatplus_studio.parser.txtinout import TxtInOutProject

Scope = Literal["basin", "subbasin", "hru"]
Terms = dict[str, float | None]

WATER: Mapping[str, str] = {
    "precip": "precip",
    "snowfall": "snofall",
    "snowmelt": "snomlt",
    "irrigation": "irr",
    "pet": "pet",
    "et": "et",
    "ecanopy": "ecanopy",
    "eplant": "eplant",
    "esoil": "esoil",
    "surface_runoff": "surq_gen",
    "lateral_flow": "latq",
    "percolation": "perc",
    "tile_flow": "qtile",
    "soil_water_change": "sw_change",
    "water_yield": "wateryld",
}
AQUIFER: Mapping[str, str] = {
    "recharge": "rchrg",
    "return_flow": "flo",
    "revap": "revap",
    "deep_seepage": "seep",
}
# (output, columns summed) per term.
NITROGEN: Mapping[str, tuple[str, tuple[str, ...]]] = {
    "fertilizer": ("nb", ("fertn",)),
    "manure": ("nb", ("grzn",)),
    "fixation": ("nb", ("fixn",)),
    "atmospheric_no3": ("nb", ("no3atmo",)),
    "atmospheric_nh4": ("nb", ("nh4atmo",)),
    "active_to_stable": ("nb", ("act_sta_n",)),
    "mineralization": ("nb", ("act_nit_n",)),
    "residue_mineralization": ("nb", ("rsd_nitorg_n",)),
    "uptake": ("nb", ("nuptake",)),
    "denitrification": ("nb", ("denit",)),
    "organic_sediment": ("ls", ("sedorgn",)),
    "surface_no3": ("ls", ("surqno3",)),
    "lateral_no3": ("ls", ("lat3no3",)),
    "tile_no3": ("ls", ("tileno3",)),
    "leached_no3": ("ls", ("percn",)),
}
PHOSPHORUS: Mapping[str, tuple[str, tuple[str, ...]]] = {
    "fertilizer": ("nb", ("fertp",)),
    "manure": ("nb", ("grzp",)),
    "mineralization": ("nb", ("org_lab_p",)),
    "residue_mineralization": ("nb", ("rsd_laborg_p",)),
    "labile_to_active": ("nb", ("lab_min_p",)),
    "active_to_stable": ("nb", ("act_sta_p",)),
    "uptake": ("nb", ("puptake",)),
    "organic_sediment": ("ls", ("sedorgp",)),
    "mineral_sediment": ("ls", ("sedminp",)),
    "surface_soluble": ("ls", ("surqsolp",)),
    "leached": ("ls", ("lchlabp",)),
    "tile": ("ls", ("tilelabp",)),
}
_GL, _PL, _RS, _SC = "gl", "plcarb", "rescarb", "soilcarb"  # 62 merged file; 61 files
# Candidates per term, (file kind, columns summed); the first present wins.
CARBON: Mapping[str, tuple[tuple[str, tuple[str, ...]], ...]] = {
    "npp": ((_GL, ("npp_c",)), (_PL, ("npp_c",))),
    "harvest_above_ground": ((_GL, ("harv_abgr_c",)), (_PL, ("harv_abgr_c",))),
    "harvest_root": ((_GL, ("harv_root_c",)), (_PL, ("harv_root_c",))),
    "leaf_drop": ((_GL, ("drop_c",)), (_PL, ("drop_c",))),
    "grazing": ((_GL, ("grazeat_c",)), (_PL, ("grazeat_c",))),
    "plant_burn": ((_GL, ("plant_emit_c",)), (_PL, ("emit_c",))),
    "residue_from_leaves": ((_GL, ("plant_surf_c",)), (_RS, ("plant_surf_c",))),
    "residue_from_roots": ((_GL, ("plant_root_c",)), (_RS, ("plant_root_c",))),
    "surface_residue_decay": ((_GL, ("rsd_surfdecay_c",)), (_RS, ("rsd_surfdecay_c",))),
    "root_residue_decay": ((_GL, ("rsd_rootdecay_c",)), (_RS, ("rsd_rootdecay_c",))),
    "residue_harvest": ((_GL, ("harv_stov_c",)), (_RS, ("harv_stov_c",))),
    "sediment": ((_GL, ("sed_c",)), (_SC, ("sed_c",))),
    "surface_dissolved": ((_GL, ("surq_c",)), (_SC, ("surq_c",))),
    "lateral_dissolved": ((_GL, ("latq_c",)), (_SC, ("latq_c",))),
    "percolation_dissolved": ((_GL, ("perc_c",)), (_SC, ("perc_c",))),
    "surface_doc": ((_SC, ("surq_doc",)),),
    "surface_dic": ((_SC, ("surq_dic",)),),
    "lateral_doc": ((_SC, ("latq_doc",)),),
    "lateral_dic": ((_SC, ("latq_dic",)),),
    "percolation_doc": ((_SC, ("perc_doc",)),),
    "percolation_dic": ((_SC, ("perc_dic",)),),
    "residue_to_soil": ((_GL, ("rsd_decay_c",)), (_SC, ("rsd_decay_c",))),
    "manure_applied": ((_GL, ("man_app_c",)), (_SC, ("man_app_c",))),
    "manure_grazing": ((_GL, ("man_graz_c",)), (_SC, ("man_graz_c",))),
    "soil_respiration": ((_GL, ("rsp_c",)), (_SC, ("rsp_c",))),
    "metabolic_to_microbial": (("scf", ("meta_micr",)),),
    "structural_to_microbial": (("scf", ("str_micr",)),),
    "structural_to_slow": (("scf", ("str_hs",)),),
    "microbial_to_slow": (("scf", ("micr_hs",)),),
    "microbial_to_passive": (("scf", ("micr_hp",)),),
    "slow_to_microbial": (("scf", ("hs_micr",)),),
    "slow_to_passive": (("scf", ("hs_hp",)),),
    "passive_to_microbial": (("scf", ("hp_micr",)),),
    "co2_metabolic": (("scf", ("co2_meta",)),),
    "co2_structural": (("scf", ("co2_str",)),),
    "co2_microbial": (("scf", ("co2_micr",)),),
    "co2_slow": (("scf", ("co2_hs",)),),
    "co2_passive": (("scf", ("co2_hp",)),),
}

# The carbon AA files: name, and the members of the written type in order (rev 61.0.2.61).
_CARBON_FILES: Mapping[str, tuple[str, tuple[str, ...]]] = {
    "gl": (  # SWAT+ 62: hru_soilcarb, hru_rescarb and hru_plcarb merged
        "hru_carb_gl_aa.txt",
        (
            "sed_c", "surq_c", "latq_c", "perc_c", "rsd_decay_c", "man_app_c", "man_graz_c",
            "rsp_c", "soil_emit_c", "plant_surf_c", "plant_root_c", "rsd_surfdecay_c",
            "rsd_rootdecay_c", "harv_stov_c", "rsd_emit_c", "npp_c", "harv_abgr_c",
            "harv_root_c", "drop_c", "grazeat_c", "plant_emit_c",
        ),
    ),
    "plcarb": (
        "hru_plcarb_aa.txt",
        ("npp_c", "harv_abgr_c", "harv_root_c", "drop_c", "grazeat_c", "emit_c"),
    ),
    "rescarb": (
        "hru_rescarb_aa.txt",
        ("plant_surf_c", "plant_root_c", "rsd_surfdecay_c", "rsd_rootdecay_c", "harv_stov_c", "emit_c"),
    ),
    "soilcarb": (
        "hru_soilcarb_aa.txt",
        (
            "sed_c", "surq_c", "surq_doc", "surq_dic", "latq_c", "latq_doc", "latq_dic", "perc_c",
            "perc_doc", "perc_dic", "rsd_decay_c", "man_app_c", "man_graz_c", "rsp_c", "emit_c",
        ),
    ),
    "scf": (
        "hru_scf_aa.txt",
        (
            "meta_micr", "str_micr", "str_hs", "co2_meta", "co2_str", "micr_hs", "micr_hp",
            "hs_micr", "hs_hp", "hp_micr", "co2_micr", "co2_hs", "co2_hp",
        ),
    ),
}  # fmt: skip
# Header labels that name a type member differently.
_CARBON_ALIASES: Mapping[str, str] = {"res_decay": "rsd_decay_c", "man_graze_c": "man_graz_c"}
_IDENTIFIERS = 7  # jday mon day yr unit gis_id name


@dataclass(frozen=True)
class BalanceOption:
    id: str
    label: str
    area_ha: float
    hrus: int | None = None
    land_use: str | None = None
    subbasin: int | None = None


@dataclass(frozen=True)
class Balance:
    scope: Scope
    id: str
    label: str
    area_ha: float
    hrus: int
    land_uses: tuple[tuple[str, float], ...]  # (name, share of the area in %), largest first
    water: Terms
    aquifer: Terms | None
    nitrogen: Terms
    phosphorus: Terms
    carbon: Terms
    carbon_model: int | None
    notes: tuple[str, ...] = field(default=())


@dataclass(frozen=True, eq=False)
class _Hrus:
    """HRU id -> name, area, land use and subbasin."""

    table: pd.DataFrame  # index: HRU id; columns name, area, land_use, subbasin


def hru_subbasins(project: TxtInOutProject) -> dict[int, int]:
    """The subbasin of every HRU that a routing unit lists."""
    if project.rout_unit_def is None or project.rout_unit_ele is None:
        return {}
    graph = project.topology.graph()
    elements = {row.id: row for row in project.rout_unit_ele.rows}
    result: dict[int, int] = {}
    for unit in project.rout_unit_def.rows:
        routing = graph.routing_units.get(unit.id)
        if routing is None or routing.subbasin is None:
            continue
        for element in expand_elements(unit.elements):
            row = elements.get(element)
            if row is not None and row.obj_typ == "hru":
                result[row.obj_id] = routing.subbasin
    return result


def _hrus(project: TxtInOutProject) -> _Hrus:
    assert project.hru_con is not None and project.hru_data is not None
    uses = {
        row.id: (row.lu_mgt or "").replace("_lum", "") or "No Land Use"
        for row in project.hru_data.rows
    }
    subbasins = hru_subbasins(project)
    rows = [
        (row.id, row.name, row.area, uses.get(row.hru, "No Land Use"), subbasins.get(row.id))
        for row in project.hru_con.rows
    ]
    table = pd.DataFrame(rows, columns=["id", "name", "area", "land_use", "subbasin"]).set_index(
        "id"
    )
    return _Hrus(table)


def balance_options(project: TxtInOutProject) -> tuple[list[BalanceOption], list[BalanceOption]]:
    """The subbasins and the HRUs a balance can be drawn for."""
    hrus = _hrus(project).table
    subbasins = [
        BalanceOption(
            id=str(int(sub)),
            label=f"Subbasin {int(sub)}",
            area_ha=float(group["area"].sum()),
            hrus=len(group),
        )
        for sub, group in hrus.dropna(subset=["subbasin"]).groupby("subbasin")
    ]
    options = [
        BalanceOption(
            id=str(row.name_),
            label=str(row.name_),
            area_ha=float(row.area),
            land_use=str(row.land_use),
            subbasin=None if pd.isna(row.subbasin) else int(row.subbasin),
        )
        for row in hrus.rename(columns={"name": "name_"}).itertuples()
    ]
    return subbasins, options


def balance(
    project: TxtInOutProject,
    scope: Scope,
    ident: str,
    *,
    carbon_tables: Mapping[str, pd.DataFrame] | None = None,
) -> Balance:
    """The balance of the basin (``ident`` ignored), a subbasin (its number) or an HRU (its name).

    ``carbon_tables`` is :func:`read_hru_carbon` of the output folder, read
    once by a caller that asks for many balances; by default it is read here.
    """
    hrus = _hrus(project).table
    notes: list[str] = []
    aquifers: list[int] | None
    if scope == "basin":
        chosen, label, aquifers = hrus, "Whole basin", None
        if project.aquifer_con is not None:
            aquifers = [row.id for row in project.aquifer_con.rows]
    elif scope == "subbasin":
        number = int(ident)
        chosen = hrus[hrus["subbasin"] == number]
        if chosen.empty:
            raise KeyError(f"no HRU in subbasin {ident}")
        label = f"Subbasin {number}"
        sub = project.topology.graph().subbasins.get(number)
        aquifers = None if sub is None else [sub.floodplain_aquifer, *sub.upland_aquifers]
    else:
        chosen = hrus[hrus["name"] == ident]
        if chosen.empty:
            raise KeyError(f"no HRU named {ident!r}")
        label, aquifers = ident, None
        notes.append(
            "An HRU recharges the aquifers of its subbasin: its percolation is its recharge; "
            "see the subbasin for the aquifer terms."
        )
    units = list(chosen.index)
    area = float(chosen["area"].sum())
    weights = chosen["area"]
    outputs = project.outputs
    tables = {
        "wb": outputs.hru_wb_aa,
        "nb": outputs.hru_nb_aa,
        "ls": outputs.hru_ls_aa,
        **(read_hru_carbon(Path(outputs.folder)) if carbon_tables is None else carbon_tables),
    }
    shares = weights.groupby(chosen["land_use"]).sum().sort_values(ascending=False) / area * 100
    model = project.codes_bsn.carbon if project.codes_bsn is not None else None
    return Balance(
        scope=scope,
        id=ident if scope != "basin" else "basin",
        label=label,
        area_ha=area,
        hrus=len(units),
        land_uses=tuple((str(k), float(v)) for k, v in shares.head(5).items()),
        water={k: _weighted(tables["wb"], (c,), units, weights) for k, c in WATER.items()},
        aquifer=None if aquifers is None else _aquifer(project, aquifers, area),
        nitrogen=_terms(NITROGEN, tables, units, weights),
        phosphorus=_terms(PHOSPHORUS, tables, units, weights),
        carbon={k: _first(c, tables, units, weights) for k, c in CARBON.items()},
        carbon_model=model,
        notes=tuple(notes),
    )


def _terms(
    spec: Mapping[str, tuple[str, tuple[str, ...]]],
    tables: Mapping[str, pd.DataFrame | None],
    units: Sequence[int],
    weights: pd.Series,
) -> Terms:
    return {k: _weighted(tables.get(t), cols, units, weights) for k, (t, cols) in spec.items()}


def _first(
    candidates: tuple[tuple[str, tuple[str, ...]], ...],
    tables: Mapping[str, pd.DataFrame | None],
    units: Sequence[int],
    weights: pd.Series,
) -> float | None:
    """The term from the first file that has its columns."""
    for table, columns in candidates:
        frame = tables.get(table)
        if frame is not None and all(c in frame.columns for c in columns):
            return _weighted(frame, columns, units, weights)
    return None


def _weighted(
    table: pd.DataFrame | None, columns: tuple[str, ...], units: Sequence[int], weights: pd.Series
) -> float | None:
    """Area-weighted mean over ``units`` of the summed ``columns``; None when any is missing."""
    if table is None or any(c not in table.columns for c in columns) or "unit" not in table.columns:
        return None
    rows = table.set_index("unit").reindex(units)
    values = rows[list(columns)].sum(axis=1, min_count=len(columns))
    if values.isna().any():
        return None
    return round(float((values * weights.to_numpy()).sum() / weights.sum()), 4)


def _aquifer(project: TxtInOutProject, aquifers: Sequence[int], land_ha: float) -> Terms | None:
    table, con = project.outputs.aquifer_aa, project.aquifer_con
    if table is None or con is None or land_ha <= 0 or "unit" not in table.columns:
        return None
    areas = {row.id: row.area for row in con.rows}
    rows = table.set_index("unit").reindex(list(aquifers))
    result: Terms = {}
    for key, column in AQUIFER.items():
        if column not in rows.columns or rows[column].isna().any():
            result[key] = None
            continue
        volume = sum(float(rows.at[a, column]) * areas.get(a, 0.0) for a in aquifers)
        result[key] = round(volume / land_ha, 4)
    return result


def read_hru_carbon(folder: Path) -> dict[str, pd.DataFrame]:
    """The HRU carbon AA files of an output folder, by kind; files missing or unreadable are left out."""
    tables: dict[str, pd.DataFrame] = {}
    for kind, (file, members) in _CARBON_FILES.items():
        path = Path(folder) / file
        if not path.is_file():
            continue
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        if len(lines) < 4:
            continue
        labels = [_CARBON_ALIASES.get(t, t) for t in lines[1].split()[_IDENTIFIERS:]]
        rows = [line.split() for line in lines[3:] if line.strip()]
        widths = {len(r) - _IDENTIFIERS for r in rows}
        if len(widths) != 1:
            continue
        width = widths.pop()
        if width == len(labels):
            columns = labels
        elif width == len(members):
            columns = list(members)
        else:
            continue
        try:
            values = [[float(x) for x in r[_IDENTIFIERS:]] for r in rows]
        except ValueError:
            continue
        frame = pd.DataFrame(values, columns=columns)
        frame.insert(0, "unit", [int(r[4]) for r in rows])
        tables[kind] = frame
    return tables


__all__ = [
    "AQUIFER",
    "CARBON",
    "NITROGEN",
    "PHOSPHORUS",
    "WATER",
    "Balance",
    "BalanceOption",
    "Scope",
    "balance",
    "balance_options",
    "hru_subbasins",
    "read_hru_carbon",
]
