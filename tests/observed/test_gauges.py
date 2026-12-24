"""Tests for the gauge index, the BFI targets and the chandeg.con mapping."""

from __future__ import annotations

import re
import shutil
from collections.abc import Callable
from datetime import date
from pathlib import Path

import pytest

from swatplus_studio.observed import (
    BfiTarget,
    Gauge,
    GaugeIndex,
    ObservedDataError,
    channel_name,
    check_channels,
    read_bfi_targets,
    read_gauge_index,
)
from swatplus_studio.parser import TxtInOutProject, parse_chandeg_con

WriteCsv = Callable[..., Path]

INDEX_HEADER = "code,channel_id,obs_file_daily,obs_file_monthly"
BFI_HEADER = "gauge_code,channel_id,area_km2,gauge_lat,gauge_lon,bfi,a,bfimax_q9050"
CHANDEG_HEADER = (
    "id name gis_id area lat lon elev lcha wst cst ovfl rule out_tot obj_typ obj_id hyd_typ frac"
)


def _obs_folder(tmp_path: Path, mini_obs: Path) -> Path:
    """A copy of the synthetic obs files, without obs_index.csv and bfi_targets.csv."""
    folder = tmp_path / "obs"
    folder.mkdir()
    for f in mini_obs.glob("cha*.csv"):
        shutil.copy(f, folder / f.name)
    return folder


def _chandeg(tmp_path: Path, *rows: tuple[int, str]) -> Path:
    """A chandeg.con whose rows carry the given ``(id, name)`` pairs, in order."""
    lines = ["chandeg.con: test", CHANDEG_HEADER]
    lines += [f"{i} {name} {i + 100} 1.0 -27.0 -52.0 0 {i} sta001 0 0 0 0" for i, name in rows]
    path = tmp_path / "chandeg.con"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


# --- channel_name ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("cid", "name"), [(1, "cha001"), (33, "cha033"), (194, "cha194"), (1234, "cha1234")]
)
def test_channel_name_follows_the_editor_convention(cid: int, name: str) -> None:
    assert channel_name(cid) == name


def test_channel_name_rejects_non_positive_ids() -> None:
    with pytest.raises(ValueError, match=">= 1"):
        channel_name(0)


# --- read_gauge_index ------------------------------------------------------------------


def test_index_from_folder_reads_every_column(mini_dir: Path, mini_obs: Path) -> None:
    index = read_gauge_index(mini_obs)
    assert isinstance(index, GaugeIndex)
    assert index.source_path == mini_obs / "obs_index.csv"
    # Found one level up, as in HMSCal's data/ + data/obs/ layout.
    assert index.bfi_targets_path == mini_dir / "bfi_targets.csv"
    assert [g.code for g in index.gauges] == ["11110000", "22220000"]

    g = index.gauges[0]
    assert isinstance(g, Gauge)
    assert g.channel_id == 2
    assert g.channel_name == "cha002"
    assert g.daily_file == mini_obs / "cha002_obs_daily_11110000.csv"
    assert g.monthly_file == mini_obs / "cha002_obs_mon_11110000.csv"
    assert g.source == "TEST"
    assert g.channel_position == "inlet"
    assert g.quality_class == "A"
    assert g.status == "natural"
    assert g.interpret_results == "yes"
    assert g.first_date == date(2020, 1, 1)
    assert g.last_date == date(2020, 3, 31)
    assert g.n_total == 91
    assert g.n_valid == 89
    assert g.gauge_lat == pytest.approx(-27.1)
    assert g.gauge_lon == pytest.approx(-52.2)
    assert g.gauge_source == "synthetic"
    assert g.channel_lat == pytest.approx(-27.11)
    assert g.channel_lon == pytest.approx(-52.21)
    assert g.extra == {}
    assert g.line_no == 2

    assert g.bfi is not None
    assert g.bfi == BfiTarget(
        channel_id=2,
        bfi=0.5203,
        a=0.8595,
        bfimax=0.5319,
        gauge_code="11110000",
        area_km2=1500.0,
        gauge_lat=-27.1,
        gauge_lon=-52.2,
        line_no=2,
    )


