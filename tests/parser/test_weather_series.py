"""Tests for :mod:`swatplus_studio.parser.inputs.weather_series`."""

from __future__ import annotations

from pathlib import Path

from swatplus_studio.parser.inputs.weather_series import is_missing, read_weather_series


def _write(path: Path, header: str, rows: list[str]) -> Path:
    path.write_text("\n".join([f"{path.name}: test", "nbyr tstep lat lon elev", header, *rows]))
    return path


def test_daily_precipitation(tmp_path: Path) -> None:
    path = _write(tmp_path / "a.pcp", "1 0 -30.5 -55.1 120.0", ["2001 1 3.5", "2001 2 -99.0"])
    data = read_weather_series(path)
    assert data is not None
    assert (data.lat, data.lon, data.elev, data.tstep) == (-30.5, -55.1, 120.0, 0)
    assert list(data.items()) == [((2001, 1), (3.5,)), ((2001, 2), (-99.0,))]
    assert data.get(2001, 3) is None
    assert (data.first, data.last) == ((2001, 1), (2001, 2))
    assert not is_missing(data.get(2001, 1))
    assert is_missing(data.get(2001, 2))


def test_temperature_has_two_values(tmp_path: Path) -> None:
    path = _write(tmp_path / "a.tmp", "1 0 0 0 0", ["2001 1 30.0 18.5", "2001 2 -99 15"])
    data = read_weather_series(path)
    assert data is not None
    assert data.get(2001, 1) == (30.0, 18.5)
    assert is_missing(data.get(2001, 2))


def test_sub_daily_precipitation_is_summed_per_day(tmp_path: Path) -> None:
    rows = ["2001 1 1 1 0 1.5", "2001 1 1 1 1 2.0", "2001 2 1 2 0 1.0", "2001 2 1 2 1 -99"]
    data = read_weather_series(_write(tmp_path / "s.pcp", "1 24 0 0 0", rows))
    assert data is not None
    assert data.get(2001, 1) == (3.5,)
    assert is_missing(data.get(2001, 2))


def test_unreadable_files(tmp_path: Path) -> None:
    assert read_weather_series(tmp_path / "missing.pcp") is None
    (tmp_path / "short.pcp").write_text("title\nheader\n")
    assert read_weather_series(tmp_path / "short.pcp") is None
    _write(tmp_path / "bad.pcp", "x y z", [])
    assert read_weather_series(tmp_path / "bad.pcp") is None
