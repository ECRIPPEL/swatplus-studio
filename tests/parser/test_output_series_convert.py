"""Header-only reader and parquet conversion of daily / monthly output series."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from swatplus_studio.parser.outputs import OutputSeries, SeriesAccessor, read_output_header
from swatplus_studio.parser.outputs._base import OutputParseError, reconcile_row
from swatplus_studio.parser.outputs._convert import convert_to_parquet
from swatplus_studio.parser.outputs.aquifer_aa import COLUMNS as AQUIFER_COLUMNS
from swatplus_studio.parser.outputs.channel_sd_aa import COLUMNS as CHANNEL_SD_COLUMNS
from swatplus_studio.parser.outputs.channel_sdmorph_aa import COLUMNS as SDMORPH_COLUMNS
from tests.parser._series_files import (
    AQUIFER,
    AQUIFERS,
    CHANNEL_SD,
    CHANNELS,
    SDMORPH,
    TITLE_61,
    channel_sdmorph_day,
    daily_dates,
    month_ends,
    rows_for,
    unit_label,
    write_txt,
)


def _series(path: Path, columns: tuple[str, ...] = SDMORPH_COLUMNS) -> OutputSeries:
    return OutputSeries(path, columns=columns, cache_dir=path.parent / "cache")


# --- header-only reader ----------------------------------------------------


def test_header_reader_never_reads_past_line_3(tmp_path: Path) -> None:
    path = channel_sdmorph_day(tmp_path)
    head = b"".join(path.read_bytes().splitlines(keepends=True)[:3])
    path.write_bytes(head + b"\xff\xfe not text at all \x80\x81\n" * 1000)
    header = read_output_header(path)
    assert header.title == TITLE_61
    assert header.header[:7] == ("jday", "mon", "day", "yr", "unit", "gis_id", "name")
    assert header.header.count("deg_btm") == 2
    assert len(header.units) == 26
    assert header.first_data_line == 4


@pytest.mark.parametrize("content", [b"", b"title\n", b"title\njday mon day\n"])
def test_header_reader_needs_three_lines(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "channel_sdmorph_day.txt"
    path.write_bytes(content)
    with pytest.raises(OutputParseError, match="expected at least 3") as exc:
        read_output_header(path)
    assert exc.value.line_no == 0


def test_header_reader_rejects_undecodable_header(tmp_path: Path) -> None:
    path = tmp_path / "channel_sdmorph_day.txt"
    path.write_bytes(b"title\njday mon \xff day\nunits\n")
    with pytest.raises(OutputParseError, match="not UTF-8") as exc:
        read_output_header(path)
    assert exc.value.line_no == 2


def test_header_reader_splits_csv_on_commas(tmp_path: Path) -> None:
    path = tmp_path / "aquifer_day.csv"
    path.write_bytes(b" t\r\n  jday,   mon, name           ,  flo\r\n      ,      ,      ,  mm\r\n")
    header = read_output_header(path)
    assert header.header == ("jday", "mon", "name", "flo")
    assert header.units == ("", "", "", "mm")


# --- shared row-width rule -------------------------------------------------


def test_reconcile_row_rules(tmp_path: Path) -> None:
    path = tmp_path / "x.txt"
    row = ["a", "b", "c"]
    assert (
        reconcile_row(row, header_width=3, data_width=3, scenario_tail=False, path=path, line_no=4)
        == row
    )
    padded = reconcile_row(
        ["a", "b"], header_width=3, data_width=2, scenario_tail=False, path=path, line_no=4
    )
    assert list(padded) == ["a", "b", None]
    with pytest.raises(OutputParseError, match=r"x\.txt:9: row has 4 token\(s\); expected 3"):
        reconcile_row(
            [*row, "d"], header_width=3, data_width=3, scenario_tail=False, path=path, line_no=9
        )


# --- conversion --------------------------------------------------------------


def test_conversion_reordered_header_with_unknown_column(tmp_path: Path) -> None:
    # 3 channels x 5 days; flo_out moved to the front of the physical block,
    # an unknown column inserted, deg_btm / deg_bank repeated as upstream.
    columns = [*SDMORPH[:7], "flo_out", "new_col", *[c for c in SDMORPH[7:] if c != "flo_out"]]
    rows = rows_for(daily_dates(date(1980, 1, 1), 5), CHANNELS, columns)
    path = write_txt(tmp_path / "channel_sdmorph_day.txt", columns, rows)
    dest = tmp_path / "out.parquet"

    result = convert_to_parquet(read_output_header(path), columns=SDMORPH_COLUMNS, dest=dest)

    assert result.rows == 15
    assert result.non_numeric_tokens == 0
    assert result.objects == ("cha001", "cha002", "cha003")
    assert (result.date_min, result.date_max) == (date(1980, 1, 1), date(1980, 1, 5))
    table = pq.read_table(dest)
    assert table.schema.names == ["date", *SDMORPH]  # canonical order, unknown column dropped
    assert table.schema.field("date").type == pa.date32()
    for name in ("jday", "mon", "day", "yr", "unit", "gis_id"):
        assert table.schema.field(name).type == pa.int32()
    assert pa.types.is_dictionary(table.schema.field("name").type)
    assert table.schema.field("flo_out").type == pa.float64()
    assert table.schema.field("deg_btm_2").type == pa.float64()
    df = table.to_pandas()
    assert sorted(set(df["date"])) == daily_dates(date(1980, 1, 1), 5)
    # Values follow names, not positions: flo_out = unit * 10 + day index.
    cha2 = df[df["name"] == "cha002"].sort_values("date")
    assert cha2["flo_out"].tolist() == [20.0, 21.0, 22.0, 23.0, 24.0]
    assert cha2["deg_btm_2"].tolist() == [9.2] * 5

    series = _series(path)
    assert series.unknown_columns == ("new_col",)
    assert "deg_btm_2" in series.columns and "new_col" not in series.columns


def test_conversion_in_small_batches_matches(tmp_path: Path) -> None:
    path = channel_sdmorph_day(tmp_path, days=7)
    header = read_output_header(path)
    whole = convert_to_parquet(header, columns=SDMORPH_COLUMNS, dest=tmp_path / "a.parquet")
    small = convert_to_parquet(
        header, columns=SDMORPH_COLUMNS, dest=tmp_path / "b.parquet", batch_rows=4
    )
    assert whole == small
    assert pq.ParquetFile(tmp_path / "b.parquet").num_row_groups == 6  # 21 rows / 4
    a = pq.read_table(tmp_path / "a.parquet").to_pylist()
    assert a == pq.read_table(tmp_path / "b.parquet").to_pylist()


def test_bad_row_width_names_path_and_line(tmp_path: Path) -> None:
    path = channel_sdmorph_day(tmp_path)
    lines = path.read_text(encoding="utf-8").splitlines()
    lines[7] += "  0.1000E+01"  # line 8 of the file
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with pytest.raises(
        OutputParseError, match=r"channel_sdmorph_day\.txt:8: row has 34 token\(s\); expected 33"
    ):
        _series(path).objects_present()


def test_blank_lines_are_skipped_and_line_numbers_kept(tmp_path: Path) -> None:
    path = channel_sdmorph_day(tmp_path)
    lines = path.read_text(encoding="utf-8").splitlines()
    lines[5:5] = ["", "   "]
    lines[9] = lines[9].rsplit(maxsplit=1)[0]  # line 10, after the two blanks
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with pytest.raises(OutputParseError, match=r"\.txt:10: row has 32 token"):
        _series(path).date_span()


def test_non_numeric_token_becomes_null_and_is_counted(tmp_path: Path) -> None:
    path = channel_sdmorph_day(tmp_path)
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    # Row of cha002 on 1980-01-01; flo_out is the 10th column.
    tokens = lines[4].split()
    assert tokens[6] == "cha002"
    tokens[9] = "***************"  # overflow asterisks
    tokens[10] = ".123457+100"  # E field with a 3-digit exponent: no letter
    lines[4] = "  ".join(tokens)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    series = _series(path)
    df = series.query(variables=["flo_out", "peakr"], objects=["cha002"])
    assert df["flo_out"].isna().tolist() == [True, False, False, False, False]
    assert df["peakr"].isna().sum() == 1
    meta = series._meta()
    assert meta.non_numeric_tokens == 2
    assert meta.rows == 15


def test_nan_token_stays_nan_not_counted(tmp_path: Path) -> None:
    path = channel_sdmorph_day(tmp_path)
    lines = path.read_text(encoding="utf-8").splitlines()
    tokens = lines[3].split()
    tokens[9] = "NaN"
    lines[3] = "  ".join(tokens)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    series = _series(path)
    df = series.query(variables=["flo_out"], objects=["cha001"])
    assert df["flo_out"].isna().tolist() == [True, False, False, False, False]
    assert series._meta().non_numeric_tokens == 0


def test_duplicate_name_on_one_date_raises(tmp_path: Path) -> None:
    path = channel_sdmorph_day(tmp_path)
    lines = path.read_text(encoding="utf-8").splitlines()
    lines[5] = lines[5].replace("cha003", "cha001")  # third row of 1980-01-01
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with pytest.raises(OutputParseError, match=r":6: object 'cha001' appears twice on 1980-01-01"):
        _series(path).objects_present()


def test_duplicate_name_across_a_batch_boundary_raises(tmp_path: Path) -> None:
    path = channel_sdmorph_day(tmp_path)
    lines = path.read_text(encoding="utf-8").splitlines()
    lines[5] = lines[5].replace("cha003", "cha001")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with pytest.raises(OutputParseError, match=r":6: object 'cha001' appears twice"):
        convert_to_parquet(
            read_output_header(path),
            columns=SDMORPH_COLUMNS,
            dest=tmp_path / "x.parquet",
            batch_rows=2,
        )


def test_impossible_date_raises(tmp_path: Path) -> None:
    rows = rows_for([date(1981, 2, 28)], CHANNELS, SDMORPH)
    rows[1][2] = "30"  # Feb 30
    path = write_txt(tmp_path / "channel_sdmorph_mon.txt", SDMORPH, rows)
    with pytest.raises(OutputParseError, match=r":5: no such date: yr=1981, mon=2, day=30"):
        _series(path).date_span()


def test_non_integer_date_part_raises(tmp_path: Path) -> None:
    rows = rows_for([date(1981, 1, 1)], CHANNELS, SDMORPH)
    rows[2][3] = "******"
    path = write_txt(tmp_path / "channel_sdmorph_day.txt", SDMORPH, rows)
    with pytest.raises(OutputParseError, match=r":6: 'yr' is not an integer"):
        _series(path).date_span()


def test_text_after_header_that_is_not_utf8_raises(tmp_path: Path) -> None:
    path = channel_sdmorph_day(tmp_path)
    path.write_bytes(path.read_bytes() + b"  \xff\xfe\n")
    with pytest.raises(OutputParseError, match="not UTF-8 text after this line"):
        _series(path).date_span()


# --- monthly dates ---------------------------------------------------------


def test_monthly_dates_are_month_ends_including_feb_29(tmp_path: Path) -> None:
    ends = [*month_ends(1980, range(1, 13)), *month_ends(1981, [1, 2])]
    assert date(1980, 2, 29) in ends and date(1981, 2, 28) in ends
    morph = write_txt(
        tmp_path / "channel_sdmorph_mon.txt", SDMORPH, rows_for(ends, CHANNELS, SDMORPH)
    )
    aquifer = write_txt(tmp_path / "aquifer_mon.txt", AQUIFER, rows_for(ends, AQUIFERS, AQUIFER))
    accessor = SeriesAccessor(tmp_path, csvout=False, cache_dir=tmp_path / "cache")
    assert accessor.available() == ("channel_sdmorph_mon", "aquifer_mon")

    for name, path in (("channel_sdmorph_mon", morph), ("aquifer_mon", aquifer)):
        series = accessor.get(name)  # type: ignore[arg-type]
        assert series is not None and series.path == path
        assert series.date_span() == (date(1980, 1, 31), date(1981, 2, 28))
        objects = list(series.objects_present()[:1])
        df = series.query(variables=[series.columns[7]], objects=objects)
        assert [d.date() for d in df["date"]] == ends
        assert (df["date"].dt.is_month_end).all()


def test_daily_series_may_have_gaps(tmp_path: Path) -> None:
    # Warm-up years and print intervals leave gaps; dates are taken as written.
    days = [date(1984, 1, 1), date(1984, 1, 3), date(1984, 1, 5)]
    path = write_txt(
        tmp_path / "channel_sdmorph_day.txt", SDMORPH, rows_for(days, CHANNELS, SDMORPH)
    )
    df = _series(path).query(variables=["flo_out"], objects=["cha001"])
    assert [d.date() for d in df["date"]] == days


# --- units (D1) ------------------------------------------------------------


def test_txt_units_skip_null_columns(tmp_path: Path) -> None:
    # channel_sd: 59 physical columns, 3 of them ``null`` with no unit token.
    rows = rows_for(daily_dates(date(1980, 1, 1), 2), CHANNELS, CHANNEL_SD)
    path = write_txt(tmp_path / "channel_sd_day.txt", CHANNEL_SD, rows)
    header = read_output_header(path)
    assert len(header.header) == 66
    assert len(header.units) == 56
    series = _series(path, CHANNEL_SD_COLUMNS)
    assert series.units_note is None
    assert len(series.units) == 56
    assert series.units["area"] == unit_label("area")
    assert series.units["flo_in"] == unit_label("flo_in")
    assert series.units["water_temp"] == unit_label("water_temp")
    assert not any(name.startswith("null") for name in series.units)
    assert "null_2" in series.columns  # still a column, just without a unit


def test_units_left_empty_when_counts_do_not_reconcile(tmp_path: Path) -> None:
    rows = rows_for(daily_dates(date(1980, 1, 1), 1), AQUIFERS, AQUIFER)
    path = write_txt(tmp_path / "aquifer_day.txt", AQUIFER, rows, units=["mm"] * 16)
    series = _series(path, AQUIFER_COLUMNS)
    assert series.units == {}
    assert (
        series.units_note
        == "units line has 16 token(s) for 17 physical column(s) that are not 'null'"
    )


def test_missing_identifier_column_raises_from_get(tmp_path: Path) -> None:
    columns = [c for c in SDMORPH if c != "gis_id"]
    rows = rows_for(daily_dates(date(1980, 1, 1), 1), CHANNELS, columns)
    write_txt(tmp_path / "channel_sdmorph_day.txt", columns, rows)
    accessor = SeriesAccessor(tmp_path, csvout=False, cache_dir=tmp_path / "cache")
    with pytest.raises(OutputParseError, match="missing required core column"):
        accessor.get("channel_sdmorph_day")
