"""Where SWAT+ Studio keeps per-project state: the ``swatplus_studio_v1/`` folder.

Everything SWAT+ Studio keeps for a project lives inside that project, in one
``swatplus_studio_v1/`` folder inside its TxtInOut, never relative to whatever
directory the command happened to be launched from. The folder has the
user's data and results on top, and SWAT+ Studio's own files in ``app/``:

* ``project.json``: the project's record (:mod:`swatplus_studio.project_record`):
  its name (the user's once they give one, ``named``; until then the
  project's folder name, the folder above it for a ``TxtInOut`` folder),
  folder, first and last opening and the SWAT+ Studio version that opened it
  last, the versions its input files were written by and for, its last
  setup check, and every run, sensitivity analysis and calibration, kept
  for the user and read by the assistant;
* ``observed/``: the observed data imported on Home. ``streamflow/``
  holds the stations paired with channels (``obs_index.csv``,
  ``stations.json``, ``stations_daily.csv`` and one daily and one monthly
  CSV per paired channel); ``et/`` the observed ET by landscape unit
  (``et_lsu.csv``, ``et_lsu.json``); ``bfi/`` the observed baseflow index
  the calibration uses (``bfi_proxy.csv``). The folder itself is where a
  Weather Extractor download may be put;
* ``runs/``: what SWAT+ ran. ``simulation/`` the Run screen's run (the
  console in ``swatplus_stdout.txt``, the first ``time.sim`` and
  ``print.prt`` in ``original/``); ``sensitivity/v<N>/``,
  ``calibration/v<N>/`` (``<name>_v<N>/`` for a command-line calibration)
  and ``validation/v<N>/``, one folder per analysis;
* ``exports/``: the CSV files saved from the screens;
* ``app/``: SWAT+ Studio's own files, which the user has no need to open:
  ``settings/`` (the Calibration and Sensitivity screens'
  choices, the last download folder searched), ``results/`` (the last
  setup check), ``chats/`` (assistant transcripts), ``logs/`` (telemetry
  session logs), ``topology/`` (the basin graph tables of
  ``swatplus-studio topology``) and ``cache/``, which is always safe to
  delete: the I/O docs corpus (``retrieval/``), parquet copies of the
  output files (``outputs/``) and the worker copies of the runs in
  progress (``workers/``).

Projects written by versions up to 1.0.0 had every file at the top of
``swatplus_studio_v1/``, and 1.1.0 kept ``project.json`` in ``app/``;
:func:`open_project_state` moves them into this layout.

SWAT+ reads only the files of its TxtInOut, and the batch runner copies
only files into its workers, so the folder is never part of a run.

The user-level telemetry on/off flag is a preference, not project
data, and stays in ``~/.swatplus-ai/config.toml``
(:mod:`swatplus_studio.telemetry.config`). What a project folder must not
decide (the SWAT+ executable to run) is kept in :func:`user_state_dir`.

A TxtInOut may hold several SWAT+ Studio projects, one per **subproject**
folder: ``swatplus_studio_v1``, then ``swatplus_studio_v2``, ``_v3``...,
each started from zero by "Restart project" (:func:`new_subproject`),
the earlier ones kept as they were. :func:`project_state_dir` names the
one open (:func:`use_subproject`), else the one opened last. The
project's name is one for all of them.

A path may name a TxtInOut folder or a **SWAT+ Editor project** root
(``Scenarios/<name>/TxtInOut/`` underneath); a root's state goes into
the TxtInOut :func:`resolve_txtinout_dir` picks (``Default``, or the only
scenario). Each scenario therefore keeps its own state.

The path helpers only compute paths; :func:`open_project_state`
creates the folder (moving an older ``.swatplus-ai/`` in, and an older
layout into this one) and writes ``project.json``.
"""

from __future__ import annotations

import contextlib
import datetime
import json
import logging
import os
import shutil
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any, Final

_LOG = logging.getLogger(__name__)

