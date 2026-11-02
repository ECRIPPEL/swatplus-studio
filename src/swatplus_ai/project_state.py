"""Where SWAT+ai keeps per-project state: session logs and caches.

Everything SWAT+ai writes while analysing a project lives inside that
project, under one ``.swatplus-ai/`` directory, never relative to
whatever directory the command happened to be launched from:

* ``<state>/logs/session-<uuid>.jsonl``: telemetry session logs;
* ``<state>/cache/retrieval/``: the I/O docs corpus, its manifest and
  the BM25 index;
* ``<state>/cache/outputs/``: parquet copies of the daily / monthly
  output files, one subfolder per TxtInOut (regenerable, always safe
  to delete).

The user-level telemetry on/off flag is a preference, not project
data, and stays in ``~/.swatplus-ai/config.toml``
(:mod:`swatplus_ai.telemetry.config`).

Two project shapes are recognised:

* a **SWAT+ Editor project**: a root folder with
  ``Scenarios/<name>/TxtInOut/`` underneath. Passing the root, or any
  ``<root>/Scenarios/<name>/TxtInOut`` folder, puts the state in
  ``<root>/.swatplus-ai/`` so every scenario of one project shares it;
* a **bare TxtInOut** folder (a copy or dump outside an Editor
  project): the state goes in ``<TxtInOut>/.swatplus-ai/``.

The helpers only compute paths; none of them creates a directory.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Final

STATE_DIR_NAME: Final = ".swatplus-ai"
_SCENARIOS_DIR: Final = "Scenarios"
_TXTINOUT_DIR: Final = "TxtInOut"
_DEFAULT_SCENARIO: Final = "Default"


def _absolute(path: Path) -> Path:
    # ``os.path.abspath`` normalises ``..`` without resolving symlinks or
    # Windows short names, so returned paths stay the ones the user typed.
    return Path(os.path.abspath(path))


def _scenario_txtinouts(root: Path) -> list[Path]:
    scenarios = root / _SCENARIOS_DIR
    if not scenarios.is_dir():
        return []
    return sorted(p / _TXTINOUT_DIR for p in scenarios.iterdir() if (p / _TXTINOUT_DIR).is_dir())


def is_editor_project_root(path: Path) -> bool:
    """True when ``path`` holds at least one ``Scenarios/<name>/TxtInOut/``."""
    return bool(_scenario_txtinouts(_absolute(path)))


def editor_project_root(path: Path) -> Path | None:
    """Return the SWAT+ Editor project root ``path`` belongs to, or ``None``.

    ``path`` may be the root itself or a ``<root>/Scenarios/<name>/TxtInOut``
    folder. Folder names are compared case-insensitively because the
    Editor runs on Windows, where ``scenarios/default/txtinout`` is the
    same folder.
    """
    absolute = _absolute(path)
    if is_editor_project_root(absolute):
        return absolute
    if (
        absolute.name.lower() == _TXTINOUT_DIR.lower()
        and absolute.parent.parent.name.lower() == _SCENARIOS_DIR.lower()
    ):
        return absolute.parent.parent.parent
    return None


def resolve_txtinout_dir(path: Path) -> Path:
    """Return the ``TxtInOut`` folder to parse for a ``check`` / ``serve`` path.

    A TxtInOut folder (inside an Editor project or not) is returned as
    given. An Editor project root resolves to ``Scenarios/Default/TxtInOut``,
    the scenario the Editor writes and runs, or to the only scenario
    when there is exactly one.

    :raises ValueError: when ``path`` is an Editor root with several
        scenarios and none of them is ``Default``.
    """
    absolute = _absolute(path)
    candidates = _scenario_txtinouts(absolute)
    if not candidates:
        return Path(path)
    default = absolute / _SCENARIOS_DIR / _DEFAULT_SCENARIO / _TXTINOUT_DIR
    if default.is_dir():
        return default
    if len(candidates) == 1:
        return candidates[0]
    names = ", ".join(p.parent.name for p in candidates)
    raise ValueError(
        f"{path} is a SWAT+ Editor project with several scenarios ({names}) and no "
        "'Default' scenario; pass the TxtInOut folder of the scenario to analyse."
    )


def project_state_dir(path: Path) -> Path:
    """Return the ``.swatplus-ai/`` state directory for the project at ``path``.

    ``<root>/.swatplus-ai`` for an Editor project root or a TxtInOut
    folder inside one; ``<path>/.swatplus-ai`` for anything else (a bare
    TxtInOut dump, or an arbitrary working directory).
    """
    root = editor_project_root(path)
    base = root if root is not None else _absolute(path)
    return base / STATE_DIR_NAME


def project_logs_dir(path: Path) -> Path:
    """Session-log directory for the project at ``path``."""
    return project_state_dir(path) / "logs"


def project_chats_dir(path: Path) -> Path:
    """Saved chat transcripts (``swatplus-ai chat``) of the project at ``path``."""
    return project_state_dir(path) / "chats"


def project_retrieval_cache_dir(path: Path) -> Path:
    """Retrieval cache directory (corpus, manifest, index) for ``path``."""
    return project_state_dir(path) / "cache" / "retrieval"


def project_outputs_cache_dir(path: Path) -> Path:
    """Parquet cache directory for the output series of the project at ``path``.

    Every scenario of an Editor project shares this directory; the
    series reader adds one level per TxtInOut below it.
    """
    return project_state_dir(path) / "cache" / "outputs"


__all__ = [
    "STATE_DIR_NAME",
    "editor_project_root",
    "is_editor_project_root",
    "project_chats_dir",
    "project_logs_dir",
    "project_outputs_cache_dir",
    "project_retrieval_cache_dir",
    "project_state_dir",
    "resolve_txtinout_dir",
]
