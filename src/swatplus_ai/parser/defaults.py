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

_TITLE: Final = "{name}: missing, SWAT+ defaults used by SWAT+ai"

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


def default_text(name: str) -> str | None:
    """The file SWAT+ effectively reads when ``name`` is missing, or None if not covered."""
    body = DEFAULT_TEXTS.get(name)
    return None if body is None else _TITLE.format(name=name) + "\n" + body


__all__ = ["DEFAULT_TEXTS", "default_text"]
