"""Where SWAT+ai keeps per-project state: the ``swatplusai/`` folder.

Everything SWAT+ai keeps for a project lives inside that project, in one
``swatplusai/`` folder inside its TxtInOut, never relative to whatever
directory the command happened to be launched from:

* ``<state>/project.json``: what SWAT+ai knows about the project (name,
  folder, version that wrote it, first and last opening). The name is the
  user's once they give one (``named``); until then it is the project's
  folder name, the folder above it for a ``TxtInOut`` folder;
* ``<state>/setup_check.json``: the last setup check the UI ran;
* ``<state>/logs/session-<uuid>.jsonl``: telemetry session logs;
* ``<state>/chats/``: saved assistant transcripts;
* ``<state>/runs/``: calibration and batch-run folders;
* ``<state>/topology/``: the basin graph tables of ``swatplus-ai topology``;
* ``<state>/cache/retrieval/``: the I/O docs corpus, its manifest and
  the BM25 index;
* ``<state>/cache/outputs/``: parquet copies of the daily / monthly
  output files (regenerable, always safe to delete).

SWAT+ reads only the files of its TxtInOut, and the batch runner copies
only files into its workers, so the folder is never part of a run.

The user-level telemetry on/off flag is a preference, not project
data, and stays in ``~/.swatplus-ai/config.toml``
(:mod:`swatplus_ai.telemetry.config`).

A path may name a TxtInOut folder or a **SWAT+ Editor project** root
(``Scenarios/<name>/TxtInOut/`` underneath); a root's state goes into
the TxtInOut :func:`resolve_txtinout_dir` picks (``Default``, or the only
scenario). Each scenario therefore keeps its own state.

The path helpers only compute paths; :func:`open_project_state`
creates the folder (moving an older ``.swatplus-ai/`` in) and writes
``project.json``.
"""

from __future__ import annotations

import datetime
import json
import os
from pathlib import Path
from typing import Final

STATE_DIR_NAME: Final = "swatplusai"
# Where versions up to 0.3 kept the state (the Editor root, or the TxtInOut).
LEGACY_STATE_DIR_NAME: Final = ".swatplus-ai"
PROJECT_FILE_NAME: Final = "project.json"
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
    """Return the ``swatplusai/`` state folder of the project at ``path``.

    ``<TxtInOut>/swatplusai`` for a TxtInOut folder or the TxtInOut an
    Editor project root resolves to; ``<path>/swatplusai`` for anything
    else (an Editor root whose scenario cannot be picked, or an arbitrary
    working directory).
    """
    try:
        txtinout = resolve_txtinout_dir(path)
    except ValueError:
        txtinout = Path(path)
    return _absolute(txtinout) / STATE_DIR_NAME


def project_logs_dir(path: Path) -> Path:
    """Session-log directory for the project at ``path``."""
    return project_state_dir(path) / "logs"


def project_chats_dir(path: Path) -> Path:
    """Saved chat transcripts (``swatplus-ai chat``) of the project at ``path``."""
    return project_state_dir(path) / "chats"


def user_state_dir() -> Path:
    """The user's own SWAT+ai folder, outside every project: ``%LOCALAPPDATA%/SWATplus-ai``.

    The desktop app keeps its log there. What a project folder must not
    decide, such as the program SWAT+ai runs, is kept here: a project may
    come from someone else.
    """
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "SWATplus-ai"


def project_retrieval_cache_dir(path: Path) -> Path:
    """Retrieval cache directory (corpus, manifest, index) for ``path``."""
    return project_state_dir(path) / "cache" / "retrieval"


def project_setup_check_file(path: Path) -> Path:
    """The last setup check of the project at ``path``, as the UI's Setup Check screen ran it."""
    return project_state_dir(path) / "setup_check.json"


def project_setup_findings_file(path: Path) -> Path:
    """The findings of that last setup check, whole, read back when the project opens."""
    return project_state_dir(path) / "setup_check_findings.json"


