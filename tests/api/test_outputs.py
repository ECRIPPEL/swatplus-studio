"""Tests for the model outputs the Evaluation screen plots (``swatplus_studio.api.outputs``)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from swatplus_studio.api.outputs import output_files, output_series
from swatplus_studio.parser.txtinout import TxtInOutProject
from tests.parser._series_files import channel_sdmorph_day

FIXTURE = Path(__file__).parents[1] / "fixtures" / "txtinout_minimal"


@pytest.fixture
def project(tmp_path: Path) -> TxtInOutProject:
    folder = Path(shutil.copytree(FIXTURE, tmp_path / "TxtInOut"))
    channel_sdmorph_day(folder, days=4)
    return TxtInOutProject.read(folder)


def test_the_printed_outputs_with_their_variables_and_objects(project: TxtInOutProject) -> None:
    (channels,) = output_files(project)
    assert (channels["name"], channels["label"], channels["step"]) == (
        "channel_sdmorph_day",
        "Channels (SWAT-DEG) · daily",
        "daily",
    )
    assert channels["objects"] == [row.name for row in project.chandeg_con.rows]  # type: ignore[union-attr]
    variables = {v["name"]: v["unit"] for v in channels["variables"]}
    assert "flo_out" in variables and "name" not in variables and "yr" not in variables


def test_one_variable_of_some_objects_by_date(project: TxtInOutProject) -> None:
    rows = output_series(project, "channel_sdmorph_day", "flo_out", ["cha001", "cha002"])
    assert [r["date"] for r in rows] == ["1980-01-01", "1980-01-02", "1980-01-03", "1980-01-04"]
    assert set(rows[0]) == {"date", "cha001", "cha002"}
    assert all(isinstance(r["cha001"], float) for r in rows)


@pytest.mark.parametrize(
    ("file", "variable", "objects", "message"),
    [
        ("sd_chanbud_day", "flo_out", ["cha001"], "unknown output"),
        ("channel_sdmorph_mon", "flo_out", ["cha001"], "printed no"),
        ("channel_sdmorph_day", "flo_out", [], "at least one object"),
        ("channel_sdmorph_day", "flo_out", [f"cha{i:03d}" for i in range(1, 14)], "at most 12"),
        ("channel_sdmorph_day", "yr", ["cha001"], "not a variable"),
        ("channel_sdmorph_day", "nope", ["cha001"], "unknown variable"),
        ("channel_sdmorph_day", "flo_out", ["cha999"], "unknown object"),
    ],
)
def test_bad_requests_say_what_is_wrong(
    project: TxtInOutProject, file: str, variable: str, objects: list[str], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        output_series(project, file, variable, objects)


def test_the_outputs_through_the_api(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    import swatplus_studio.api.server as server

    folder = Path(shutil.copytree(FIXTURE, tmp_path / "TxtInOut"))
    channel_sdmorph_day(folder, days=3)
    client = TestClient(server.create_app(folder))
    (channels,) = client.get("/api/outputs").json()
    assert channels["name"] == "channel_sdmorph_day"
    res = client.get(
        "/api/outputs/series",
        params={"file": "channel_sdmorph_day", "variable": "flo_out", "objects": "cha001,cha003"},
    )
    assert res.status_code == 200, res.text
    assert [sorted(r) for r in res.json()] == [["cha001", "cha003", "date"]] * 3
    bad = client.get(
        "/api/outputs/series",
        params={"file": "channel_sdmorph_day", "variable": "flo_out", "objects": "cha999"},
    )
    assert bad.status_code == 422 and "unknown object" in bad.json()["detail"]


def test_balance_files_whose_rows_stop_before_the_text_labels(tmp_path: Path) -> None:
    """Basin and landscape-unit rows stop before ``plant_cov`` / ``mgt_ops`` of their header."""
    from datetime import date

    from swatplus_studio.parser.outputs.basin_wb_aa import COLUMNS as WB
    from tests.parser._series_files import CHANNELS, rows_for, write_txt

    folder = Path(shutil.copytree(FIXTURE, tmp_path / "TxtInOut"))
    months = [date(2001, m, 1) for m in (1, 2, 3)]
    rows = rows_for(months, CHANNELS[:1], WB)  # 49 tokens: no plant_cov / mgt_ops values
    write_txt(folder / "basin_wb_mon.txt", (*WB, "plant_cov", "mgt_ops"), rows,
              units=["mm"] * (len(WB) - 7))  # fmt: skip
    project = TxtInOutProject.read(folder)
    (basin,) = [f for f in output_files(project) if f["name"] == "basin_wb_mon"]
    assert basin["label"] == "Basin, water balance · monthly"
    assert basin["objects"] == ["cha001"]  # named by the file itself
    units = {v["name"]: v["unit"] for v in basin["variables"]}
    assert units["precip"] == "mm" and "plant_cov" not in units
    series = output_series(project, "basin_wb_mon", "precip", ["cha001"])
    assert len(series) == 3 and all(isinstance(r["cha001"], float) for r in series)
