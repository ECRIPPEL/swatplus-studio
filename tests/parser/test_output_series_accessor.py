"""``project.series``: discovery, CSV choice, ``files_out.out``, ``out_path``, ``check``."""

from __future__ import annotations

import os
import shutil
from datetime import date
from pathlib import Path

import pytest

from swatplus_studio.llm.backends.mock import MockBackend
from swatplus_studio.modules.setup_check import run_setup_check
from swatplus_studio.parser.outputs import OutputParseError, SeriesAccessor
from swatplus_studio.parser.txtinout import TxtInOutProject
from tests.parser._series_files import (
    CHANNELS,
    SDMORPH,
    TITLE_61,
    TITLE_62,
    channel_sdmorph_day,
    csv_number,
    daily_dates,
    rows_for,
    unit_label,
    write_csv,
    write_txt,
)


def _accessor(folder: Path, *, csvout: bool = False) -> SeriesAccessor:
    return SeriesAccessor(folder, csvout=csvout, cache_dir=folder / "cache")


def _stage(tmp_path: Path, minimal_project: Path, *, editor: bool = False) -> Path:
    if editor:
        staging = tmp_path / "MyBasin" / "Scenarios" / "Default" / "TxtInOut"
        staging.parent.mkdir(parents=True)
    else:
        staging = tmp_path / "staging"
    shutil.copytree(minimal_project, staging)
    return staging


# --- discovery --------------------------------------------------------------


def test_get_is_none_for_absent_and_memoised(tmp_path: Path) -> None:
    channel_sdmorph_day(tmp_path)
    accessor = _accessor(tmp_path)
    assert accessor.available() == ("channel_sdmorph_day",)
    assert accessor.get("aquifer_day") is None
    assert accessor.get("channel_sd_day") is None
    series = accessor.get("channel_sdmorph_day")
    assert series is not None
    assert accessor.get("channel_sdmorph_day") is series
    assert accessor.skipped == ()
    with pytest.raises(ValueError, match="unknown series 'channel_day'"):
        accessor.get("channel_day")  # type: ignore[arg-type]
    assert not (tmp_path / "cache").exists()


def test_header_only_file_counts_as_absent(tmp_path: Path) -> None:
    # Rev 61.0.1 writes a 3-line channel_sd_day.txt even with the daily flag off.
    path = channel_sdmorph_day(tmp_path)
    lines = path.read_text(encoding="utf-8").splitlines()
    (tmp_path / "channel_sd_day.txt").write_text(
        "\n".join(lines[:3]) + "\n\n  \n", encoding="utf-8"
    )
    accessor = _accessor(tmp_path)
    assert accessor.available() == ("channel_sdmorph_day",)
    assert accessor.get("channel_sd_day") is None
    assert accessor.skipped == (("channel_sd_day", "header only"),)


def test_broken_file_is_available_and_get_raises(tmp_path: Path) -> None:
    (tmp_path / "aquifer_mon.txt").write_text("title\njday mon day\n", encoding="utf-8")
    accessor = _accessor(tmp_path)
    assert accessor.available() == ("aquifer_mon",)
    with pytest.raises(OutputParseError, match="expected at least 3"):
        accessor.get("aquifer_mon")


@pytest.mark.parametrize(
    ("files_out", "listed"),
    [
        (
            " files_out.out - OUTPUT FILES WRITTEN\n SWAT-DEG_CHANNEL_MORPH    channel_sdmorph_day.txt\n",
            True,
        ),
        (
            " files_out.out - OUTPUT FILES WRITTEN\n SWAT-DEG_CHANNEL_MORPH    channel_sdmorph_mon.txt\n",
            False,
        ),
        (" files_out.out - OUTPUT FILES WRITTEN\n", False),  # a run that failed early
        (None, None),
    ],
)
def test_listed_in_files_out(tmp_path: Path, files_out: str | None, listed: bool | None) -> None:
    channel_sdmorph_day(tmp_path)
    if files_out is not None:
        (tmp_path / "files_out.out").write_text(files_out, encoding="utf-8")
    series = _accessor(tmp_path).get("channel_sdmorph_day")
    assert series is not None
    assert series.listed_in_files_out is listed


# --- CSV source (D5) ---------------------------------------------------------


def _txt_and_csv(folder: Path, *, csv_title: str = TITLE_62) -> None:
    dates = daily_dates(date(2011, 1, 1), 3)
    write_txt(folder / "channel_sdmorph_day.txt", SDMORPH, rows_for(dates, CHANNELS, SDMORPH))
    # The CSV carries more digits than the .txt E15.4 fields (G0.6 at rev 62).
    rows = rows_for(
        dates,
        CHANNELS,
        SDMORPH,
        value=lambda c, o, k: o.unit * 10 + k + 0.125 if c == "flo_out" else 1.0,
        number=csv_number,
    )
    write_csv(folder / "channel_sdmorph_day.csv", SDMORPH, rows, title=csv_title)


