"""Tests for ``swatplus_studio.parser.outputs.OutputsNamespace``."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from swatplus_studio.parser.outputs import OutputsNamespace


def test_read_minimal(minimal_project: Path) -> None:
    ns = OutputsNamespace.read(minimal_project)
    assert ns.folder == minimal_project
    assert ns.basin_wb_aa is not None
    assert ns.basin_pw_aa is not None
    assert ns.basin_ls_aa is not None
    assert ns.basin_nb_aa is not None
    assert ns.hru_wb_aa is not None
    assert ns.hru_pw_aa is not None
    assert ns.hru_ls_aa is not None
    assert ns.hru_nb_aa is not None
    assert ns.channel_sd_aa is not None
    assert ns.channel_sdmorph_aa is not None
    assert ns.aquifer_aa is not None
    assert ns.reservoir_aa is not None
    assert ns.wetland_aa is not None


def test_read_empty_folder_tolerant(tmp_path: Path) -> None:
    # No output files present — every field should be None, no exception.
    ns = OutputsNamespace.read(tmp_path)
    assert ns.folder == tmp_path
    assert ns.basin_wb_aa is None
    assert ns.hru_wb_aa is None
    assert ns.channel_sd_aa is None
    assert ns.aquifer_aa is None
    assert ns.reservoir_aa is None
    assert ns.wetland_aa is None


def test_read_missing_folder_raises(tmp_path: Path) -> None:
    missing = tmp_path / "does_not_exist"
    with pytest.raises(NotADirectoryError, match="Outputs folder not found"):
        OutputsNamespace.read(missing)


def test_broken_file_becomes_none_and_is_reported(tmp_path: Path, minimal_project: Path) -> None:
    # One unreadable output must not take the other outputs down with it.
    shutil.copy(minimal_project / "hru_wb_aa.txt", tmp_path / "hru_wb_aa.txt")
    (tmp_path / "basin_wb_aa.txt").write_text("title\njday mon day yr\n")
    ns = OutputsNamespace.read(tmp_path)
    assert ns.basin_wb_aa is None
    assert ns.hru_wb_aa is not None
    ((name, message),) = ns.errors
    assert name == "basin_wb_aa.txt"
    assert "expected at least 3" in message


def test_row_width_error_names_path_and_line(tmp_path: Path, minimal_project: Path) -> None:
    src = (minimal_project / "aquifer_aa.txt").read_text(encoding="utf-8")
    (tmp_path / "aquifer_aa.txt").write_text(src + "  365  12  31  1989 2 2 aqu002 1.0\n")
    ns = OutputsNamespace.read(tmp_path)
    assert ns.aquifer_aa is None
    ((name, message),) = ns.errors
    assert name == "aquifer_aa.txt"
    assert f"{tmp_path / 'aquifer_aa.txt'}:5: row has 8 token(s); expected 24" in message


def test_non_utf8_file_is_reported(tmp_path: Path) -> None:
    (tmp_path / "wetland_aa.txt").write_bytes(b"title \xe9\xff\njday\nunits\n")
    ns = OutputsNamespace.read(tmp_path)
    assert ns.wetland_aa is None
    assert [name for name, _ in ns.errors] == ["wetland_aa.txt"]
