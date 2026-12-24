"""Tests for ``swatplus_studio.parser.inputs.codes_bsn``."""

from __future__ import annotations

from pathlib import Path

import pytest

from swatplus_studio.diagnostics.drift import DriftRegistry
from swatplus_studio.parser._base import ParseError
from swatplus_studio.parser.inputs.codes_bsn import CodesBsn, parse_codes_bsn


def test_parse_minimal(minimal_project: Path) -> None:
    c = parse_codes_bsn(minimal_project / "codes.bsn")
    assert isinstance(c, CodesBsn)
    assert c.pet_file is None
    assert c.wq_file is None
    assert c.pet == 1
    assert c.swift_out == 1
    assert c.wq_cha == 1
    assert c.atmo_dep == "a"
    assert c.i_fpwet == 1
    assert c.gwflow == 0


def test_parse_uru(uru_project: Path) -> None:
    c = parse_codes_bsn(uru_project / "codes.bsn")
    # atmo_dep is always a single-char code in SWAT+ URU-style projects.
    assert len(c.atmo_dep) >= 1


def test_wrong_header_raises(tmp_path: Path) -> None:
    p = tmp_path / "codes.bsn"
    p.write_text(
        "codes.bsn: synthetic\n"
        "pet_file wq_file pet event crack swift_out sed_det rte_cha deg_cha "
        "wq_cha nostress cn c_fact carbon lapse uhyd sed_cha tiledrain wtable "
        "soil_p gampt atmo_dep stor_max i_fpwet NOPE\n"
        "null null 1 0 0 1 0 0 0 1 0 0 0 0 0 1 0 0 0 0 0 a 0 1 0\n"
    )
    with pytest.raises(ParseError, match=r"missing expected column\(s\) \['gwflow'\]"):
        parse_codes_bsn(p)


def test_wrong_column_count_raises(tmp_path: Path) -> None:
    p = tmp_path / "codes.bsn"
    p.write_text(
        "codes.bsn: synthetic\n"
        "pet_file wq_file pet event crack swift_out sed_det rte_cha deg_cha "
        "wq_cha nostress cn c_fact carbon lapse uhyd sed_cha tiledrain wtable "
        "soil_p gampt atmo_dep stor_max i_fpwet gwflow\n"
        "null null 1 0 0 1 0 0 0 1 0 0 0 0 0 1 0 0 0 0 0 a 0 1\n"  # 24, need 25
    )
    with pytest.raises(ParseError, match=r"codes\.bsn value row"):
        parse_codes_bsn(p)


def test_non_integer_switch_raises(tmp_path: Path) -> None:
    p = tmp_path / "codes.bsn"
    p.write_text(
        "codes.bsn: synthetic\n"
        "pet_file wq_file pet event crack swift_out sed_det rte_cha deg_cha "
        "wq_cha nostress cn c_fact carbon lapse uhyd sed_cha tiledrain wtable "
        "soil_p gampt atmo_dep stor_max i_fpwet gwflow\n"
        "null null XXX 0 0 1 0 0 0 1 0 0 0 0 0 1 0 0 0 0 0 a 0 1 0\n"
    )
    with pytest.raises(ParseError, match="expected integer for 'pet'"):
        parse_codes_bsn(p)


# SWAT+ Toolbox 3.0.4 labels slots 6/11/15/21 with older names; Fortran
# reads the row positionally (basin_read_cc.f90), so they are aliases.
_TOOLBOX_304 = (
    "codes.bsn: written by SWAT+ Toolbox 3.0.4\n"
    "pet_file wq_file pet event crack rtu_wq sed_det rte_cha deg_cha wq_cha "
    "rte_pest cn c_fact carbon baseflo uhyd sed_cha tiledrain wtable soil_p "
    "abstr_init atmo_dep stor_max i_fpwet gwflow\n"
    "null null 1 0 0 1 0 1 0 0 2 0 0 0 1 0 0 0 0 0 1 a 0 0 0\n"
)

# SWAT+ Editor v4.0.1 for rev 62: slot 24 is ``qual2e`` (Fortran renamed
# ``i_fpwet`` in 61.0.2) and ``idc_till`` is appended (61.0.2.61).
_EDITOR_V4 = (
    "codes.bsn: written by SWAT+ editor v4.0.1 for SWAT+ rev. 62\n"
    "pet_file wq_file pet event crack swift_out sed_det rte_cha deg_cha wq_cha "
    "nostress cn c_fact carbon lapse uhyd sed_cha tiledrain wtable soil_p "
    "gampt atmo_dep stor_max qual2e gwflow idc_till\n"
    "null null 1 0 0 1 0 0 0 1 0 0 0 2 0 1 0 0 0 0 0 a 0 1 0 3\n"
)


def test_toolbox_304_labels_are_aliases(tmp_path: Path) -> None:
    p = tmp_path / "codes.bsn"
    p.write_text(_TOOLBOX_304)
    with DriftRegistry() as reg:
        c = parse_codes_bsn(p)
    assert c.swift_out == 1
    assert c.nostress == 2
    assert c.lapse == 1
    assert c.gampt == 1
    assert c.idc_till is None
    assert reg.all() == ()


def test_editor_v4_rev62_header(tmp_path: Path) -> None:
    p = tmp_path / "codes.bsn"
    p.write_text(_EDITOR_V4)
    with DriftRegistry() as reg:
        c = parse_codes_bsn(p)
    assert c.i_fpwet == 1  # read from the ``qual2e`` column
    assert c.carbon == 2
    assert c.idc_till == 3
    assert reg.all() == ()


def test_unknown_extra_column_is_drift(tmp_path: Path) -> None:
    p = tmp_path / "codes.bsn"
    p.write_text(
        _EDITOR_V4.replace("idc_till\n", "idc_till new_sw\n").replace(" 0 3\n", " 0 3 7\n")
    )
    with DriftRegistry() as reg:
        c = parse_codes_bsn(p)
    assert c.idc_till == 3
    (drift,) = reg.all()
    assert (drift.file, drift.column, drift.observed) == ("codes.bsn", "new_sw", "7")
    assert drift.category == "unknown_column"