def default_project_name(path: Path) -> str:
    """The name a project shows until the user gives one.

    The TxtInOut folder's name, unless it is ``TxtInOut`` (every project's):
    then the SWAT+ Editor project's folder, else the folder above it.
    """
    txtinout = _absolute(resolve_txtinout_dir(path))
    if txtinout.name.lower() != _TXTINOUT_DIR.lower():
        return txtinout.name
    root = editor_project_root(txtinout)
    if root is not None:
        return root.name
    return txtinout.parent.name or txtinout.name


def _manifest(path: Path) -> dict[str, object]:
    try:
        known = json.loads(
            (project_state_dir(path) / PROJECT_FILE_NAME).read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return {}
    return known if isinstance(known, dict) else {}


def read_project_name(path: Path) -> tuple[str, bool]:
    """The project's name and whether the user gave it (else the default)."""
    known = _manifest(path)
    name = known.get("name")
    if known.get("named") and isinstance(name, str) and name.strip():
        return name.strip(), True
    return default_project_name(path), False


def write_project_name(path: Path, name: str) -> str:
    """Keep ``name`` as the project's name (``project.json``); returns it, trimmed."""
    name = " ".join(name.split())
    if not name:
        raise ValueError("give the project a name")
    if len(name) > _MAX_NAME:
        raise ValueError(f"a project name has at most {_MAX_NAME} characters")
    state = project_state_dir(path)
    state.mkdir(parents=True, exist_ok=True)
    record = _manifest(path) | {"name": name, "named": True}
    (state / PROJECT_FILE_NAME).write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return name


_MAX_NAME: Final = 80


def open_project_state(path: Path, *, version: str) -> Path:
    """Create the project's ``swatplusai/`` folder if needed and record this opening.

    An older ``.swatplus-ai/`` inside the TxtInOut is moved in (renamed)
    when the new folder does not exist yet. ``project.json`` keeps the
    first opening and is updated with this one (``version`` is the
    SWAT+ai version opening it). Returns the folder.
    """
    state = project_state_dir(path)
    legacy = state.parent / LEGACY_STATE_DIR_NAME
    if not state.exists() and legacy.is_dir():
        legacy.rename(state)
    state.mkdir(parents=True, exist_ok=True)
    # Where the user puts the observed data (a Weather Extractor download).
    (state / "observed").mkdir(exist_ok=True)
    manifest = state / PROJECT_FILE_NAME
    try:
        known = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        known = {}
    if not isinstance(known, dict):
        known = {}
    now = datetime.datetime.now().isoformat(timespec="seconds")
    named = bool(known.get("named")) and isinstance(known.get("name"), str)
    record = {
        "name": known["name"] if named else default_project_name(state.parent),
        "named": named,
        "txtinout": str(state.parent),
        "first_opened": known.get("first_opened", now),
        "last_opened": now,
        "swatplus_ai_version": version,
    }
    manifest.write_text(json.dumps(known | record, indent=2) + "\n", encoding="utf-8")
    return state


def project_observed_dir(path: Path) -> Path:
    """The observed stations imported for the project, in the multisite layout."""
    return project_state_dir(path) / "observed"


def project_outputs_cache_dir(path: Path) -> Path:
    """Parquet cache directory for the output series of the project at ``path``.

    The series reader adds one level per TxtInOut below it.
    """
    return project_state_dir(path) / "cache" / "outputs"


__all__ = [
    "LEGACY_STATE_DIR_NAME",
    "PROJECT_FILE_NAME",
    "STATE_DIR_NAME",
    "editor_project_root",
    "is_editor_project_root",
    "open_project_state",
    "project_chats_dir",
    "project_logs_dir",
    "project_observed_dir",
    "project_outputs_cache_dir",
    "project_retrieval_cache_dir",
    "project_setup_check_file",
    "project_state_dir",
    "resolve_txtinout_dir",
]
