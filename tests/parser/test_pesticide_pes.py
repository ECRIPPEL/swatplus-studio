"""Tests for ``swatplus_studio.parser.inputs.pesticide_pes``."""

from __future__ import annotations

from pathlib import Path

import pytest

from swatplus_studio.diagnostics.drift import DriftRegistry
from swatplus_studio.parser._base import ParseError
from swatplus_studio.parser.inputs.pesticide_pes import PesticidePes, parse_pesticide_pes

_BASELINE_HEADER = (
    "name soil_ads frac_wash hl_foliage hl_soil solub aq_hlife aq_volat mol_wt "
    "aq_resus aq_settle ben_act_dep ben_bury ben_hlife description"
)
_BASELINE_ROW = "245-tp 2600 0.4 5 20 2.5 0.007 0.00001 0.1 0.002 0.5 0.3 0.002 0.05 Silvex_Amine"


def test_parse_minimal(minimal_project: Path) -> None:
    p = parse_pesticide_pes(minimal_project / "pesticide.pes")
    assert isinstance(p, PesticidePes)
    assert len(p.rows) == 2
    first = p.by_name("245-tp")
    assert first is not None
    assert first.soil_ads == pytest.approx(2600.0)
    assert first.solub == pytest.approx(2.5)
    assert first.description == "Silvex_Amine"
    assert p.rows[1].description is None


def test_missing_required_column_raises(tmp_path: Path) -> None:
    p = tmp_path / "pesticide.pes"
    p.write_text(
        "pesticide.pes: synthetic\n"
        "name NOPE frac_wash hl_foliage hl_soil solub aq_hlife aq_volat mol_wt "
        "aq_resus aq_settle ben_act_dep ben_bury ben_hlife description\n"
        "245-tp 2600 0.4 5 20 2.5 0.007 0.00001 0.1 0.002 0.5 0.3 0.002 0.05 desc\n"
    )
    with pytest.raises(ParseError, match="missing expected column"):
        parse_pesticide_pes(p)


def test_too_few_tokens_raises(tmp_path: Path) -> None:
    p = tmp_path / "pesticide.pes"
    p.write_text(f"pesticide.pes: synthetic\n{_BASELINE_HEADER}\n245-tp 2600 0.4 5 20 2.5\n")
    with pytest.raises(ParseError, match="expected at least 14 tokens"):
        parse_pesticide_pes(p)


def test_baseline_header_records_no_drift(tmp_path: Path) -> None:
    p = tmp_path / "pesticide.pes"
    p.write_text(f"pesticide.pes: synthetic\n{_BASELINE_HEADER}\n{_BASELINE_ROW}\n")
    with DriftRegistry() as reg:
        parse_pesticide_pes(p)
    assert reg.all() == ()


_ROW_13 = "245-tp 2600 0.4 5 20 2.5 0.007 0.00001 0.1 0.002 0.5 0.3 0.002 0.05"


def test_pl_uptake_is_a_known_column(tmp_path: Path) -> None:
    """``pl_uptake`` (field 15 of ``pesticide_db`` from 61.0.1) between ``ben_hlife`` and ``description``."""
    p = tmp_path / "pesticide.pes"
    header = _BASELINE_HEADER.replace("ben_hlife description", "ben_hlife pl_uptake description")
    p.write_text(f"pesticide.pes: synthetic\n{header}\n{_ROW_13} 0.01 Silvex_Amine\n")

    with DriftRegistry() as reg:
        parsed = parse_pesticide_pes(p)

    row = parsed.by_name("245-tp")
    assert row is not None
    assert row.ben_hlife == pytest.approx(0.05)
    assert row.pl_uptake == pytest.approx(0.01)
    assert (row.harvest_sink, row.resistance_n) == (None, None)
    assert row.description == "Silvex_Amine"
    assert reg.all() == ()


def test_rev62_columns_are_known(tmp_path: Path) -> None:
    """62.0.1 adds ``harvest_sink`` and ``resistance_n`` before ``descrip``."""
    p = tmp_path / "pesticide.pes"
    header = _BASELINE_HEADER.replace(
        "ben_hlife description", "ben_hlife pl_uptake harvest_sink resistance_n description"
    )
    p.write_text(f"pesticide.pes: synthetic\n{header}\n{_ROW_13} 0.01 1.0 0.5 Silvex_Amine\n")

    with DriftRegistry() as reg:
        row = parse_pesticide_pes(p).rows[0]

    assert (row.pl_uptake, row.harvest_sink, row.resistance_n) == (0.01, 1.0, 0.5)
    assert row.description == "Silvex_Amine"
    assert reg.all() == ()


def test_the_minimal_fixture_has_no_plant_uptake(minimal_project: Path) -> None:
    row = parse_pesticide_pes(minimal_project / "pesticide.pes").rows[0]
    assert row.pl_uptake is None


def test_malformed_float_in_known_column_raises(tmp_path: Path) -> None:
    """Guardrail: permissive mode only accepts EXTRA columns, not BAD values."""
    p = tmp_path / "pesticide.pes"
    bad_row = "245-tp NOT_A_NUMBER 0.4 5 20 2.5 0.007 0.00001 0.1 0.002 0.5 0.3 0.002 0.05 desc"
    p.write_text(f"pesticide.pes: synthetic\n{_BASELINE_HEADER}\n{bad_row}\n")
    with pytest.raises(ParseError, match="expected float for 'soil_ads'"):
        parse_pesticide_pes(p)