def test_csv_is_the_source_when_csvout_and_rev_62(tmp_path: Path) -> None:
    _txt_and_csv(tmp_path)
    series = _accessor(tmp_path, csvout=True).get("channel_sdmorph_day")
    assert series is not None
    assert series.source_kind == "csv"
    assert series.path.name == "channel_sdmorph_day.csv"
    assert series.units["flo_out"] == unit_label("flo_out")
    assert series.units_note is None
    df = series.query(variables=["flo_out"], objects=["cha002"])
    assert df["flo_out"].tolist() == [20.125, 21.125, 22.125]
    assert series.objects_present() == ("cha001", "cha002", "cha003")  # padding stripped
    meta = series._meta()
    assert (meta.source, meta.source_kind) == ("channel_sdmorph_day.csv", "csv")


def test_csv_ignored_when_csvout_is_off(tmp_path: Path) -> None:
    _txt_and_csv(tmp_path)
    series = _accessor(tmp_path, csvout=False).get("channel_sdmorph_day")
    assert series is not None
    assert series.source_kind == "txt"
    assert series.query(variables=["flo_out"], objects=["cha002"])["flo_out"].tolist() == [
        20.0,
        21.0,
        22.0,
    ]


def test_rev_61_csv_is_never_read(tmp_path: Path) -> None:
    # Rev 61 CSVs print 3 significant digits (G0.3), fewer than the .txt.
    _txt_and_csv(tmp_path, csv_title=TITLE_61)
    series = _accessor(tmp_path, csvout=True).get("channel_sdmorph_day")
    assert series is not None
    assert series.source_kind == "txt"


def test_csv_alone_needs_csvout(tmp_path: Path) -> None:
    _txt_and_csv(tmp_path)
    (tmp_path / "channel_sdmorph_day.txt").unlink()
    assert _accessor(tmp_path, csvout=False).available() == ()
    assert _accessor(tmp_path, csvout=True).available() == ("channel_sdmorph_day",)


def test_csv_switch_rebuilds_the_cache(tmp_path: Path) -> None:
    _txt_and_csv(tmp_path)
    txt = _accessor(tmp_path, csvout=False).get("channel_sdmorph_day")
    csv = _accessor(tmp_path, csvout=True).get("channel_sdmorph_day")
    assert txt is not None and csv is not None
    assert txt.query(variables=["flo_out"], objects=["cha001"])["flo_out"].iloc[0] == 10.0
    assert csv.query(variables=["flo_out"], objects=["cha001"])["flo_out"].iloc[0] == 10.125


def test_csv_bad_row_width_names_line(tmp_path: Path) -> None:
    _txt_and_csv(tmp_path)
    path = tmp_path / "channel_sdmorph_day.csv"
    lines = path.read_bytes().split(b"\r\n")
    lines[5] += b",1.0"
    path.write_bytes(b"\r\n".join(lines))
    series = _accessor(tmp_path, csvout=True).get("channel_sdmorph_day")
    assert series is not None
    with pytest.raises(OutputParseError, match=r"\.csv:6: row has 34 token"):
        series.date_span()


# --- TxtInOutProject.series ---------------------------------------------------


def test_project_series_is_cached_and_wired(tmp_path: Path, minimal_project: Path) -> None:
    staging = _stage(tmp_path, minimal_project, editor=True)
    channel_sdmorph_day(staging)
    project = TxtInOutProject.read(staging)
    assert project.series is project.series
    accessor = project.series
    assert accessor.folder == project.outputs.folder == staging
    assert accessor.csvout is project.print_prt.csvout
    assert (
        accessor.cache_dir
        == staging / "swatplus_studio_v1" / "app" / "cache" / "outputs" / "TxtInOut"
    )
    series = accessor.get("channel_sdmorph_day")
    assert series is not None
    series.query(variables=["flo_out"], objects=["cha003"])
    assert (accessor.cache_dir / "channel_sdmorph_day.parquet").is_file()
    # The cached property is not a model field, and the model stays frozen.
    assert "series" not in TxtInOutProject.model_fields
    assert "series" not in project.model_dump(include={"folder", "series"})
    with pytest.raises(Exception, match="frozen"):
        project.folder = tmp_path  # type: ignore[misc]


