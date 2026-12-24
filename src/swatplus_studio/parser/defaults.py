"""What SWAT+ reads in place of a required input file that is missing.

SWAT+ does not stop when most input files are missing (61.0.2.61):

* for a table it allocates an empty one, ``allocate (x(0:0))``
  (``hydrol_read.f90``, ``topo_read.f90``, ``hru_read.f90``,
  ``landuse_read.f90``, ``readpcom.f90``, ``soil_db_read.f90``,
  ``mgt_read_mgtops.f90``, ``cli_staread.f90``);
* for the four control files it tests ``i_exist .or. name /= "null"``,
  so it opens a missing file (which creates it empty), reads nothing and
  keeps the initial values of its modules (``time_read.f90``,
  ``basin_print_codes_read.f90``, ``basin_read_cc.f90``,
  ``basin_read_prm.f90``).

The parser stands in the same way: it reads the text below for a missing
required file, so the project opens and the Setup Check
(``setup.files_present``) reports what is missing. The control-file
values are the initial values of ``time_module.f90`` and
``basin_module.f90`` (``basin_control_codes``, ``basin_parms`` and the
print codes, every object ``n``), in the order the files are read.
"""

from __future__ import annotations

from typing import Final

_TITLE: Final = "{name}: missing, SWAT+ defaults used by SWAT+ Studio"

DEFAULT_TEXTS: Final[dict[str, str]] = {
    "time.sim": "day_start yrc_start day_end yrc_end step\n0 0 0 0 0\n",
    "print.prt": (
        "nyskip day_start yrc_start day_end yrc_end interval\n"
        "0 0 0 0 0 0\n"
        "aa_int_cnt\n"
        "0\n"
        "csvout use_obj_lbls cdfout\n"
        "n n n\n"
        "soilout mgtout hydcon fdcout\n"
        "n n n n\n"
        "objects daily monthly yearly avann\n"
    ),
    "codes.bsn": (
        "pet_file wq_file pet event crack swift_out sed_det rte_cha deg_cha wq_cha nostress cn "
        "c_fact carbon lapse uhyd sed_cha tiledrain wtable soil_p gampt atmo_dep stor_max "
        "i_fpwet gwflow\n"
        "pet.cli null 0 0 0 0 0 0 0 0 0 0 0 0 0 1 0 0 0 0 0 a 0 0 0\n"
    ),
    "parameters.bsn": (
        "lai_noevap sw_init surq_lag adj_pkrt adj_pkrt_sed lin_sed exp_sed orgn_min n_uptake "
        "p_uptake n_perc p_perc p_soil p_avail rsd_decomp pest_perc msk_co1 msk_co2 msk_x "
        "nperco_lchtile evap_adj scoef denit_exp denit_frac man_bact adj_uhyd cn_froz dorm_hr "
        "plaps tlaps n_fix_max rsd_decay rsd_cover urb_init_abst petco_pmpt uhyd_alpha splash "
        "rill surq_exp cov_mgt cha_d50 co2 day_lag_max igen\n"
        "3.0 0.0 4.0 1.0 484.0 0.0 0.0 0.003 20.0 20.0 0.10 10.0 175.0 0.40 0.05 0.5 0.75 "
        "0.25 0.20 0.5 0.60 1.0 1.40 1.30 0.15 0.0 0.000862 -1.0 0.0 6.5 20.0 0.01 0.75 1.0 "
        "100.0 1.0 0.0 0.0 0.0 0.0 0.0 400.0 0 5\n"
    ),
    "hydrology.hyd": (
        "name lat_ttime lat_sed can_max esco epco orgn_enrich orgp_enrich cn3_swf bio_mix "
        "perco lat_orgn lat_orgp pet_co latq_co\n"
    ),
    "topography.hyd": "name slp slp_len lat_len dist_cha depos\n",
    "hru-data.hru": ("id name topo hydro soil lu_mgt soil_plant_init surf_stor snow field\n"),
    "landuse.lum": (
        "name cal_group plnt_com mgt cn2 cons_prac urban urb_ro ov_mann tile sep vfs grww bmp\n"
    ),
    "plant.ini": (
        "pcom_name plt_cnt rot_yr_ini plt_name lc_status lai_init bm_init phu_init plnt_pop "
        "yrs_init rsd_init\n"
    ),
    "soils.sol": (
        "name nly hyd_grp dp_tot anion_excl perc_crk texture dp bd awc soil_k carbon clay silt "
        "sand rock alb usle_k ec caco3 ph\n"
    ),
    "management.sch": (
        "name numb_ops numb_auto op_typ mon day hu_sch op_data1 op_data2 op_data3\n"
    ),
    "weather-sta.cli": "name wgn pcp tmp slr hmd wnd pet atmo_dep\n",
}


