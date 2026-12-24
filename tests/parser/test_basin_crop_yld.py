"""Tests for ``basin_crop_yld_yr.txt`` and the files_out.out listing mark."""

from __future__ import annotations

from pathlib import Path

import pytest

from swatplus_studio.parser.outputs import OutputParseError, OutputsNamespace, parse_basin_crop_yld

TITLE = " basin SWAT+ 61.0.2        MODULAR Rev 2025.61.0.2\n"
HEADER = "       year     plant_no   plant_name       harv_area(ha)    yld(t)         yld(t/ha)\n"
ROWS = (
    "        1976           1 frse              0.0000000E+00  0.0000000E+00  0.0000000E+00\n"
    "        1976           2 corn               395468.8       2914826.       7.370559\n"
    "        1976           3 onio               212024.6      0.0000000E+00  0.0000000E+00\n"
)


def _write(folder: Path, body: str = TITLE + HEADER + ROWS) -> Path:
    path = folder / "basin_crop_yld_yr.txt"
    path.write_text(body, encoding="utf-8")
    return path


def test_parses_rows_and_types(tmp_path: Path) -> None:
    frame = parse_basin_crop_yld(_write(tmp_path))
    assert list(frame.columns) == [
        "year", "plant_no", "plant_name", "harv_area_ha", "yield_t", "yield_t_ha",
    ]  # fmt: skip
    assert frame["plant_name"].tolist() == ["frse", "corn", "onio"]
    assert frame.loc[1, "yield_t"] == pytest.approx(2914826.0)
    assert frame.loc[2, "harv_area_ha"] == pytest.approx(212024.6)
    assert frame["year"].dtype.kind == "i"
    assert "MODULAR Rev 2025.61.0.2" in frame.attrs["title"]


def test_bad_header_and_rows_name_the_line(tmp_path: Path) -> None:
    with pytest.raises(OutputParseError, match=":2:"):
        parse_basin_crop_yld(_write(tmp_path, TITLE + "jday mon\n" + ROWS))
    with pytest.raises(OutputParseError, match=":4: expected 6 fields, found 5"):
        parse_basin_crop_yld(
            _write(tmp_path, TITLE + HEADER + "1976 1 frse 0.0 0.0 0.0\n1976 2 corn 1 2\n")
        )
    with pytest.raises(OutputParseError, match=":3: unreadable value"):
        parse_basin_crop_yld(_write(tmp_path, TITLE + HEADER + "1976 x frse 0.0 0.0 0.0\n"))


@pytest.mark.parametrize(
    ("files_out", "expected"),
    [
        (None, None),
        ("BASIN_CROP_YLD            basin_crop_yld_yr.txt\n", True),
        ("BASIN_WB                  basin_wb_aa.txt\n", False),
    ],
)
def test_outputs_mark_files_the_last_run_did_not_list(
    tmp_path: Path, files_out: str | None, expected: bool | None
) -> None:
    _write(tmp_path)
    if files_out is not None:
        (tmp_path / "files_out.out").write_text(
            " files_out.out title\n" + files_out, encoding="utf-8"
        )
    frame = OutputsNamespace.read(tmp_path).basin_crop_yld_yr
    assert frame is not None
    assert frame.attrs["listed_in_files_out"] is expected
