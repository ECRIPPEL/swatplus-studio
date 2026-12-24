"""Tests for rule ``wx.source_consistency``."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from swatplus_studio.diagnostics import DiagnosticEngine, Finding
from swatplus_studio.parser.inputs.weather_cli import WeatherCli
from swatplus_studio.parser.txtinout import TxtInOutProject

# Series files the minimal fixture's pcp.cli lists (none ships on disk).
_PCP_SERIES = ("sta001.pcp", "sta002.pcp", "sta003.pcp")


def _engine() -> DiagnosticEngine:
    return DiagnosticEngine.from_builtin_rules()


def _findings(project: TxtInOutProject) -> list[Finding]:
    return [
        f for f in _engine().run(project, stage="setup") if f.rule_ref == "wx.source_consistency"
    ]


def _missing_series(project: TxtInOutProject) -> list[str]:
    """Reverse gaps: the pcp.cli entries SWAT+ would not find (one finding lists them)."""
    found = [f for f in _findings(project) if f.location == "pcp.cli"]
    assert len(found) <= 1
    return list(found[0].evidence["missing"]) if found else []


def _reverse(project: TxtInOutProject) -> Finding:
    (finding,) = [f for f in _findings(project) if f.location == "pcp.cli"]
    return finding


def _pcp_index(path: Path, filenames: tuple[str, ...]) -> WeatherCli:
    return WeatherCli(source_path=path, title="pcp.cli synthetic", filenames=filenames)


def _project_with_pcp_path(minimal_project: Path, tmp_path: Path, declared: str) -> Path:
    """Copy the minimal fixture to ``tmp_path/project`` with ``pcp_path`` set to ``declared``."""
    folder = tmp_path / "project"
    shutil.copytree(minimal_project, folder)
    cio = folder / "file.cio"
    text = cio.read_text(encoding="utf-8")
    assert "pcp_path          null" in text
    cio.write_text(text.replace("pcp_path          null", f"pcp_path          {declared}"), "utf-8")
    return folder


def _write_series(folder: Path, prefix: str = "") -> None:
    """Create the pcp series files where SWAT+ opens them: ``prefix + name``, relative to ``folder``."""
    for name in _PCP_SERIES:
        target = folder / f"{prefix}{name}"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("stub", encoding="utf-8")


def test_wx_null_path_looks_in_the_project_folder(minimal_project: Path, tmp_path: Path) -> None:
    folder = _project_with_pcp_path(minimal_project, tmp_path, "null")
    assert len(_missing_series(TxtInOutProject.read(folder))) == len(_PCP_SERIES)
    _write_series(folder)
    assert _missing_series(TxtInOutProject.read(folder)) == []


@pytest.mark.parametrize(
    ("declared", "prefix"),
    [
        # Quoted, so list-directed input keeps the slashes; resolved against
        # the project folder (SWAT+ runs in TxtInOut), not the process cwd.
        ("'../weather/'", "../weather/"),
        # The usual Windows form. SWAT+ concatenates path and name, so the
        # series sit at ``folder / (prefix + name)`` on every platform.
        ("weather\\", "weather\\"),
    ],
    ids=["quoted-relative-dir", "backslash-dir"],
)
def test_wx_series_resolved_through_declared_path(
    minimal_project: Path, tmp_path: Path, declared: str, prefix: str
) -> None:
    folder = _project_with_pcp_path(minimal_project, tmp_path, declared)
    _write_series(folder, prefix)
    assert _missing_series(TxtInOutProject.read(folder)) == []


def test_wx_declared_path_ignores_copies_in_the_project_folder(
    minimal_project: Path, tmp_path: Path
) -> None:
    # SWAT+ opens the series only through the declared directory, so files
    # sitting next to pcp.cli do not help.
    folder = _project_with_pcp_path(minimal_project, tmp_path, "'../weather/'")
    (tmp_path / "weather").mkdir()
    _write_series(folder)
    project = TxtInOutProject.read(folder)
    assert _missing_series(project) == list(_PCP_SERIES)
    first = _reverse(project)
    assert first.location == "pcp.cli"
    assert first.evidence["path_line"] == "pcp_path"
    assert first.evidence["declared_path"] == "'../weather/'"
    assert first.evidence["opened"] == "../weather/sta001.pcp"
    assert "file.cio sets pcp_path to" in first.message
    assert "SWAT+ opens '../weather/sta001.pcp', which does not exist" in first.message


def test_wx_unquoted_slash_path_is_cut_like_fortran(minimal_project: Path, tmp_path: Path) -> None:
    # List-directed input ends an unquoted value at '/', so SWAT+ reads
    # ``wx`` and opens ``wxsta001.pcp``; the files under wx/ are not found.
    folder = _project_with_pcp_path(minimal_project, tmp_path, "wx/")
    _write_series(folder, "wx/")
    project = TxtInOutProject.read(folder)
    assert len(_missing_series(project)) == len(_PCP_SERIES)
    assert _reverse(project).evidence["opened"] == "wxsta001.pcp"
    assert "stops reading the path at the first '/' or ','" in _reverse(project).message


def test_wx_path_without_trailing_separator_gets_a_hint(
    minimal_project: Path, tmp_path: Path
) -> None:
    # Path and name are joined without a separator: ``../weathersta001.pcp``.
    folder = _project_with_pcp_path(minimal_project, tmp_path, "'../weather'")
    _write_series(folder, "../weather/")
    project = TxtInOutProject.read(folder)
    assert len(_missing_series(project)) == len(_PCP_SERIES)
    assert _reverse(project).evidence["opened"] == "../weathersta001.pcp"
    assert "without a separator" in _reverse(project).message


def test_wx_path_longer_than_80_characters_is_truncated(
    minimal_project: Path, tmp_path: Path
) -> None:
    # The Fortran variable is character(len=80): the rest of the path is lost.
    long_dir = "../" + "w" * 90 + "/"
    folder = _project_with_pcp_path(minimal_project, tmp_path, f"'{long_dir}'")
    _write_series(folder, long_dir)
    project = TxtInOutProject.read(folder)
    assert len(_missing_series(project)) == len(_PCP_SERIES)
    assert _reverse(project).evidence["opened"] == long_dir[:80] + "sta001.pcp"
    assert "first 80 characters" in _reverse(project).message


def test_wx_source_consistency_clean_project(clean_setup_project: TxtInOutProject) -> None:
    # clean_setup_project drops pcp_cli, so the whole variable is skipped.
    assert _findings(clean_setup_project) == []


def test_wx_source_consistency_forward_gap(
    clean_setup_project: TxtInOutProject, tmp_path: Path
) -> None:
    # Station sta001 names "sta001.pcp"; a pcp.cli index missing that filename
    # should fire exactly one "not listed" finding.
    (tmp_path / "sta001.pcp").write_text("stub", encoding="utf-8")
    pcp = _pcp_index(tmp_path / "pcp.cli", filenames=("unrelated.pcp",))
    (tmp_path / "unrelated.pcp").write_text("stub", encoding="utf-8")
    project = clean_setup_project.model_copy(update={"folder": tmp_path, "pcp_cli": pcp})
    findings = _findings(project)
    forward = [f for f in findings if "does not list" in f.evidence.get("reason", "")]
    assert len(forward) == 1
    assert forward[0].evidence == {
        "reason": forward[0].evidence["reason"],
        "variable": "pcp",
        "index": "pcp.cli",
        "stations": ["sta001"],
    }
    assert forward[0].location == "weather-sta.cli"
    assert (
        "1 weather station(s) of weather-sta.cli name a pcp file that pcp.cli does not list: "
        in (forward[0].message)
    )


def test_wx_source_consistency_reverse_gap_flags_missing_file(
    clean_setup_project: TxtInOutProject, tmp_path: Path
) -> None:
    # pcp.cli lists sta001.pcp, but only a stub for *that one* lives on disk;
    # also list sta999.pcp that isn't on disk to trigger the reverse finding.
    (tmp_path / "sta001.pcp").write_text("stub", encoding="utf-8")
    pcp = _pcp_index(tmp_path / "pcp.cli", filenames=("sta001.pcp", "sta999.pcp"))
    project = clean_setup_project.model_copy(update={"folder": tmp_path, "pcp_cli": pcp})
    findings = _findings(project)
    reverse = [f for f in findings if f.location == "pcp.cli"]
    assert len(reverse) == 1
    assert reverse[0].evidence["missing"] == ["sta999.pcp"]
    assert "from sta999.pcp (file 2 of 2) on, 1 file(s) give no data" in reverse[0].message


def test_one_finding_per_index_however_many_files_are_missing(
    clean_setup_project: TxtInOutProject, tmp_path: Path
) -> None:
    names = tuple(f"sta{i:03d}.pcp" for i in range(1, 41))
    (tmp_path / "sta001.pcp").write_text("stub", encoding="utf-8")
    pcp = _pcp_index(tmp_path / "pcp.cli", filenames=names)
    project = clean_setup_project.model_copy(update={"folder": tmp_path, "pcp_cli": pcp})
    (finding,) = [f for f in _findings(project) if f.location == "pcp.cli"]
    assert len(finding.evidence["missing"]) == 39
    assert "39 of the 40 files pcp.cli lists are not in the project folder" in finding.message
    assert "(+31 more)" in finding.message


def test_wx_source_consistency_skips_sim_and_null(
    clean_setup_project: TxtInOutProject, tmp_path: Path
) -> None:
    # sta001.pcp is observed, sta002 uses sim. A pcp.cli listing only
    # sta001.pcp (and the file is on disk) should fire nothing.
    (tmp_path / "sta001.pcp").write_text("stub", encoding="utf-8")
    pcp = _pcp_index(tmp_path / "pcp.cli", filenames=("sta001.pcp",))
    project = clean_setup_project.model_copy(update={"folder": tmp_path, "pcp_cli": pcp})
    assert _findings(project) == []
