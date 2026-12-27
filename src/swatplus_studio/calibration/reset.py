"""Delete every calibration set up on the screen, keeping its setup.

The Calibration screen's "Reset all": the runs of every block go, with
what they left behind, so the next calibration starts from nothing with
the Data, Criteria and Parameters as they are (the setup is kept apart,
in the project's settings, and is not touched here). What goes, in the
project's ``swatplus_studio_v1``:

* each screen calibration folder ``runs/calibration/v<N>`` (its blocks'
  runs and tables, its ``calibration.json`` and its final ranges);
* its worker copies, ``app/cache/workers/calibration-v<N>``;
* the calibrated model it gave the Evaluation, in the results cache
  (``calibrated-v<N>.json`` and ``*.calibrated-v<N>.parquet``);
* the validations, ``runs/validation/v<N>``, their worker copies
  (``app/cache/workers/validation-v<N>``) and the validated models they
  gave the Evaluation (``validated-v<N>.json`` and ``*.validated-v<N>.parquet``).

A calibration started from the command line (``<name>_v<N>``) is the
user's own folder and stays.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Final

from swatplus_studio.calibration.postprocess import MODEL_PREFIX
from swatplus_studio.project_state import (
    project_calibration_runs_dir,
    project_validation_runs_dir,
    project_workers_dir,
)
from swatplus_studio.validation import VALIDATED_PREFIX

SCREEN_FOLDER: Final = re.compile(r"v\d+")


def _screen_folders(parent: Path) -> list[Path]:
    if not parent.is_dir():
        return []
    return sorted(p for p in parent.iterdir() if p.is_dir() and SCREEN_FOLDER.fullmatch(p.name))


def delete_screen_calibrations(project: Path, cache_dir: Path) -> tuple[str, ...]:
    """Delete the project's screen calibrations, their models and the validations.

    ``project`` is the TxtInOut folder and ``cache_dir`` its results cache
    (where the calibrated models are). Returns the calibration folders
    deleted (``v1``, ``v2``...). A file that cannot be deleted raises
    :class:`OSError` and leaves the rest as it was by then.
    """
    project = Path(project)
    cache_dir = Path(cache_dir)
    deleted: list[str] = []
    for folder in _screen_folders(project_calibration_runs_dir(project)):
        shutil.rmtree(folder)
        shutil.rmtree(
            project_workers_dir(project) / f"calibration-{folder.name}", ignore_errors=True
        )
        _delete_model(cache_dir, f"{MODEL_PREFIX}{folder.name}")
        deleted.append(folder.name)
    for folder in _screen_folders(project_validation_runs_dir(project)):
        shutil.rmtree(folder)
        shutil.rmtree(
            project_workers_dir(project) / f"validation-{folder.name}", ignore_errors=True
        )
        _delete_model(cache_dir, f"{VALIDATED_PREFIX}{folder.name}")
    return tuple(deleted)


def _delete_model(cache_dir: Path, model: str) -> None:
    """A model's files in the results cache: its ``.json`` and its parquet files."""
    if cache_dir.is_dir():
        for path in [cache_dir / f"{model}.json", *cache_dir.glob(f"*.{model}.parquet")]:
            path.unlink(missing_ok=True)


__all__ = ["delete_screen_calibrations"]
