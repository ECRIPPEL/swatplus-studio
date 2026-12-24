"""Tests for what every run of a batch keeps of the printed outputs (``swatplus_studio.runner.keep``)."""

from __future__ import annotations

from pathlib import Path

import pytest

from swatplus_studio.calibration.outputs import RunOutputs
from swatplus_studio.runner.keep import KEEPABLE, KeptOutput, check_kept, read_kept


def _write_output(path: Path, columns: tuple[str, ...], rows: list[dict[str, object]]) -> None:
    """A SWAT+ output file: title, header, units, then the rows (0 where a row gives no value)."""
    lines = ["title: written by the test", "  ".join(columns), "  ".join("mm" for _ in columns)]
    for row in rows:
        lines.append("  ".join(str(row.get(c, 0)) for c in columns))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _day(name: str, day: int, flo_out: float) -> dict[str, object]:
    return {
        "jday": day,
        "mon": 1,
        "day": day,
        "yr": 1993,
        "unit": int(name[3:]),
        "gis_id": 1,
        "name": name,
        "flo_out": flo_out,
        "flo_in": 9.0,
    }


def test_a_run_keeps_the_chosen_variables_of_the_chosen_objects(tmp_path: Path) -> None:
    columns = KEEPABLE["channel_sd"].columns
    _write_output(
        tmp_path / "channel_sdmorph_day.txt",
        columns,
        [
            _day("cha01", 1, 1.5),
            _day("cha02", 1, 2.5),
            _day("cha01", 2, 1.25),
            _day("cha02", 2, 2.25),
        ],
    )
    kept = KeptOutput(
        name="channel_sd", steps=("daily",), variables=("flo_out",), objects=("cha02",)
    )
    tables = read_kept(tmp_path, [kept])
    table = tables["channel_sdmorph_day"]
    assert list(table.columns) == ["date", "name", "flo_out"]
    assert table["date"].tolist() == ["1993-01-01", "1993-01-02"]
    assert table["name"].tolist() == ["cha02", "cha02"]
    assert table["flo_out"].tolist() == [2.5, 2.25]
    everything = read_kept(tmp_path, [KeptOutput(name="channel_sd", steps=("daily",))])
    frame = everything["channel_sdmorph_day"]
    assert len(frame) == 4 and set(KEEPABLE["channel_sd"].variables) <= set(frame.columns)


def test_the_average_annual_file_has_no_date(tmp_path: Path) -> None:
    columns = KEEPABLE["aquifer"].columns
    _write_output(
        tmp_path / "aquifer_aa.txt",
        columns,
        [
            {
                "jday": 365,
                "mon": 12,
                "day": 31,
                "yr": 1997,
                "unit": 1,
                "gis_id": 11,
                "name": "aqu011",
                "flo_cha": 12.5,
            }
        ],
    )
    (table,) = read_kept(
        tmp_path, [KeptOutput(name="aquifer", steps=("avann",), variables=("flo_cha",))]
    ).values()
    assert list(table.columns) == ["name", "flo_cha"]
    assert table.iloc[0].tolist() == ["aqu011", 12.5]


def test_a_kept_file_the_run_did_not_write_is_left_out(tmp_path: Path) -> None:
    (tmp_path / "basin_nb_aa.txt").write_text("not an output file\n", encoding="utf-8")
    kept = [
        KeptOutput(name="basin_wb", steps=("avann",)),
        KeptOutput(name="basin_nb", steps=("avann",)),
    ]
    assert read_kept(tmp_path, kept) == {}, "the run stays ok: what it keeps is extra"


def test_only_known_rows_and_variables_can_be_kept() -> None:
    check_kept([KeptOutput(name="basin_wb", steps=("avann",))])
    with pytest.raises(ValueError, match="cannot keep the region_wb"):
        check_kept([KeptOutput(name="region_wb", steps=("avann",))])
    with pytest.raises(ValueError, match="no variables"):
        check_kept([KeptOutput(name="basin_wb", steps=("avann",), variables=("nope",))])
    with pytest.raises(ValueError, match="kept twice"):
        check_kept([KeptOutput(name="basin_wb", steps=("avann",))] * 2)
    assert "plant_cov" not in KEEPABLE["hru_wb"].variables  # a label, not a variable
    assert "name" not in KEEPABLE["hru_wb"].variables


def test_kept_rows_are_printed_and_named_in_the_batch_only_when_there_are_some() -> None:
    plain = RunOutputs(gauges=(1,))
    assert "kept" not in plain.settings(), "earlier batches still resume"
    kept = RunOutputs(gauges=(1,), kept=(KeptOutput(name="hru_pw", steps=("monthly", "avann")),))
    assert kept.prints()["hru_pw"] == ["avann", "monthly"]
    assert kept.prints()["basin_wb"] == ["avann"]
    assert kept.settings()["kept"] == [
        {"name": "hru_pw", "steps": ["monthly", "avann"], "variables": None, "objects": None}
    ]
