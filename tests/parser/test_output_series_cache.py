"""Parquet cache of the output series: location, reuse and every rebuild rule."""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import pytest

import swatplus_ai.telemetry as telemetry
from swatplus_ai.parser.outputs import (
    OutputParseError,
    SeriesAccessor,
    _cache,
    _convert,
    series_cache_dir,
)
from tests.parser._series_files import CHANNELS, SDMORPH, channel_sdmorph_day, rows_for, write_txt

Spy = list[Path]


@pytest.fixture
def conversions(monkeypatch: pytest.MonkeyPatch) -> Spy:
    """Record every call of the converter (by source path), then run it."""
    calls: Spy = []
    real = _convert.convert_to_parquet

    def _spy(header: Any, **kwargs: Any) -> _convert.Conversion:
        calls.append(header.path)
        return real(header, **kwargs)

    monkeypatch.setattr(_convert, "convert_to_parquet", _spy)
    return calls


def _editor_txtinout(root: Path, scenario: str = "Default") -> Path:
    txtinout = root / "Scenarios" / scenario / "TxtInOut"
    txtinout.mkdir(parents=True)
    return txtinout


def _flo_out(folder: Path, cache_dir: Path | None = None) -> list[float]:
    accessor = SeriesAccessor(folder, csvout=False, cache_dir=cache_dir or series_cache_dir(folder))
    series = accessor.get("channel_sdmorph_day")
    assert series is not None
    df = series.query(variables=["flo_out"], objects=["cha001"])
    return [float(v) for v in df["flo_out"]]


def test_series_cache_dir_layouts(tmp_path: Path) -> None:
    root = tmp_path / "MyBasin"
    default = _editor_txtinout(root)
    calib = _editor_txtinout(root, "calib")
    bare = tmp_path / "dump"
    bare.mkdir()
    state = root / ".swatplus-ai" / "cache" / "outputs"
    assert series_cache_dir(default) == state / "Default"
    assert series_cache_dir(calib) == state / "calib"
    assert series_cache_dir(bare) == bare / ".swatplus-ai" / "cache" / "outputs" / "TxtInOut"
    assert not (root / ".swatplus-ai").exists()


def test_first_query_writes_cache_in_editor_layout_then_reuses_it(
    tmp_path: Path, conversions: Spy
) -> None:
    txtinout = _editor_txtinout(tmp_path / "MyBasin")
    source = channel_sdmorph_day(txtinout)
    cache = tmp_path / "MyBasin" / ".swatplus-ai" / "cache" / "outputs" / "Default"

    accessor = SeriesAccessor(txtinout, csvout=False, cache_dir=series_cache_dir(txtinout))
    series = accessor.get("channel_sdmorph_day")
    assert series is not None
    assert not cache.exists()  # get() reads the header only
    series.query(variables=["flo_out"], objects=["cha001"])
    assert sorted(p.name for p in cache.iterdir()) == [
        "channel_sdmorph_day.meta.json",
        "channel_sdmorph_day.parquet",
    ]
    assert conversions == [source]

    series.query(variables=["flo_out"], date_range=(date(1980, 1, 2), date(1980, 1, 3)))
    assert _flo_out(txtinout) == [10.0, 11.0, 12.0, 13.0, 14.0]  # a new accessor
    assert conversions == [source]


def test_bare_txtinout_cache_location(tmp_path: Path, conversions: Spy) -> None:
    folder = tmp_path / "dump"
    folder.mkdir()
    channel_sdmorph_day(folder)
    _flo_out(folder)
    cache = folder / ".swatplus-ai" / "cache" / "outputs" / "TxtInOut"
    assert (cache / "channel_sdmorph_day.parquet").is_file()
    assert (cache / "channel_sdmorph_day.meta.json").is_file()
    assert len(conversions) == 1


def test_meta_contents(tmp_path: Path) -> None:
    source = channel_sdmorph_day(tmp_path)
    _flo_out(tmp_path, tmp_path / "cache")
    meta = json.loads((tmp_path / "cache" / "channel_sdmorph_day.meta.json").read_text())
    st = source.stat()
    assert meta["reader_version"] == _cache.READER_VERSION
    assert meta["source"] == "channel_sdmorph_day.txt"
    assert meta["source_kind"] == "txt"
    assert meta["source_size"] == st.st_size
    assert meta["source_mtime_ns"] == st.st_mtime_ns
    assert meta["header"][:7] == ["jday", "mon", "day", "yr", "unit", "gis_id", "name"]
    assert len(meta["units"]) == 26
    assert meta["rows"] == 15
    assert meta["non_numeric_tokens"] == 0
    assert meta["objects"] == ["cha001", "cha002", "cha003"]
    assert (meta["date_min"], meta["date_max"]) == ("1980-01-01", "1980-01-05")
    assert {"swatplus_ai_version", "created_at"} <= meta.keys()
    assert not list((tmp_path / "cache").glob("*.tmp"))


def _restore_mtime(path: Path, st: os.stat_result) -> None:
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))


Change = Callable[[Path, pytest.MonkeyPatch], None]


def _append_day(path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rows = rows_for([date(1980, 1, 6)], CHANNELS, SDMORPH)
    with path.open("a", encoding="utf-8") as fh:
        fh.writelines("  ".join(row) + "\n" for row in rows)


def _touch(path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))


def _bump_reader_version(path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_cache, "READER_VERSION", _cache.READER_VERSION + 1)


