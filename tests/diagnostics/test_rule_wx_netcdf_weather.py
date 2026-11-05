"""Tests for rule ``wx.netcdf_weather`` and the netCDF weather layout.

SWAT+ Editor 3.2.0+ writes, for netCDF weather, ``netcdf.ncw`` into
climate slot 1, null into the ``pcp.cli`` .. ``wnd.cli`` slots and the
``.nc`` file name into the five ``<var>_path`` lines. The project is
read from disk so the parser's handling of that layout is covered too.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from swatplus_ai.diagnostics import DiagnosticEngine, Finding
from swatplus_ai.parser.txtinout import TxtInOutProject

_RULE = "wx.netcdf_weather"
# Netcdf_ncw.write header in the SWAT+ Editor (src/api/fileio/climate.py).
_NCW = (
    "netcdf.ncw: written by SWAT+ editor v3.2.0\n"
    "name  wgn  latitude  longitude  elevation  pcp  tmin  tmax  slr  hmd  wnd  pet\n"
    "s001  wgn001  -26.6  -52.2  813.0  1.0  1.0  1.0  null  null  null  null\n"
)


def _findings(project: TxtInOutProject) -> list[Finding]:
    engine = DiagnosticEngine.from_builtin_rules()
    return [f for f in engine.run(project, stage="setup") if f.rule_ref == _RULE]


def _netcdf_project(minimal_project: Path, tmp_path: Path) -> Path:
    project_dir = Path(shutil.copytree(minimal_project, tmp_path / "TxtInOut"))
    cio = project_dir / "file.cio"
    text = cio.read_text(encoding="utf-8")
    text = re.sub(
        r"^climate .*$",
        "climate  netcdf.ncw  weather-wgn.cli  null  null  null  null  null  null  null",
        text,
        flags=re.MULTILINE,
    )
    for var in ("pcp", "tmp", "slr", "hmd", "wnd"):
        text = re.sub(rf"^{var}_path .*$", f"{var}_path  era5_daily.nc", text, flags=re.MULTILINE)
    cio.write_text(text, encoding="utf-8")
    (project_dir / "netcdf.ncw").write_text(_NCW, encoding="utf-8")
    return project_dir


def test_silent_for_text_weather(clean_setup_project: TxtInOutProject) -> None:
    assert _findings(clean_setup_project) == []


def test_a_netcdf_setup_is_read_and_reported(minimal_project: Path, tmp_path: Path) -> None:
    project = TxtInOutProject.read(_netcdf_project(minimal_project, tmp_path))
    # netcdf.ncw is not read as weather-sta.cli, and weather-sta.cli next to
    # it is not what SWAT+ opens.
    assert project.weather_sta is None
    assert project.pcp_cli is None
    (f,) = _findings(project)
    assert f.severity == "error"
    assert f.location == "file.cio"
    assert f.evidence == {"stations": "netcdf.ncw", "nc_files": "era5_daily.nc"}
    assert "has no netCDF reader" in f.message
    assert "write the weather as text files" in f.message
    # The weather rules that need the stations are skipped.
    engine = DiagnosticEngine.from_builtin_rules()
    refs = {x.rule_ref for x in engine.run(project, stage="setup")}
    assert "wx.source_consistency" not in refs
