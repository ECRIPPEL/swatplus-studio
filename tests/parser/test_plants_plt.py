"""Tests for the ``plants.plt`` parser."""

from __future__ import annotations

from pathlib import Path

from swatplus_studio.parser.inputs.plants_plt import _HEADER, parse_plants_plt


def _row(name: str, typ: str, days_mat: str, harv_idx: str) -> str:
    values = ["0.0"] * (len(_HEADER) - 1)
    values[0], values[1], values[3], values[5] = typ, "temp_gro", days_mat, harv_idx
    return "  ".join([name, *values[:-1], "a plant"]) + "\n"


def test_reads_the_fields_the_rules_use(tmp_path: Path) -> None:
    path = tmp_path / "plants.plt"
    path.write_text(
        "plants.plt: written by SWAT+ editor\n"
        + "  ".join(_HEADER)
        + "\n"
        + _row("wwht", "cold_annual", "160.0", "0.4")
        + _row("pmil", "perennial", "0.0", "0.02"),
        encoding="utf-8",
    )
    plants = parse_plants_plt(path)
    assert [r.name for r in plants.rows] == ["wwht", "pmil"]
    wheat = plants.by_name("wwht")
    assert wheat is not None
    assert (wheat.plnt_typ, wheat.days_mat, wheat.harv_idx) == ("cold_annual", 160.0, 0.4)
