"""The choices SWAT+ Studio keeps for this computer, in the user's own folder.

``%LOCALAPPDATA%/SWATplus-ai/settings.json`` (:func:`~swatplus_studio.project_state.user_state_dir`),
outside every project: they belong to the computer, not to a project
someone may share.

* :func:`parallel_runs`: how many SWAT+ runs a sensitivity analysis, a
  calibration block or a validation runs at once.
  :data:`STANDARD_PARALLEL_RUNS` unless the user chose another number on
  the Settings screen (:func:`set_parallel_runs`), never more than the
  computer's logical cores (:func:`cores`).
"""

from __future__ import annotations

import json
import os
from typing import Any, Final

from swatplus_studio.project_state import user_state_dir

SETTINGS_NAME: Final = "settings.json"
STANDARD_PARALLEL_RUNS: Final = 4


def cores() -> int:
    """The computer's logical cores, the most runs it can run at once."""
    return os.cpu_count() or 1


def standard_parallel_runs() -> int:
    """:data:`STANDARD_PARALLEL_RUNS`, or every core on a computer with fewer."""
    return min(STANDARD_PARALLEL_RUNS, cores())


def parallel_runs() -> int:
    """The runs at once the user chose, at most :func:`cores`; else the standard number."""
    chosen = _read().get("parallel_runs")
    if isinstance(chosen, int) and not isinstance(chosen, bool) and chosen >= 1:
        return min(chosen, cores())
    return standard_parallel_runs()


def set_parallel_runs(runs: int) -> int:
    """Keep ``runs`` (1 to :func:`cores`) as the runs at once of this computer; returns it."""
    if isinstance(runs, bool) or not isinstance(runs, int) or not 1 <= runs <= cores():
        raise ValueError(f"runs at once must be a whole number from 1 to {cores()}, got {runs!r}")
    kept = _read()
    kept["parallel_runs"] = runs
    path = user_state_dir() / SETTINGS_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(kept, indent=2) + "\n", encoding="utf-8")
    return runs


def _read() -> dict[str, Any]:
    try:
        kept = json.loads((user_state_dir() / SETTINGS_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return kept if isinstance(kept, dict) else {}


__all__ = [
    "SETTINGS_NAME",
    "STANDARD_PARALLEL_RUNS",
    "cores",
    "parallel_runs",
    "set_parallel_runs",
    "standard_parallel_runs",
]
