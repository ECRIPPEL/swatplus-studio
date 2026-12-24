"""Tests for the setup rules on values older SWAT+ Editor versions wrote.

``setup.sol.null_values`` (``null`` in ``soils.sol``, Editor < 3.0.6),
``setup.hru.data_ids`` (``hru-data.hru`` ids, Editor < 3.2.1) and
``setup.cha.min_width_depth`` (``hyd-sed-lte.cha`` below 0.001 m, Editor
< 3.1.2). Projects are read from disk so the parser's handling is
covered too.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest

from swatplus_studio.diagnostics import DiagnosticEngine, Finding
from swatplus_studio.parser.txtinout import TxtInOutProject

_RULES = ("setup.sol.null_values", "setup.hru.data_ids", "setup.cha.min_width_depth")


def _findings(project: TxtInOutProject, rule: str) -> list[Finding]:
    engine = DiagnosticEngine.from_builtin_rules()
    return [f for f in engine.run(project, stage="setup") if f.rule_ref == rule]


def _copy(minimal_project: Path, tmp_path: Path) -> Path:
    return Path(shutil.copytree(minimal_project, tmp_path / "TxtInOut"))


@pytest.mark.parametrize("rule", _RULES)
def test_silent_on_the_clean_project(clean_setup_project: TxtInOutProject, rule: str) -> None:
    assert _findings(clean_setup_project, rule) == []


def test_soil_nulls_take_the_swat_defaults(minimal_project: Path, tmp_path: Path) -> None:
    folder = _copy(minimal_project, tmp_path)
    sol = folder / "soils.sol"
    lines = sol.read_text(encoding="utf-8").splitlines()
    # clay_soil: null in perc_crk; its layer: null in rock (the 9th value).
    lines[5] = re.sub(r"0\.50000(\s+clay)$", r"null\1", lines[5])
    layer = lines[6].split()
    layer[8] = "null"
    lines[6] = "  ".join(layer)
    sol.write_text("\n".join(lines) + "\n", encoding="utf-8")

    project = TxtInOutProject.read(folder)
    clay = project.soils_sol.by_name("clay_soil")
    assert clay is not None
    assert (clay.dp_tot, clay.anion_excl, clay.perc_crk) == (2000.0, 0.5, 0.01)
    assert clay.texture == ""  # after the failed value, never read
    (ly,) = clay.layers
    assert (ly.dp, ly.sand) == (2000.0, 15.0)  # before the null, as written
    assert (ly.rock, ly.alb, ly.usle_k, ly.ph) == (0.0, 0.1, 0.2, 0.0)  # defaults from there on

    (f,) = _findings(project, "setup.sol.null_values")
    assert f.evidence["count"] == 2
    assert f.evidence["values"] == "clay_soil (line 6) perc_crk, clay_soil (line 7) rock"
    assert "SWAT+ Editor v3.0.6 and newer write 0" in f.message


def test_a_null_texture_is_text_not_a_failed_read(minimal_project: Path, tmp_path: Path) -> None:
    folder = _copy(minimal_project, tmp_path)
    sol = folder / "soils.sol"
    sol.write_text(
        sol.read_text(encoding="utf-8").replace("  loam\n", "  null\n", 1), encoding="utf-8"
    )
    project = TxtInOutProject.read(folder)
    assert _findings(project, "setup.sol.null_values") == []


def _write_hru_ids(folder: Path, ids: tuple[int, int]) -> None:
    hru = folder / "hru-data.hru"
    lines = hru.read_text(encoding="utf-8").splitlines()
    for row, new_id in zip((2, 3), ids, strict=True):
        lines[row] = re.sub(r"^\s*\d+", f"{new_id:8d}", lines[row])
    hru.write_text("\n".join(lines) + "\n", encoding="utf-8")


@pytest.mark.parametrize(
    ("ids", "effects"),
    [
        # The largest id is the number of records read.
        ((0, 1), "not read: hru00002; ids with no record: 1"),
        ((1, 1), "not read: hru00002"),
        ((2, 2), "overwritten: hru00001 by hru00002 (id 2); ids with no record: 1"),
        ((1, 3), "ids with no record: 2"),
    ],
)
def test_hru_ids_swat_reads_differently(
    minimal_project: Path, tmp_path: Path, ids: tuple[int, int], effects: str
) -> None:
    folder = _copy(minimal_project, tmp_path)
    _write_hru_ids(folder, ids)
    (f,) = _findings(TxtInOutProject.read(folder), "setup.hru.data_ids")
    assert f.evidence["effects"] == effects
    assert "SWAT+ Editor v3.2.1 and newer" in f.message


def test_hru_ids_in_another_order_are_read_whole(minimal_project: Path, tmp_path: Path) -> None:
    folder = _copy(minimal_project, tmp_path)
    _write_hru_ids(folder, (2, 1))
    assert _findings(TxtInOutProject.read(folder), "setup.hru.data_ids") == []


def test_channel_width_or_depth_below_the_editor_minimum(
    minimal_project: Path, tmp_path: Path
) -> None:
    folder = _copy(minimal_project, tmp_path)
    cha = folder / "hyd-sed-lte.cha"
    cha.write_text(
        cha.read_text(encoding="utf-8").replace(
            "hydcha001 1 100.0 2.5 ", "hydcha001 1 100.0 0.00001 "
        ),
        encoding="utf-8",
    )
    (f,) = _findings(TxtInOutProject.read(folder), "setup.cha.min_width_depth")
    assert f.evidence == {"count": 1, "channels": "hydcha001 (wd 100, dp 1e-05)"}