def test_index_optional_fields_left_empty_are_none(mini_obs: Path) -> None:
    g = read_gauge_index(mini_obs).gauges[1]
    assert g.monthly_file is None
    assert g.channel_lat is None
    assert g.channel_lon is None
    assert g.bfi is None


def test_index_lookups(mini_obs: Path) -> None:
    index = read_gauge_index(mini_obs / "obs_index.csv")
    assert index.by_code("22220000") is index.gauges[1]
    assert index.by_channel(2) is index.gauges[0]
    assert index.by_code("nope") is None
    assert index.by_channel(99) is None


def test_gauge_reads_its_series(mini_obs: Path) -> None:
    g = read_gauge_index(mini_obs).gauges[0]
    assert g.read_series("daily").n_values == 91
    assert g.read_series("monthly").month_convention == "month_end"


def test_gauge_without_a_monthly_file_says_so(mini_obs: Path) -> None:
    g = read_gauge_index(mini_obs).gauges[1]
    assert g.file_for("monthly") is None
    with pytest.raises(ValueError, match="gauge 22220000 has no monthly file"):
        g.read_series("monthly")


def test_index_minimal_columns_and_unknown_columns_kept(
    tmp_path: Path, mini_obs: Path, write_csv: WriteCsv
) -> None:
    _obs_folder(tmp_path, mini_obs)
    path = write_csv(
        "obs/obs_index.csv",
        "code,channel_id,obs_file_daily,station_name",
        "22220000,3,cha003_obs_daily_22220000.csv,Rio Teste",
    )
    index = read_gauge_index(path)
    g = index.gauges[0]
    assert g.source is None
    assert g.first_date is None
    assert g.monthly_file is None
    assert g.extra == {"station_name": "Rio Teste"}
    assert index.bfi_targets_path is None
    assert index.bfi_targets == ()


def test_index_tolerates_mixed_line_endings_and_cp1252(
    tmp_path: Path, mini_obs: Path, write_csv: WriteCsv
) -> None:
    # The real obs_index.csv has CRLF after the header and LF after the rows;
    # a Windows spreadsheet saves accents in cp1252.
    _obs_folder(tmp_path, mini_obs)
    path = tmp_path / "obs" / "obs_index.csv"
    path.write_bytes(
        b"code,channel_id,obs_file_daily,station_name\r\n"
        b"22220000,3,cha003_obs_daily_22220000.csv,Ira\xed\n"
    )
    assert read_gauge_index(path).gauges[0].extra == {"station_name": "Iraí"}


def test_explicit_bfi_targets_path(tmp_path: Path, mini_obs: Path, write_csv: WriteCsv) -> None:
    targets = write_csv("other/bfi_targets_1990s.csv", BFI_HEADER, "22220000,3,,,,0.4,0.9,0.45")
    index = read_gauge_index(mini_obs, bfi_targets_path=targets)
    assert index.bfi_targets_path == targets
    assert index.gauges[0].bfi is None
    bfi = index.gauges[1].bfi
    assert bfi is not None
    assert bfi.bfi == pytest.approx(0.4)
    assert bfi.area_km2 is None


def test_bfi_target_without_gauge_is_kept_but_not_attached(
    tmp_path: Path, mini_obs: Path, write_csv: WriteCsv
) -> None:
    targets = write_csv("t.csv", BFI_HEADER, "99990000,7,100,,,0.5,0.9,0.5")
    index = read_gauge_index(mini_obs, bfi_targets_path=targets)
    assert [t.channel_id for t in index.bfi_targets] == [7]
    assert all(g.bfi is None for g in index.gauges)


def test_bfi_gauge_code_contradicting_the_index_raises(mini_obs: Path, write_csv: WriteCsv) -> None:
    targets = write_csv("t.csv", BFI_HEADER, "55550000,2,100,,,0.5,0.9,0.5")
    with pytest.raises(ObservedDataError, match="gauge_code 55550000") as info:
        read_gauge_index(mini_obs, bfi_targets_path=targets)
    assert info.value.path == targets
    assert info.value.line_no == 2


