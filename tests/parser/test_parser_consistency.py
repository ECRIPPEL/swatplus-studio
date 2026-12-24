"""Cross-parser rules shared through :mod:`swatplus_studio.parser._base`.

- input files decode as UTF-8, falling back to cp1252 with a drift;
- declared record counts are trusted the way the SWAT+ readers trust them;
- pydantic range checks surface as ``ParseError`` with path and line;
- the literal ``null`` in an optional text field means ``None``;
- "name + values + description" tables share one permissive header rule.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from swatplus_studio.diagnostics.drift import DriftRegistry
from swatplus_studio.parser._base import DECLARED_COUNT_COLUMN, ParseError
from swatplus_studio.parser.inputs.cal_parms_cal import parse_cal_parms_cal
from swatplus_studio.parser.inputs.cons_practice_lum import parse_cons_practice_lum
from swatplus_studio.parser.inputs.fertilizer_frt import parse_fertilizer_frt
from swatplus_studio.parser.inputs.hyd_sed_lte_cha import parse_hyd_sed_lte_cha
from swatplus_studio.parser.inputs.management_sch import parse_management_sch
from swatplus_studio.parser.inputs.plant_ini import parse_plant_ini
from swatplus_studio.parser.inputs.res_rel_dtl import parse_res_rel_dtl
from swatplus_studio.parser.inputs.soils_sol import parse_soils_sol
from swatplus_studio.parser.inputs.water_balance_sft import parse_water_balance_sft
from swatplus_studio.parser.inputs.weather_wgn_cli import parse_weather_wgn_cli
from swatplus_studio.parser.outputs.hru_wb_aa import parse_hru_wb_aa

_FRT_HEADER = "name min_n min_p org_n org_p nh3_n pathogens description\n"

# --- encoding -------------------------------------------------------------


def test_cp1252_input_decodes_with_drift(tmp_path: Path) -> None:
    p = tmp_path / "fertilizer.frt"
    p.write_bytes(
        b"fertilizer.frt: saved by a Windows tool\n"
        + _FRT_HEADER.encode()
        + "urea 0.46 0 0 0 1.0 null Adubação\n".encode("cp1252")
    )
    with DriftRegistry() as reg:
        f = parse_fertilizer_frt(p)
    assert f.rows[0].description == "Adubação"
    (drift,) = reg.all()
    assert drift.file == "fertilizer.frt"
    assert drift.column == "<encoding>"
    assert drift.category == "spec_compliant"
    assert drift.observed == "cp1252 (first non-UTF-8 byte on line 3)"


def test_utf8_input_records_no_encoding_drift(tmp_path: Path) -> None:
    p = tmp_path / "fertilizer.frt"
    p.write_text("t\n" + _FRT_HEADER + "urea 0.46 0 0 0 1.0 null Adubação\n", encoding="utf-8")
    with DriftRegistry() as reg:
        f = parse_fertilizer_frt(p)
    assert f.rows[0].description == "Adubação"
    assert reg.all() == ()


def test_undecodable_input_is_parse_error(tmp_path: Path) -> None:
    """0x81 is invalid UTF-8 and unassigned in cp1252."""
    p = tmp_path / "fertilizer.frt"
    p.write_bytes(b"t\n" + _FRT_HEADER.encode() + b"urea 0.46 0 0 0 1.0 null bad\x81\n")
    with pytest.raises(ParseError, match="not UTF-8 or cp1252 text") as exc:
        parse_fertilizer_frt(p)
    assert exc.value.path == p
    assert exc.value.line_no == 3


# --- declared counts ------------------------------------------------------

_WB_SFT = (
    "water_balance.sft: synthetic\n"
    "1\n"
    "name num\n"
    "basin 1\n"
    "name surq_rto latq_rto perc_rto et_rto tileq_rto pet sed wyr bfr solp\n"
    "basin 18.1 0.0 33.8 48.1 0.0 60.0 0.0 0.0 0.0 0.0\n"
)


def test_group_after_declared_count_is_drift(tmp_path: Path) -> None:
    """Before, the second group was silently dropped; SWAT+ ignores it too."""
    p = tmp_path / "water_balance.sft"
    p.write_text(_WB_SFT + "north 1\n" + _WB_SFT.splitlines(keepends=True)[-2] + "north 1 2 3\n")
    with DriftRegistry() as reg:
        w = parse_water_balance_sft(p)
    assert [g.name for g in w.groups] == ["basin"]
    (drift,) = reg.all()
    assert drift.file == "water_balance.sft"
    assert drift.column == DECLARED_COUNT_COLUMN
    assert drift.category == "user_invalid"
    assert drift.observed == "3 line(s) after the 1 declared groups, from line 7"
    assert "lcu_read_softcal.f90" in drift.source_ref


def test_fewer_groups_than_declared_raises(tmp_path: Path) -> None:
    p = tmp_path / "water_balance.sft"
    p.write_text(_WB_SFT.replace("\n1\n", "\n2\n", 1))
    with pytest.raises(ParseError, match="declared 2 groups, but the file ends after 1") as exc:
        parse_water_balance_sft(p)
    assert exc.value.line_no == 2


def test_negative_count_raises(tmp_path: Path) -> None:
    p = tmp_path / "water_balance.sft"
    p.write_text(_WB_SFT.replace("\n1\n", "\n-1\n", 1))
    with pytest.raises(ParseError, match="group count must be >= 0"):
        parse_water_balance_sft(p)


def test_row_after_declared_count_is_drift(tmp_path: Path) -> None:
    """Before, a row past the count raised; now it is drift, as SWAT+ skips it."""
    p = tmp_path / "cal_parms.cal"
    p.write_text(
        "cal_parms.cal: synthetic\n1\nname obj_typ abs_min abs_max units\n"
        "cn2 hru 35.0 95.0 null\nesco hru 0.0 1.0 null\n"
    )
    with DriftRegistry() as reg:
        c = parse_cal_parms_cal(p)
    assert [r.name for r in c.rows] == ["cn2"]
    (drift,) = reg.all()
    assert (drift.file, drift.column) == ("cal_parms.cal", DECLARED_COUNT_COLUMN)


# --- pydantic range checks ------------------------------------------------


def test_management_month_out_of_range_is_parse_error(tmp_path: Path) -> None:
    p = tmp_path / "management.sch"
    p.write_text(
        "management.sch: synthetic\n"
        "name numb_ops numb_auto op_typ mon day hu_sch op_data1 op_data2 op_data3\n"
        "soyb_rot 1 0\n"
        "plnt 13 20 0 soyb null 0\n"
    )
    with pytest.raises(ParseError, match="mon") as exc:
        parse_management_sch(p)
    assert exc.value.path == p
    assert exc.value.line_no == 4


def test_management_negative_op_count_is_parse_error(tmp_path: Path) -> None:
    p = tmp_path / "management.sch"
    p.write_text(
        "management.sch: synthetic\n"
        "name numb_ops numb_auto op_typ mon day hu_sch op_data1 op_data2 op_data3\n"
        "soyb_rot -1 0\n"
    )
    with pytest.raises(ParseError, match="numb_ops") as exc:
        parse_management_sch(p)
    assert exc.value.line_no == 3


def test_soil_without_layers_is_parse_error(tmp_path: Path) -> None:
    p = tmp_path / "soils.sol"
    p.write_text(
        "soils.sol: synthetic\n"
        "name nly hyd_grp dp_tot anion_excl perc_crk texture dp bd awc soil_k carbon "
        "clay silt sand rock alb usle_k ec caco3 ph\n"
        "sandy 0 B 1500 0.5 0.5 loam\n"
    )
    with pytest.raises(ParseError, match="nly") as exc:
        parse_soils_sol(p)
    assert exc.value.line_no == 3


def test_plant_community_negative_rotation_year_is_parse_error(tmp_path: Path) -> None:
    p = tmp_path / "plant.ini"
    p.write_text(
        "plant.ini: synthetic\n"
        "pcom_name plt_cnt rot_yr_ini plt_name lc_status lai_init bm_init phu_init "
        "plnt_pop yrs_init rsd_init\n"
        "frse_comm 0 -1\n"
    )
    with pytest.raises(ParseError, match="rot_yr_ini") as exc:
        parse_plant_ini(p)
    assert exc.value.line_no == 3


def test_wgn_negative_rain_years_is_parse_error(tmp_path: Path) -> None:
    month = "24.5 15.0 3.4 2.3 176.0 13.9 1.8 0.28 0.51 11.5 29.2 20.2 17.3 2.3\n"
    p = tmp_path / "weather-wgn.cli"
    p.write_text(
        "weather-wgn.cli: synthetic\n"
        "wgn001 -26.9 -50.6 1067.0 -3\n"
        "tmp_max_ave tmp_min_ave tmp_max_sd tmp_min_sd pcp_ave pcp_sd pcp_skew wet_dry "
        "wet_wet pcp_days pcp_hhr slr_ave dew_ave wnd_ave\n" + month * 12
    )
    with pytest.raises(ParseError, match="rain_yrs") as exc:
        parse_weather_wgn_cli(p)
    assert exc.value.line_no == 2


# --- literal null ---------------------------------------------------------


def test_null_description_is_none(tmp_path: Path) -> None:
    """Before, 14 parsers kept the string ``"null"`` here."""
    p = tmp_path / "fertilizer.frt"
    p.write_text("t\n" + _FRT_HEADER + "urea 0.46 0 0 0 1.0 null null\n")
    assert parse_fertilizer_frt(p).rows[0].description is None


def test_null_object_in_decision_table_is_none(tmp_path: Path) -> None:
    p = tmp_path / "res_rel.dtl"
    p.write_text(
        "res_rel.dtl: synthetic\n1\n"
        "name conds alts acts\n"
        "flood 1 1 1\n"
        "var obj obj_num lim_var lim_op lim_const alt1\n"
        "month null 0 null - 5.0 >\n"
        "act_typ obj obj_num name option const const2 fp outcome\n"
        "release res 0 below_principal days 1000.0 0.0 null y\n"
    )
    t = parse_res_rel_dtl(p).tables[0]
    assert t.conditions[0].obj is None
    assert t.actions[0].obj == "res"


def test_null_management_label_in_output_is_missing(minimal_project: Path, tmp_path: Path) -> None:
    lines = (minimal_project / "hru_wb_aa.txt").read_text().splitlines(keepends=True)
    p = tmp_path / "hru_wb_aa.txt"
    p.write_text("".join(lines[:3]) + lines[3].replace("default", "null"))
    df = parse_hru_wb_aa(p)
    assert df["plant_cov"].tolist() == ["agrl"]
    assert pd.isna(df["mgt_ops"].iloc[0])


# --- description tables ---------------------------------------------------


def test_former_strict_table_tolerates_extra_column(tmp_path: Path) -> None:
    p = tmp_path / "cons_practice.lum"
    p.write_text(
        "cons_practice.lum: synthetic\n"
        "name usle_p new_col slp_len_max description\n"
        "up_down_slope 1.0 9 121.0 Up and down\n"
    )
    with DriftRegistry() as reg:
        c = parse_cons_practice_lum(p)
    row = c.rows[0]
    assert (row.usle_p, row.slp_len_max, row.description) == (1.0, 121.0, "Up and down")
    (drift,) = reg.all()
    assert (drift.file, drift.column, drift.observed) == ("cons_practice.lum", "new_col", "9")


def test_column_after_description_is_rejected(tmp_path: Path) -> None:
    header = (
        "name order wd dp slp len mann k erod_fact cov_fact sinu eq_slp d50 clay carbon "
        "dry_bd side_slp bankfull_flo fps fpn n_conc p_conc p_bio description extra\n"
    )
    p = tmp_path / "hyd-sed-lte.cha"
    p.write_text("t\n" + header)
    with pytest.raises(ParseError, match="'description' must be the last header column"):
        parse_hyd_sed_lte_cha(p)