def _delete_meta(path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (path.parent / "cache" / "channel_sdmorph_day.meta.json").unlink()


def _garble_meta(path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    meta = path.parent / "cache" / "channel_sdmorph_day.meta.json"
    meta.write_text(meta.read_text()[:40], encoding="utf-8")


def _delete_parquet(path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (path.parent / "cache" / "channel_sdmorph_day.parquet").unlink()


@pytest.mark.parametrize(
    "change",
    [_append_day, _touch, _bump_reader_version, _delete_meta, _garble_meta, _delete_parquet],
    ids=["size", "mtime_ns", "reader_version", "missing_meta", "broken_meta", "missing_parquet"],
)
def test_stale_cache_is_rebuilt(
    tmp_path: Path, conversions: Spy, monkeypatch: pytest.MonkeyPatch, change: Change
) -> None:
    source = channel_sdmorph_day(tmp_path)
    cache = tmp_path / "cache"
    _flo_out(tmp_path, cache)
    change(source, monkeypatch)
    _flo_out(tmp_path, cache)
    assert conversions == [source, source]
    meta = json.loads((cache / "channel_sdmorph_day.meta.json").read_text())
    assert meta["reader_version"] == _cache.READER_VERSION
    assert meta["source_size"] == source.stat().st_size


def test_changed_header_with_same_size_and_mtime_is_rebuilt(
    tmp_path: Path, conversions: Spy
) -> None:
    source = channel_sdmorph_day(tmp_path)
    cache = tmp_path / "cache"
    old = SeriesAccessor(tmp_path, csvout=False, cache_dir=cache).get("channel_sdmorph_day")
    assert old is not None
    old.query(variables=["flo_out"], objects=["cha001"])

    st = source.stat()
    text = source.read_text(encoding="utf-8")
    source.write_text(text.replace("velav_bf", "velav_bX", 1), encoding="utf-8")
    _restore_mtime(source, st)
    assert source.stat().st_size == st.st_size

    with pytest.raises(OutputParseError, match="header changed since this series was opened"):
        old.query(variables=["flo_out"], objects=["cha001"])
    new = SeriesAccessor(tmp_path, csvout=False, cache_dir=cache).get("channel_sdmorph_day")
    assert new is not None
    assert new.unknown_columns == ("velav_bX",)
    new.query(variables=["flo_out"], objects=["cha001"])
    assert conversions == [source, source]


def test_corrupt_parquet_is_rebuilt_once(tmp_path: Path, conversions: Spy) -> None:
    source = channel_sdmorph_day(tmp_path)
    cache = tmp_path / "cache"
    _flo_out(tmp_path, cache)
    (cache / "channel_sdmorph_day.parquet").write_bytes(b"not a parquet file" * 10)
    assert _flo_out(tmp_path, cache) == [10.0, 11.0, 12.0, 13.0, 14.0]
    assert conversions == [source, source]


def test_parquet_unreadable_after_rebuild_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = channel_sdmorph_day(tmp_path)
    real = _convert.convert_to_parquet
    calls: list[Path] = []

    def _broken(header: Any, *, dest: Path, **kwargs: Any) -> _convert.Conversion:
        calls.append(dest)
        result = real(header, dest=dest, **kwargs)
        dest.write_bytes(b"garbage")
        return result

    monkeypatch.setattr(_convert, "convert_to_parquet", _broken)
    with pytest.raises(OutputParseError, match="cannot be read after a rebuild") as exc:
        _flo_out(tmp_path, tmp_path / "cache")
    assert str(source) in str(exc.value)
    assert len(calls) == 2


def test_two_scenarios_do_not_collide(tmp_path: Path, conversions: Spy) -> None:
    root = tmp_path / "MyBasin"
    default = _editor_txtinout(root)
    calib = _editor_txtinout(root, "calib")
    channel_sdmorph_day(default)
    rows = rows_for(
        [date(1980, 1, 1)], CHANNELS, SDMORPH, value=lambda c, o, k: 99.0 if c == "flo_out" else 1.0
    )
    write_txt(calib / "channel_sdmorph_day.txt", SDMORPH, rows)

    assert _flo_out(default) == [10.0, 11.0, 12.0, 13.0, 14.0]
    assert _flo_out(calib) == [99.0]
    assert _flo_out(default) == [10.0, 11.0, 12.0, 13.0, 14.0]
    outputs = root / ".swatplus-ai" / "cache" / "outputs"
    assert sorted(p.name for p in outputs.iterdir()) == ["Default", "calib"]
    assert len(conversions) == 2


def test_failed_conversion_leaves_nothing_behind(tmp_path: Path) -> None:
    source = channel_sdmorph_day(tmp_path)
    cache = tmp_path / "cache"
    _flo_out(tmp_path, cache)
    source.write_text(source.read_text(encoding="utf-8") + "1 2 3\n", encoding="utf-8")
    with pytest.raises(OutputParseError, match=r":19: row has 3 token"):
        _flo_out(tmp_path, cache)
    # The old meta went first, so the stale parquet is never trusted again.
    assert sorted(p.name for p in cache.iterdir()) == ["channel_sdmorph_day.parquet"]


def test_telemetry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    events: list[tuple[str, dict[str, Any]]] = []

    def _record(event_type: str, **fields: Any) -> None:
        events.append((event_type, fields))

    monkeypatch.setattr(telemetry, "emit", _record)
    source = channel_sdmorph_day(tmp_path)
    cache = tmp_path / "cache"
    _flo_out(tmp_path, cache)
    _flo_out(tmp_path, cache)  # cache hit: no event
    ((kind, fields),) = events
    assert kind == "file_parsed"
    assert fields["filename"] == "channel_sdmorph_day.txt"
    assert fields["rows"] == 15
    assert isinstance(fields["duration_ms"], int)

    source.write_text(source.read_text(encoding="utf-8") + "1 2 3\n", encoding="utf-8")
    with pytest.raises(OutputParseError):
        _flo_out(tmp_path, cache)
    assert events[-1] == (
        "parse_error",
        {"filename": "channel_sdmorph_day.txt", "exception": "OutputParseError", "line": 19},
    )