async def test_check_never_opens_the_series(
    tmp_path: Path, minimal_project: Path, monkeypatch: pytest.MonkeyPatch, no_real_retrieval: None
) -> None:
    staging = _stage(tmp_path, minimal_project)
    channel_sdmorph_day(staging)
    built: list[Path] = []
    real_init = SeriesAccessor.__init__

    def _spy(self: SeriesAccessor, folder: Path, **kwargs: object) -> None:
        built.append(folder)
        real_init(self, folder, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(SeriesAccessor, "__init__", _spy)
    result = await run_setup_check(staging, backend=MockBackend(), skip_llm=True)
    assert result.findings is not None
    assert built == []
    assert not (staging / "swatplus_studio_v1" / "app" / "cache" / "outputs").exists()


# --- out_path (D3) ------------------------------------------------------------


def _set_out_path(folder: Path, value: str) -> None:
    cio = folder / "file.cio"
    text = cio.read_text(encoding="utf-8").rstrip("\n")
    cio.write_text(f"{text}\nout_path          {value}\n", encoding="utf-8")


def test_out_path_existing_folder_is_the_output_folder(
    tmp_path: Path, minimal_project: Path
) -> None:
    staging = _stage(tmp_path, minimal_project)
    out = staging / "my outputs"
    out.mkdir()
    for aa in staging.glob("*_aa.txt"):
        aa.rename(out / aa.name)
    channel_sdmorph_day(out)
    _set_out_path(staging, "my outputs")

    project = TxtInOutProject.read(staging)
    assert project.outputs.folder == out
    assert project.outputs.errors == ()
    assert project.outputs.basin_wb_aa is not None
    assert project.series.available() == ("channel_sdmorph_day",)
    series = project.series.get("channel_sdmorph_day")
    assert series is not None and series.path.parent == out


def test_out_path_absolute(tmp_path: Path, minimal_project: Path) -> None:
    staging = _stage(tmp_path, minimal_project)
    out = tmp_path / "elsewhere"
    out.mkdir()
    shutil.move(staging / "aquifer_aa.txt", out / "aquifer_aa.txt")
    _set_out_path(staging, str(out))
    project = TxtInOutProject.read(staging)
    assert project.outputs.folder == out
    assert project.outputs.aquifer_aa is not None
    assert project.outputs.basin_wb_aa is None


def test_out_path_missing_folder_is_an_error_not_a_fallback(
    tmp_path: Path, minimal_project: Path
) -> None:
    staging = _stage(tmp_path, minimal_project)
    channel_sdmorph_day(staging)  # left by a run without out_path
    _set_out_path(staging, "results")

    project = TxtInOutProject.read(staging)
    assert project.outputs.folder == staging / "results"
    assert project.outputs.basin_wb_aa is None  # the TxtInOut copies are not read
    assert project.outputs.aquifer_aa is None
    ((name, message),) = project.outputs.errors
    assert name == "file.cio"
    assert message.startswith(f"{staging / 'file.cio'}:32: out_path names the output folder")
    assert "does not exist; no outputs were read" in message
    assert project.series.available() == ()


@pytest.mark.parametrize("value", ["null", "NULL"])
def test_out_path_null_keeps_txtinout(tmp_path: Path, minimal_project: Path, value: str) -> None:
    staging = _stage(tmp_path, minimal_project)
    _set_out_path(staging, value)
    project = TxtInOutProject.read(staging)
    assert project.outputs.folder == staging
    assert project.outputs.errors == ()
    assert project.outputs.basin_wb_aa is not None


# --- benchmark on a real project (opt-in) ------------------------------------------


@pytest.mark.skipif(
    not os.environ.get("SWATPLUS_STUDIO_BENCH_TXTINOUT"),
    reason="set SWATPLUS_STUDIO_BENCH_TXTINOUT to a real TxtInOut with channel_sdmorph_day.txt",
)
def test_benchmark_real_project(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    import time

    folder = Path(os.environ["SWATPLUS_STUDIO_BENCH_TXTINOUT"])
    # Cache in tmp_path: never write into the real project.
    accessor = SeriesAccessor(folder, csvout=False, cache_dir=tmp_path / "cache")
    series = accessor.get("channel_sdmorph_day")
    if series is None:
        pytest.skip(f"no channel_sdmorph_day.txt in {folder}")
    t0 = time.perf_counter()
    objects = series.objects_present()
    convert_s = time.perf_counter() - t0
    gauges = [g for g in ("cha033", "cha073", "cha079", "cha194") if g in objects] or list(
        objects[:4]
    )
    t0 = time.perf_counter()
    df = series.query(variables=["flo_out"], objects=gauges)
    query_s = time.perf_counter() - t0
    assert set(df["name"]) == set(gauges)
    with capsys.disabled():
        print(
            f"\n{series.path}: converted {len(df) // len(gauges)} dates x {len(objects)} objects "
            f"in {convert_s:.1f} s; flo_out for {len(gauges)} gauges in {query_s:.3f} s"
        )