@pytest.mark.parametrize(
    ("rows", "line", "reason"),
    [
        (
            [
                "22220000,3,cha003_obs_daily_22220000.csv,",
                "22220000,2,cha002_obs_daily_11110000.csv,",
            ],
            3,
            "code 22220000 repeated (first on line 2)",
        ),
        (
            [
                "22220000,3,cha003_obs_daily_22220000.csv,",
                "11110000,3,,",
            ],
            3,
            "channel_id 3 repeated (first on line 2); one gauge per channel",
        ),
        (["22220000,abc,cha003_obs_daily_22220000.csv,"], 2, "channel_id 'abc' is not an integer"),
        (["22220000,0,cha003_obs_daily_22220000.csv,"], 2, "channel_id 0 must be >= 1"),
        ([",3,cha003_obs_daily_22220000.csv,"], 2, "code is empty"),
        (["22220000,3,,"], 2, "names neither a daily nor a monthly file"),
        (["22220000,3,missing.csv,"], 2, "obs_file_daily 'missing.csv' not found"),
        (
            ["22220000,4,cha003_obs_daily_22220000.csv,"],
            2,
            "is named for channel 3, not 4",
        ),
        (
            ["33330000,3,cha003_obs_daily_22220000.csv,"],
            2,
            "is named for gauge 22220000, not 33330000",
        ),
        (
            ["11110000,2,cha002_obs_mon_11110000.csv,"],
            2,
            "is named as a mon file, not a daily one",
        ),
        (
            ["11110000,2,,cha002_obs_daily_11110000.csv"],
            2,
            "is named as a daily file, not a monthly one",
        ),
    ],
)
def test_malformed_index_rows_raise_with_line(
    tmp_path: Path,
    mini_obs: Path,
    write_csv: WriteCsv,
    rows: list[str],
    line: int,
    reason: str,
) -> None:
    _obs_folder(tmp_path, mini_obs)
    path = write_csv("obs/obs_index.csv", INDEX_HEADER, *rows)
    with pytest.raises(ObservedDataError) as info:
        read_gauge_index(path)
    assert info.value.path == path
    assert info.value.line_no == line
    assert reason in info.value.reason


@pytest.mark.parametrize(
    ("header", "reason"),
    [
        ("gauge,channel_id,obs_file_daily", "header lacks 'code'"),
        ("code,channel,obs_file_daily", "header lacks 'channel_id'"),
        ("code,channel_id", "header lacks both 'obs_file_daily' and 'obs_file_monthly'"),
    ],
)
def test_index_bad_header_raises(write_csv: WriteCsv, header: str, reason: str) -> None:
    path = write_csv("obs_index.csv", header, ",".join("1" for _ in header.split(",")))
    with pytest.raises(ObservedDataError, match=reason) as info:
        read_gauge_index(path)
    assert info.value.line_no == 1


def test_missing_index_raises(tmp_path: Path) -> None:
    with pytest.raises(ObservedDataError, match="file not found") as info:
        read_gauge_index(tmp_path)
    assert info.value.path == tmp_path / "obs_index.csv"


# --- read_bfi_targets ----------------------------------------------------------------


def test_bfi_targets_with_only_the_hmscal_required_columns(write_csv: WriteCsv) -> None:
    path = write_csv("t.csv", "channel_id,bfi,a,bfimax_q9050", "79,0.52,0.86,0.53")
    (t,) = read_bfi_targets(path)
    assert t.channel_id == 79
    assert t.gauge_code is None
    assert t.area_km2 is None


@pytest.mark.parametrize(
    ("row", "reason"),
    [
        ("79,1.2,0.86,0.53", "bfi 1.2 is outside [0, 1]"),
        ("79,0.5,1.0,0.53", "a 1.0 is outside (0, 1)"),
        ("79,0.5,0.0,0.53", "a 0.0 is outside (0, 1)"),
        ("79,0.5,0.86,0", "bfimax_q9050 0.0 is outside (0, 1]"),
        ("79,NA,0.86,0.53", "bfi 'NA' is not a number"),
        ("79,0.5,0.86", "expected 4 comma-separated fields"),
    ],
)
def test_bfi_targets_bad_values_raise(write_csv: WriteCsv, row: str, reason: str) -> None:
    path = write_csv("t.csv", "channel_id,bfi,a,bfimax_q9050", row)
    with pytest.raises(ObservedDataError, match=re.escape(reason)):
        read_bfi_targets(path)