# The file each file.cio slot names by default, by section and slot order
# (``input_file_module.f90``, 61.0.2.61). The weather path and out_path lines
# hold folders, not files.
CIO_SLOT_DEFAULTS: Final[dict[str, tuple[str, ...]]] = {
    "simulation": ("time.sim", "print.prt", "object.prt", "object.cnt", "constituents.cs"),
    "basin": ("codes.bsn", "parameters.bsn"),
    "climate": (
        "weather-sta.cli",
        "weather-wgn.cli",
        "pet.cli",
        "pcp.cli",
        "tmp.cli",
        "slr.cli",
        "hmd.cli",
        "wnd.cli",
        "atmodep.cli",
    ),
    "connect": (
        "hru.con",
        "hru-lte.con",
        "rout_unit.con",
        "gwflow.con",
        "aquifer.con",
        "aquifer2d.con",
        "channel.con",
        "reservoir.con",
        "recall.con",
        "exco.con",
        "delratio.con",
        "outlet.con",
        "chandeg.con",
    ),
    "channel": (
        "initial.cha",
        "channel.cha",
        "hydrology.cha",
        "sediment.cha",
        "nutrients.cha",
        "channel-lte.cha",
        "hyd-sed-lte.cha",
        "temperature.cha",
    ),
    "reservoir": (
        "initial.res",
        "reservoir.res",
        "hydrology.res",
        "sediment.res",
        "nutrients.res",
        "weir.res",
        "wetland.wet",
        "hydrology.wet",
    ),
    "routing_unit": ("rout_unit.def", "rout_unit.ele", "rout_unit.rtu", "rout_unit.dr"),
    "hru": ("hru-data.hru", "hru-lte.hru"),
    "exco": (
        "exco.exc",
        "exco_om.exc",
        "exco_pest.exc",
        "exco_path.exc",
        "exco_hmet.exc",
        "exco_salt.exc",
    ),
    "recall": ("recall.rec",),
    "dr": ("delratio.del", "dr_om.del", "dr_pest.del", "dr_path.del", "dr_hmet.del", "dr_salt.del"),
    "aquifer": ("initial.aqu", "aquifer.aqu"),
    "herd": ("animal.hrd", "herd.hrd", "ranch.hrd"),
    "water_rights": ("water_allocation.wro", "element.wro", "water_rights.wro"),
    "link": ("chan-surf.lin", "aqu_cha.lin"),
    "hydrology": ("hydrology.hyd", "topography.hyd", "field.fld"),
    "structural": (
        "tiledrain.str",
        "septic.str",
        "filterstrip.str",
        "grassedww.str",
        "bmpuser.str",
    ),
    "hru_parm_db": (
        "plants.plt",
        "fertilizer.frt",
        "tillage.til",
        "pesticide.pes",
        "pathogens.pth",
        "metals.mtl",
        "salt.slt",
        "urban.urb",
        "septic.sep",
        "snow.sno",
    ),
    "ops": ("harv.ops", "graze.ops", "irr.ops", "chem_app.ops", "fire.ops", "sweep.ops"),
    "lum": ("landuse.lum", "management.sch", "cntable.lum", "cons_practice.lum", "ovn_table.lum"),
    "chg": (
        "cal_parms.cal",
        "calibration.cal",
        "codes.sft",
        "wb_parms.sft",
        "water_balance.sft",
        "ch_sed_budget.sft",
        "ch_sed_parms.sft",
        "plant_parms.sft",
        "plant_gro.sft",
    ),
    "init": (
        "plant.ini",
        "soil_plant.ini",
        "om_water.ini",
        "pest_hru.ini",
        "pest_water.ini",
        "path_hru.ini",
        "path_water.ini",
        "hmet_hru.ini",
        "hmet_water.ini",
        "salt_hru.ini",
        "salt_water.ini",
    ),
    "soils": ("soils.sol", "nutrients.sol", "soils_lte.sol"),
    "decision_table": ("lum.dtl", "res_rel.dtl", "scen_lu.dtl", "flo_con.dtl"),
    "regions": (
        "ls_unit.ele",
        "ls_unit.def",
        "ls_reg.ele",
        "ls_reg.def",
        "ls_cal.reg",
        "ch_catunit.ele",
        "ch_catunit.def",
        "ch_reg.def",
        "aqu_catunit.ele",
        "aqu_catunit.def",
        "aqu_reg.def",
        "res_catunit.ele",
        "res_catunit.def",
        "res_reg.def",
        "rec_catunit.ele",
        "rec_catunit.def",
        "rec_reg.def",
    ),
}


def default_text(name: str) -> str | None:
    """The file SWAT+ effectively reads when ``name`` is missing, or None if not covered."""
    body = DEFAULT_TEXTS.get(name)
    return None if body is None else _TITLE.format(name=name) + "\n" + body


__all__ = ["CIO_SLOT_DEFAULTS", "DEFAULT_TEXTS", "default_text"]
