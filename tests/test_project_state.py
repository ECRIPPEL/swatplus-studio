"""Where per-project state (logs, retrieval cache) lives: :mod:`swatplus_ai.project_state`."""

from __future__ import annotations

from pathlib import Path

import pytest

from swatplus_ai.project_state import (
    editor_project_root,
    project_logs_dir,
    project_outputs_cache_dir,
    project_retrieval_cache_dir,
    project_state_dir,
    resolve_txtinout_dir,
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
    assert project_state_dir(txtinout) == txtinout / ".swatplus-ai"
    assert project_logs_dir(txtinout) == txtinout / ".swatplus-ai" / "logs"
    assert project_retrieval_cache_dir(txtinout) == (
        txtinout / ".swatplus-ai" / "cache" / "retrieval"
    )
    assert project_outputs_cache_dir(txtinout) == txtinout / ".swatplus-ai" / "cache" / "outputs"


def test_editor_root_and_its_scenarios_share_one_state_dir(tmp_path: Path) -> None:
    root = _editor_project(tmp_path, "Default", "calib")
    expected = root / ".swatplus-ai"
    assert editor_project_root(root) == root
    assert project_state_dir(root) == expected
    for scenario in ("Default", "calib"):
        txtinout = root / "Scenarios" / scenario / "TxtInOut"
        assert editor_project_root(txtinout) == root
        assert project_state_dir(txtinout) == expected
    assert project_logs_dir(root) == expected / "logs"
    assert project_retrieval_cache_dir(root) == expected / "cache" / "retrieval"
    for scenario in ("Default", "calib"):
        txtinout = root / "Scenarios" / scenario / "TxtInOut"
        assert project_outputs_cache_dir(txtinout) == expected / "cache" / "outputs"


def test_editor_folder_names_match_case_insensitively(tmp_path: Path) -> None:
    txtinout = tmp_path / "proj" / "scenarios" / "default" / "txtinout"
    txtinout.mkdir(parents=True)
    assert project_state_dir(txtinout) == tmp_path / "proj" / ".swatplus-ai"


def test_relative_paths_are_resolved_against_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _editor_project(tmp_path)
    monkeypatch.chdir(root / "Scenarios" / "Default" / "TxtInOut")
    assert project_state_dir(Path(".")) == root / ".swatplus-ai"


def test_helpers_never_create_directories(tmp_path: Path) -> None:
    root = _editor_project(tmp_path)
    project_logs_dir(root)
    project_retrieval_cache_dir(root)
    project_outputs_cache_dir(root)
    assert not (root / ".swatplus-ai").exists()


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