# The folder of a project's first SWAT+ Studio project; the next ones
# ("Restart project") take the next numbers.
STATE_DIR_PREFIX: Final = "swatplus_studio_v"
STATE_DIR_NAME: Final = f"{STATE_DIR_PREFIX}1"
# The same folders as versions up to 1.2 named them: swatplusai, swatplusai2...
# They are renamed the first time the project is used (:func:`_rename_earlier`).
EARLIER_STATE_DIR_NAME: Final = "swatplusai"
# SWAT+ Studio's own files inside it.
APP_DIR_NAME: Final = "app"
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
    """Return the ``swatplus_studio_v1/`` state folder of the project at ``path``.

    ``<TxtInOut>/swatplus_studio_v1`` for a TxtInOut folder or the TxtInOut an
    Editor project root resolves to; ``<path>/swatplus_studio_v1`` for anything
    else (an Editor root whose scenario cannot be picked, or an arbitrary
    working directory).
    """
    try:
        txtinout = resolve_txtinout_dir(path)
    except ValueError:
        txtinout = Path(path)
    folder = _absolute(txtinout)
    _rename_earlier(folder)
    chosen = _OPEN_SUBPROJECTS.get(folder)
    if chosen is not None:
        return chosen
    found = _subproject_dirs(folder)
    if len(found) <= 1:
        return _subproject_dir(folder, 1)
    # Opened in the same second: the newer subproject.
    return max(found, key=lambda state: (_last_opened(state), subproject_number(state)))


# The subproject open in this process, by TxtInOut (absolute).
_OPEN_SUBPROJECTS: dict[Path, Path] = {}


# Folders whose earlier name could not be changed (in use elsewhere): they
# keep it for this session, by TxtInOut and number.
_KEPT_EARLIER: dict[tuple[Path, int], Path] = {}
# TxtInOut folders already looked at for earlier names, in this process.
_RENAMED: set[Path] = set()


def _subproject_dir(txtinout: Path, number: int) -> Path:
    kept = _KEPT_EARLIER.get((txtinout, number))
    return kept if kept is not None else txtinout / f"{STATE_DIR_PREFIX}{number}"


def _earlier_dir(txtinout: Path, number: int) -> Path:
    name = EARLIER_STATE_DIR_NAME if number == 1 else f"{EARLIER_STATE_DIR_NAME}{number}"
    return txtinout / name


def _rename_earlier(txtinout: Path) -> None:
    """Give the folders of versions up to 1.2 (``swatplusai``, ``swatplusai2``...) their names.

    Once per TxtInOut and process: ``swatplusai`` becomes ``swatplus_studio_v1``,
    ``swatplusai2`` ``swatplus_studio_v2``, and so on, unless the new name
    exists already. A folder that cannot be renamed (open in another
    program) keeps its name for the session; nothing in it is lost.
    """
    if txtinout in _RENAMED:
        return
    _RENAMED.add(txtinout)
    number = 1
    while True:
        earlier = _earlier_dir(txtinout, number)
        if not earlier.is_dir():
            if number > 1:
                return
            number += 1
            continue
        target = txtinout / f"{STATE_DIR_PREFIX}{number}"
        if not target.exists():
            try:
                earlier.rename(target)
            except OSError:
                _LOG.warning("cannot rename %s to %s; kept for now", earlier, target.name)
                _KEPT_EARLIER[(txtinout, number)] = earlier
        number += 1


def _subproject_dirs(txtinout: Path) -> list[Path]:
    """The subproject folders of ``txtinout``, v1 first; they are numbered in turn."""
    found = []
    number = 1
    while True:
        folder = _subproject_dir(txtinout, number)
        if folder.is_dir():
            found.append(folder)
        elif number > 1:
            return found
        number += 1


