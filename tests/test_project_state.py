"""Where per-project state lives (``<TxtInOut>/swatplusai``): :mod:`swatplus_ai.project_state`."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from swatplus_ai.project_state import (
    default_project_name,
    editor_project_root,
    open_project_state,
    project_logs_dir,
    project_outputs_cache_dir,
    project_retrieval_cache_dir,
    project_setup_check_file,
    project_state_dir,
    read_project_name,
    resolve_txtinout_dir,
    write_project_name,
)


def _editor_project(base: Path, *scenarios: str) -> Path:
    """Create ``base/MyBasin`` shaped like a SWAT+ Editor project."""
    root = base / "MyBasin"
    (root / "Watershed").mkdir(parents=True)
    (root / "MyBasin.sqlite").write_bytes(b"")
    for name in scenarios or ("Default",):
        (root / "Scenarios" / name / "TxtInOut").mkdir(parents=True)
        (root / "Scenarios" / name / "Results").mkdir()
    return root


def test_bare_txtinout_keeps_state_inside_itself(tmp_path: Path) -> None:
    txtinout = tmp_path / "dump" / "TxtInOut"
    txtinout.mkdir(parents=True)
    assert editor_project_root(txtinout) is None
    assert project_state_dir(txtinout) == txtinout / "swatplusai"
    assert project_logs_dir(txtinout) == txtinout / "swatplusai" / "logs"
    assert project_retrieval_cache_dir(txtinout) == (
        txtinout / "swatplusai" / "cache" / "retrieval"
    )
    assert project_outputs_cache_dir(txtinout) == txtinout / "swatplusai" / "cache" / "outputs"


def test_each_scenario_keeps_its_state_in_its_txtinout(tmp_path: Path) -> None:
    root = _editor_project(tmp_path, "Default", "calib")
    default = root / "Scenarios" / "Default" / "TxtInOut" / "swatplusai"
    assert editor_project_root(root) == root
    assert project_state_dir(root) == default  # the root opens its Default scenario
    for scenario in ("Default", "calib"):
        txtinout = root / "Scenarios" / scenario / "TxtInOut"
        assert project_state_dir(txtinout) == txtinout / "swatplusai"
        assert project_outputs_cache_dir(txtinout) == txtinout / "swatplusai" / "cache" / "outputs"
    assert project_logs_dir(root) == default / "logs"
    assert project_retrieval_cache_dir(root) == default / "cache" / "retrieval"
    assert project_setup_check_file(root) == default / "setup_check.json"


def test_an_ambiguous_editor_root_keeps_its_state_in_itself(tmp_path: Path) -> None:
    root = _editor_project(tmp_path, "calib", "valid")
    assert project_state_dir(root) == root / "swatplusai"


def test_relative_paths_are_resolved_against_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _editor_project(tmp_path)
    txtinout = root / "Scenarios" / "Default" / "TxtInOut"
    monkeypatch.chdir(txtinout)
    assert project_state_dir(Path(".")) == txtinout / "swatplusai"


def test_helpers_never_create_directories(tmp_path: Path) -> None:
    root = _editor_project(tmp_path)
    project_logs_dir(root)
    project_retrieval_cache_dir(root)
    project_outputs_cache_dir(root)
    assert not list(root.rglob("swatplusai"))


def test_opening_creates_the_folder_and_project_json(tmp_path: Path) -> None:
    txtinout = tmp_path / "URU"
    txtinout.mkdir()
    state = open_project_state(txtinout, version="9.9")
    assert state == txtinout / "swatplusai"
    first = json.loads((state / "project.json").read_text(encoding="utf-8"))
    assert first["name"] == "URU"
    assert first["txtinout"] == str(txtinout)
    assert first["swatplus_ai_version"] == "9.9"
    assert first["first_opened"] == first["last_opened"]
    # A later opening keeps the first one and what other parts wrote.
    (state / "project.json").write_text(
        json.dumps(first | {"first_opened": "2026-01-01T00:00:00", "observed": "C:/obs"}),
        encoding="utf-8",
    )
    again = json.loads((open_project_state(txtinout, version="9.9") / "project.json").read_text())
    assert again["first_opened"] == "2026-01-01T00:00:00"
    assert again["observed"] == "C:/obs"


def test_a_txtinout_folder_is_named_after_the_folder_above_it(tmp_path: Path) -> None:
    plain = tmp_path / "Mobile18" / "TxtInOut"
    plain.mkdir(parents=True)
    assert default_project_name(plain) == "Mobile18"
    editor = _editor_project(tmp_path)  # MyBasin/Scenarios/Default/TxtInOut
    assert default_project_name(editor) == "MyBasin"
    assert default_project_name(editor / "Scenarios" / "Default" / "TxtInOut") == "MyBasin"
    named = tmp_path / "URU"
    named.mkdir()
    assert default_project_name(named) == "URU"


def test_the_name_the_user_gives_stays_across_openings(tmp_path: Path) -> None:
    txtinout = tmp_path / "Mobile18" / "TxtInOut"
    txtinout.mkdir(parents=True)
    state = open_project_state(txtinout, version="9.9")
    first = json.loads((state / "project.json").read_text(encoding="utf-8"))
    assert (first["name"], first["named"]) == ("Mobile18", False)
    assert read_project_name(txtinout) == ("Mobile18", False)
    assert write_project_name(txtinout, "  Mobile   Bay, 2018  ") == "Mobile Bay, 2018"
    open_project_state(txtinout, version="9.9")  # a later opening keeps it
    assert read_project_name(txtinout) == ("Mobile Bay, 2018", True)
    again = json.loads((state / "project.json").read_text(encoding="utf-8"))
    assert again["first_opened"] == first["first_opened"] and again["named"] is True
    with pytest.raises(ValueError, match="give the project a name"):
        write_project_name(txtinout, "   ")
    with pytest.raises(ValueError, match="at most 80"):
        write_project_name(txtinout, "x" * 81)


def test_opening_moves_an_older_state_folder_in(tmp_path: Path) -> None:
    txtinout = tmp_path / "TxtInOut"
    (txtinout / ".swatplus-ai" / "logs").mkdir(parents=True)
    (txtinout / ".swatplus-ai" / "logs" / "session-1.jsonl").write_text("{}\n", encoding="utf-8")
    state = open_project_state(txtinout, version="9.9")
    assert (state / "logs" / "session-1.jsonl").is_file()
    assert not (txtinout / ".swatplus-ai").exists()


def test_resolve_txtinout_dir(tmp_path: Path) -> None:
    txtinout = tmp_path / "TxtInOut"
    txtinout.mkdir()
    assert resolve_txtinout_dir(txtinout) == txtinout

    root = _editor_project(tmp_path / "a", "Default", "calib")
    assert resolve_txtinout_dir(root) == root / "Scenarios" / "Default" / "TxtInOut"
    scenario = root / "Scenarios" / "calib" / "TxtInOut"
    assert resolve_txtinout_dir(scenario) == scenario

    single = _editor_project(tmp_path / "b", "calib")
    assert resolve_txtinout_dir(single) == single / "Scenarios" / "calib" / "TxtInOut"


def test_resolve_txtinout_dir_rejects_ambiguous_editor_root(tmp_path: Path) -> None:
    root = _editor_project(tmp_path, "calib", "valid")
    with pytest.raises(ValueError, match=r"calib, valid"):
        resolve_txtinout_dir(root)
