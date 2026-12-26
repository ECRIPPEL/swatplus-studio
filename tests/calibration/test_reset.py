"""Tests for the Calibration screen's "Reset all" (``swatplus_studio.calibration.reset``)."""

from __future__ import annotations

from pathlib import Path

from swatplus_studio.calibration.reset import delete_screen_calibrations
from swatplus_studio.project_state import (
    project_calibration_runs_dir,
    project_validation_runs_dir,
    project_workers_dir,
)


def _touch(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x", encoding="utf-8")
    return path


def test_the_screen_calibrations_their_models_and_the_validations_go(tmp_path: Path) -> None:
    project = tmp_path / "TxtInOut"
    project.mkdir()
    cache = tmp_path / "cache"
    runs = project_calibration_runs_dir(project)
    for name in ("v1", "v2"):
        _touch(runs / name / "iteration1" / "runs" / "scores.csv")
        _touch(project_workers_dir(project) / f"calibration-{name}" / "w01" / "file.cio")
        _touch(cache / f"calibrated-{name}.json")
        _touch(cache / f"channel_sdmorph_day.calibrated-{name}.parquet")
    command_line = _touch(runs / "uru_v1" / "calibration.json")  # the user's own folder
    other_model = _touch(cache / "calibrated-uru_v1.json")
    last_run = _touch(cache / "channel_sdmorph_day.parquet")  # the Run's results
    validation = _touch(project_validation_runs_dir(project) / "v1" / "scores.csv").parent

    assert delete_screen_calibrations(project, cache) == ("v1", "v2")

    assert sorted(p.name for p in runs.iterdir()) == ["uru_v1"]
    assert command_line.is_file() and other_model.is_file() and last_run.is_file()
    assert not list(cache.glob("*calibrated-v*"))
    assert not list(project_workers_dir(project).glob("calibration-v*"))
    assert not validation.exists()


def test_nothing_to_delete(tmp_path: Path) -> None:
    """A project that never calibrated: nothing goes, and no folder is made."""
    project = tmp_path / "TxtInOut"
    project.mkdir()
    assert delete_screen_calibrations(project, tmp_path / "cache") == ()
    assert not project_calibration_runs_dir(project).exists()