def _last_opened(state: Path) -> str:
    try:
        known = json.loads((state / PROJECT_FILE_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    when = known.get("last_opened") if isinstance(known, dict) else None
    return when if isinstance(when, str) else ""


def subproject_number(state: Path) -> int:
    """1 for ``swatplus_studio_v1``, 2 for ``swatplus_studio_v2``... (and the earlier names)."""
    name = Path(state).name
    for prefix in (STATE_DIR_PREFIX, EARLIER_STATE_DIR_NAME):
        rest = name[len(prefix) :] if name.startswith(prefix) else ""
        if rest.isdigit():
            return int(rest)
    return 1


def subprojects(path: Path) -> list[Path]:
    """The subproject folders of the project at ``path`` (none before its first opening)."""
    txtinout = _absolute(resolve_txtinout_dir(path))
    _rename_earlier(txtinout)
    return _subproject_dirs(txtinout)


def use_subproject(path: Path, number: int) -> Path:
    """Make subproject ``number`` the one open for ``path``; returns its folder.

    :raises ValueError: when the project has no such subproject (v1 always
        exists, made on its first opening).
    """
    txtinout = _absolute(resolve_txtinout_dir(path))
    folder = _subproject_dir(txtinout, number)
    if number != 1 and not folder.is_dir():
        raise ValueError(f"the project has no v{number}")
    _OPEN_SUBPROJECTS[txtinout] = folder
    return folder


def new_subproject(path: Path) -> Path:
    """Start the project again from zero, in a new subproject; returns its folder.

    The new folder (``swatplus_studio_v<N>``, the next number) gets the project's
    name and the original copies of the input files SWAT+ Studio changed
    (``runs/simulation/original/``: ``time.sim``, ``print.prt``,
    ``codes.bsn``, ``file.cio``), which go back into the TxtInOut too. The
    subprojects before it stay as they are. The new one is made the open one.
    """
    txtinout = _absolute(resolve_txtinout_dir(path))
    current = project_state_dir(txtinout)
    name, named = read_project_name(txtinout)
    originals = current / "runs" / "simulation" / "original"
    number = max((subproject_number(f) for f in _subproject_dirs(txtinout)), default=1) + 1
    folder = _subproject_dir(txtinout, number)
    kept = folder / "runs" / "simulation" / "original"
    kept.mkdir(parents=True)
    for original in sorted(originals.glob("*")) if originals.is_dir() else ():
        if original.is_file():
            shutil.copy2(original, kept / original.name)
            shutil.copy2(original, txtinout / original.name)
    _OPEN_SUBPROJECTS[txtinout] = folder
    if named:
        write_project_name(txtinout, name)
    return folder


def project_app_dir(path: Path) -> Path:
    """SWAT+ Studio's own files for the project at ``path`` (``swatplus_studio_v1/app``)."""
    return project_state_dir(path) / APP_DIR_NAME


def project_settings_dir(path: Path) -> Path:
    """The screens' saved choices (calibration and sensitivity setups, options)."""
    return project_app_dir(path) / "settings"


def project_results_dir(path: Path) -> Path:
    """Results SWAT+ Studio keeps to show them again (the last setup check)."""
    return project_app_dir(path) / "results"


def project_cache_dir(path: Path) -> Path:
    """What SWAT+ Studio can make again: always safe to delete."""
    return project_app_dir(path) / "cache"


def project_workers_dir(path: Path) -> Path:
    """The worker copies of the runs in progress (removed when an analysis ends)."""
    return project_cache_dir(path) / "workers"


def project_logs_dir(path: Path) -> Path:
    """Session-log directory for the project at ``path``."""
    return project_app_dir(path) / "logs"


def project_chats_dir(path: Path) -> Path:
    """Saved chat transcripts (``swatplus-studio chat``) of the project at ``path``."""
    return project_app_dir(path) / "chats"


def project_topology_dir(path: Path) -> Path:
    """The basin graph tables of ``swatplus-studio topology``."""
    return project_app_dir(path) / "topology"


def user_state_dir() -> Path:
    """The user's own SWAT+ Studio folder, outside every project: ``%LOCALAPPDATA%/SWATplus-ai``.

    The desktop app keeps its log there. What a project folder must not
    decide, such as the program SWAT+ Studio runs, is kept here: a project may
    come from someone else.
    """
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "SWATplus-ai"


def project_retrieval_cache_dir(path: Path) -> Path:
    """Retrieval cache directory (the I/O docs corpus and its manifest) for ``path``."""
    return project_cache_dir(path) / "retrieval"


def project_setup_check_file(path: Path) -> Path:
    """The last setup check of the project at ``path``, as the UI's Setup Check screen ran it."""
    return project_results_dir(path) / "setup_check.json"


def project_setup_findings_file(path: Path) -> Path:
    """The findings of that last setup check, whole, read back when the project opens."""
    return project_results_dir(path) / "setup_check_findings.json"


def project_manifest_file(path: Path) -> Path:
    """``swatplus_studio_v1/project.json``: the project's record (see :mod:`swatplus_studio.project_record`)."""
    return project_state_dir(path) / PROJECT_FILE_NAME


def project_runs_dir(path: Path) -> Path:
    """Everything SWAT+ ran for the project (``swatplus_studio_v1/runs``)."""
    return project_state_dir(path) / "runs"


def project_simulation_dir(path: Path) -> Path:
    """The Run screen's run: its console and the first ``time.sim`` and ``print.prt``."""
    return project_runs_dir(path) / "simulation"


def project_calibration_runs_dir(path: Path) -> Path:
    """The calibrations, ``v<N>`` (the screen's) or ``<name>_v<N>`` (the command line's)."""
    return project_runs_dir(path) / "calibration"


def project_sensitivity_runs_dir(path: Path) -> Path:
    """The sensitivity analyses, ``v<N>``."""
    return project_runs_dir(path) / "sensitivity"


def project_validation_runs_dir(path: Path) -> Path:
    """The validations of calibrated parameter sets, ``v<N>``."""
    return project_runs_dir(path) / "validation"


def project_exports_dir(path: Path) -> Path:
    """The CSV files saved from the screens."""
    return project_state_dir(path) / "exports"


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


def read_manifest(path: Path) -> dict[str, Any]:
    """``project.json`` of the project at ``path``, parsed (empty when absent or unreadable)."""
    try:
        known = json.loads(project_manifest_file(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return known if isinstance(known, dict) else {}


# One writer at a time: the run, a calibration block, a sensitivity analysis
# and the setup check each end in their own thread.
_MANIFEST_LOCK = threading.Lock()


def update_manifest(path: Path, change: Callable[[dict[str, Any]], dict[str, Any]]) -> None:
    """Rewrite ``project.json`` with ``change(record)``, one writer at a time.

    The new record goes to a temporary file first and replaces the old one,
    so a crash never leaves half a record. Raises :class:`OSError` when the
    folder cannot be written.
    """
    _rewrite(project_manifest_file(path), change)


def _rewrite(manifest: Path, change: Callable[[dict[str, Any]], dict[str, Any]]) -> None:
    with _MANIFEST_LOCK:
        try:
            known = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            known = {}
        record = change(known if isinstance(known, dict) else {})
        manifest.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(record, indent=2, ensure_ascii=False) + "\n"
        partial = manifest.with_name(manifest.name + ".partial")
        partial.write_text(text, encoding="utf-8")
        try:
            os.replace(partial, manifest)
        except OSError:  # the record open elsewhere (a sync client): write it in place
            manifest.write_text(text, encoding="utf-8")
            with contextlib.suppress(OSError):
                partial.unlink()


def read_project_name(path: Path) -> tuple[str, bool]:
    """The project's name and whether the user gave it (else the default)."""
    known = read_manifest(path)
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
    update_manifest(path, lambda record: record | {"name": name, "named": True})
    # One name for the project: its other subprojects take it too.
    current = project_state_dir(path)
    for state in _subproject_dirs(current.parent):
        manifest = state / PROJECT_FILE_NAME
        if state != current and manifest.is_file():
            _rewrite(manifest, lambda record: record | {"name": name, "named": True})
    return name


_MAX_NAME: Final = 80


def open_project_state(path: Path, *, version: str) -> Path:
    """Create the project's ``swatplus_studio_v1/`` folder if needed and record this opening.

    An older ``.swatplus-ai/`` inside the TxtInOut is moved in (renamed)
    when the new folder does not exist yet, and the files of an older
    layout are moved into this one (:func:`upgrade_state_layout`).
    ``project.json`` keeps the first opening and is updated with this one
    (``version`` is the SWAT+ Studio version opening it); the rest of the record
    is kept as it is. Returns the folder.
    """
    state = project_state_dir(path)
    legacy = state.parent / LEGACY_STATE_DIR_NAME
    if not state.exists() and legacy.is_dir():
        legacy.rename(state)
    state.mkdir(parents=True, exist_ok=True)
    upgrade_state_layout(state)
    # Where the user puts the observed data (a Weather Extractor download).
    (state / "observed").mkdir(exist_ok=True)
    now = datetime.datetime.now().isoformat(timespec="seconds")

    def opened(known: dict[str, Any]) -> dict[str, Any]:
        named = bool(known.get("named")) and isinstance(known.get("name"), str)
        return known | {
            "name": known["name"] if named else default_project_name(state.parent),
            "named": named,
            "txtinout": str(state.parent),
            "first_opened": known.get("first_opened", now),
            "last_opened": now,
            "swatplus_studio_version": version,
        }

    update_manifest(path, opened)
    return state


def project_observed_dir(path: Path) -> Path:
    """The observed data of the project (``streamflow/``, ``et/``, ``bfi/``).

    The folder itself is where the user may put a Weather Extractor download.
    """
    return project_state_dir(path) / "observed"


def project_streamflow_dir(path: Path) -> Path:
    """The observed stations paired with channels, in the multisite layout (``obs_index.csv``)."""
    return project_observed_dir(path) / "streamflow"


def project_et_dir(path: Path) -> Path:
    """The observed ET by landscape unit."""
    return project_observed_dir(path) / "et"


def project_bfi_dir(path: Path) -> Path:
    """The observed baseflow index of the stations the calibration uses."""
    return project_observed_dir(path) / "bfi"


def project_outputs_cache_dir(path: Path) -> Path:
    """Parquet cache directory for the output series of the project at ``path``.

    The series reader adds one level per TxtInOut below it.
    """
    return project_cache_dir(path) / "outputs"


# --- the layout of versions up to 1.0.0 ---------------------------------------------------


def _move(source: Path, target: Path) -> None:
    """Move ``source`` to ``target``, unless it is absent, ``target`` exists or it is in use."""
    if not source.exists() or target.exists():
        return
    with contextlib.suppress(OSError):  # a file open elsewhere moves on the next opening
        target.parent.mkdir(parents=True, exist_ok=True)
        source.rename(target)


def _merge(source: Path, target: Path) -> None:
    """Move the entries of the folder ``source`` into the folder ``target``."""
    if not source.is_dir():
        return
    if not target.exists():
        _move(source, target)
        return
    for entry in list(source.iterdir()):
        _move(entry, target / entry.name)
    with contextlib.suppress(OSError):
        source.rmdir()


def _under(value: str, folder: str) -> bool:
    here, there = os.path.normcase(value), os.path.normcase(folder)
    return here == there or (here.startswith(there) and here[len(there)] in "\\/")


def _repoint(value: Any, old: str, new: str) -> Any:
    """``value`` (parsed JSON) with every path under ``old`` moved under ``new``."""
    if isinstance(value, str):
        return new + value[len(old) :] if _under(value, old) else value
    if isinstance(value, list):
        return [_repoint(v, old, new) for v in value]
    if isinstance(value, dict):
        return {k: _repoint(v, old, new) for k, v in value.items()}
    return value


def _repoint_file(path: Path, moves: list[tuple[Path, Path]]) -> None:
    """Rewrite the paths a JSON record keeps after the files they name moved."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    moved = data
    for old, new in moves:
        moved = _repoint(moved, str(old), str(new))
    if moved != data:
        with contextlib.suppress(OSError):
            path.write_text(json.dumps(moved, indent=2) + "\n", encoding="utf-8")


_OBSERVED_STREAMFLOW_FILES: Final = ("obs_index.csv", "stations.json", "stations_daily.csv")


def upgrade_state_layout(state: Path) -> None:
    """Move the files of a ``swatplus_studio_v1/`` folder of an earlier version into this layout.

    Each file moves only when its new place is free, so calling it again
    does nothing; a file in use (an open log) moves on a later opening.
    The calibration and sensitivity folders keep their runs (``runs.sqlite``
    names no folder) and the paths their records keep are rewritten; their
    worker copies move to ``app/cache/workers``. ``run.json`` (the
    executable chosen, now kept per user) is removed.
    """
    app = state / APP_DIR_NAME
    # 1.1.0 kept the record in app/; it is the user's, so it is on top again.
    _move(app / PROJECT_FILE_NAME, state / PROJECT_FILE_NAME)
    for name in ("setup_check.json", "setup_check_findings.json"):
        _move(state / name, app / "results" / name)
    for name in ("calibration_setup.json", "calibration_options.json", "sensitivity_setup.json"):
        _move(state / name, app / "settings" / name)
    for name in ("chats", "logs", "topology", "cache"):
        _merge(state / name, app / name)
    old_flow = state / "sensitivity_observed_flow.csv"
    new_flow = app / "cache" / "sensitivity_observed_flow.csv"
    _move(old_flow, new_flow)
    with contextlib.suppress(OSError):
        (state / "run.json").unlink(missing_ok=True)

    observed = state / "observed"
    if observed.is_dir():
        _move(observed / "last_search.json", app / "settings" / "last_search.json")
        names = [*_OBSERVED_STREAMFLOW_FILES, *(p.name for p in observed.glob("cha*_obs_*.csv"))]
        for name in names:
            _move(observed / name, observed / "streamflow" / name)
        for name in ("et_lsu.csv", "et_lsu.json"):
            _move(observed / name, observed / "et" / name)

    runs = state / "runs"
    _merge(state / "run", runs / "simulation")
    if not runs.is_dir():
        return
    workers = app / "cache" / "workers"
    for folder in sorted(runs.glob("*_v*")):
        tag, _, number = folder.name.rpartition("_v")
        if not folder.is_dir() or not number.isdigit():
            continue
        if tag == "sensitivity":
            kind, name = "sensitivity", f"v{number}"
        elif tag == "app":
            kind, name = "calibration", f"v{number}"
        elif (folder / "calibration.json").is_file():
            kind, name = "calibration", folder.name
        else:
            continue  # another batch: left where it is
        target = runs / kind / name
        if target.exists():
            continue
        _move(folder / "workers", workers / f"{kind}-{name}")
        _move(folder, target)
        if target.is_dir():
            moves = [(folder, target), (old_flow, new_flow)]
            for record in ("calibration.json", "sensitivity.json"):
                _repoint_file(target / record, moves)
    _move(runs / "sensitivity_workers", workers / "sensitivity")


__all__ = [
    "APP_DIR_NAME",
    "EARLIER_STATE_DIR_NAME",
    "LEGACY_STATE_DIR_NAME",
    "PROJECT_FILE_NAME",
    "STATE_DIR_NAME",
    "STATE_DIR_PREFIX",
    "default_project_name",
    "editor_project_root",
    "is_editor_project_root",
    "new_subproject",
    "open_project_state",
    "project_app_dir",
    "project_bfi_dir",
    "project_cache_dir",
    "project_calibration_runs_dir",
    "project_chats_dir",
    "project_et_dir",
    "project_exports_dir",
    "project_logs_dir",
    "project_manifest_file",
    "project_observed_dir",
    "project_outputs_cache_dir",
    "project_results_dir",
    "project_retrieval_cache_dir",
    "project_runs_dir",
    "project_sensitivity_runs_dir",
    "project_settings_dir",
    "project_setup_check_file",
    "project_setup_findings_file",
    "project_simulation_dir",
    "project_state_dir",
    "project_streamflow_dir",
    "project_topology_dir",
    "project_validation_runs_dir",
    "project_workers_dir",
    "read_manifest",
    "read_project_name",
    "resolve_txtinout_dir",
    "subproject_number",
    "subprojects",
    "update_manifest",
    "upgrade_state_layout",
    "use_subproject",
    "user_state_dir",
    "write_project_name",
]