def test_bfi_targets_repeated_channel_raises(write_csv: WriteCsv) -> None:
    path = write_csv(
        "t.csv", "channel_id,bfi,a,bfimax_q9050", "79,0.5,0.86,0.53", "79,0.4,0.86,0.53"
    )
    with pytest.raises(ObservedDataError, match="channel_id 79 repeated") as info:
        read_bfi_targets(path)
    assert info.value.line_no == 3


def test_bfi_targets_missing_column_raises(write_csv: WriteCsv) -> None:
    path = write_csv("t.csv", "channel_id,bfi,a", "79,0.5,0.86")
    with pytest.raises(ObservedDataError, match="header lacks 'bfimax_q9050'"):
        read_bfi_targets(path)


# --- check_channels -----------------------------------------------------------------


def test_check_channels_maps_ids_to_chandeg_names(mini_dir: Path, mini_obs: Path) -> None:
    index = read_gauge_index(mini_obs)
    chandeg = parse_chandeg_con(mini_dir / "chandeg.con")
    check = check_channels(index, chandeg)
    assert check.ok
    assert check.source_path == mini_dir / "chandeg.con"
    # gis_id (102, 103) differs from id in the fixture; the id decides.
    assert check.names == {"11110000": "cha002", "22220000": "cha003"}


def test_check_channels_uses_the_real_name_when_it_is_not_cha_nnn(
    tmp_path: Path, mini_obs: Path
) -> None:
    index = read_gauge_index(mini_obs)
    chandeg = parse_chandeg_con(_chandeg(tmp_path, (1, "a"), (2, "upper_reach"), (3, "outlet")))
    check = check_channels(index, chandeg)
    assert check.ok
    assert check.names == {"11110000": "upper_reach", "22220000": "outlet"}


def test_check_channels_reports_a_channel_beyond_the_table(tmp_path: Path, mini_obs: Path) -> None:
    index = read_gauge_index(mini_obs)
    chandeg = parse_chandeg_con(_chandeg(tmp_path, (1, "cha001"), (2, "cha002")))
    check = check_channels(index, chandeg)
    assert not check.ok
    assert check.names == {"11110000": "cha002"}
    (p,) = check.problems
    assert (p.gauge_code, p.channel_id, p.kind) == ("22220000", 3, "missing")
    assert "channel_id 3 is beyond chandeg.con, which has 2 channels" in p.message


def test_check_channels_reports_ids_that_are_not_row_positions(
    tmp_path: Path, mini_obs: Path
) -> None:
    index = read_gauge_index(mini_obs)
    chandeg = parse_chandeg_con(_chandeg(tmp_path, (1, "cha001"), (5, "cha005"), (3, "cha003")))
    check = check_channels(index, chandeg)
    (p,) = check.problems
    assert p.kind == "id_mismatch"
    assert p.gauge_code == "11110000"
    assert "row 2 of chandeg.con has id 5 (cha005)" in p.message
    assert check.names == {"22220000": "cha003"}


def test_check_channels_reports_a_cha_name_with_another_number(
    tmp_path: Path, mini_obs: Path
) -> None:
    index = read_gauge_index(mini_obs)
    chandeg = parse_chandeg_con(_chandeg(tmp_path, (1, "cha001"), (2, "cha002"), (3, "cha007")))
    (p,) = check_channels(index, chandeg).problems
    assert p.kind == "name_mismatch"
    assert "channel 3 of chandeg.con is named cha007" in p.message


def test_check_channels_with_a_project(mini_obs: Path) -> None:
    # The committed minimal project has one channel, cha001.
    project = TxtInOutProject.read(Path(__file__).parent.parent / "fixtures" / "txtinout_minimal")
    template = read_gauge_index(mini_obs).gauges[0]
    gauges = [
        template.model_copy(update={"code": code, "channel_id": cid})
        for code, cid in (("A", 1), ("B", 2))
    ]
    check = check_channels(gauges, project)
    assert check.names == {"A": "cha001"}
    assert [p.kind for p in check.problems] == ["missing"]

    without = project.model_copy(update={"chandeg_con": None})
    with pytest.raises(ValueError, match=r"no chandeg\.con"):
        check_channels(gauges, without)
