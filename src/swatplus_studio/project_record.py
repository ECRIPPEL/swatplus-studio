"""The project's record: ``swatplus_studio_v1/project.json``, kept for the user and read by the assistant.

:mod:`~swatplus_studio.project_state` writes the name and the openings there;
this module adds what happened to the project, as it happens, so that at
the end of a project the user has it all in one file:

* ``input_files``: the program that wrote the input files, when, and the
  SWAT+ revision they were written for, from the first line of
  ``file.cio``, read again at every opening;
* ``setup_check``: when the last setup check ran and how many errors,
  warnings and notes it found;
* ``runs``: every run of the Run screen: when it started and ended, how
  it ended, the executable (its file name only) and the SWAT+ revision it
  printed, the period, warm-up, time step and model options it ran with,
  the revision the input files were written for and whether the two are
  the same;
* ``sensitivity_analyses`` and ``calibrations``: each analysis and
  calibration started on their screens: its folder, how it ended (each
  block, for a calibration), the executable and its revision, compared
  with the input files' the same way, and what it gave (``results``): an
  analysis's ranking of the parameters for each response; a sensitivity
  block's ranking with the Morris classes and the parameters dropped; a
  calibration block's runs, accepted sets, best accepted scores and the
  ranges the accepted sets narrowed.

:func:`render_for_assistant` gives the assistant the record without the
project's folder and with the latest entries of each list.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Final, Literal

from swatplus_studio.diagnostics.finding import Finding
from swatplus_studio.project_state import (
    project_state_dir,
    read_manifest,
    resolve_txtinout_dir,
    update_manifest,
)

__all__ = [
    "LATEST_FOR_ASSISTANT",
    "TOP_PARAMETERS_FOR_ASSISTANT",
    "note_analysis",
    "note_opening",
    "note_run",
    "note_setup_check",
    "read_input_files",
    "render_for_assistant",
    "same_revision",
]

# How many of the latest runs, analyses and calibrations the assistant reads.
LATEST_FOR_ASSISTANT: Final = 5
# How many parameters of each response of a sensitivity analysis it reads.
TOP_PARAMETERS_FOR_ASSISTANT: Final = 5

# "file.cio: written by SWAT+ editor v4.0.1 on 2026-11-23 16:55 for SWAT+ rev. 62"
_EDITOR = re.compile(r"\beditor\s+v?(\d[\w.]*)", re.IGNORECASE)
_TOOLBOX = re.compile(r"\bToolbox\s+v?(\d[\w.]*)", re.IGNORECASE)
_WRITTEN_ON = re.compile(r"\bon\s+(\d{4}-\d{2}-\d{2}(?:\s+\d{1,2}:\d{2})?)")
_FOR_REVISION = re.compile(r"\brev\.?\s*(\d+(?:\.\d+)*)", re.IGNORECASE)

Analysis = Literal["sensitivity_analyses", "calibrations", "validations"]


def _now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def read_input_files(path: Path) -> dict[str, str]:
    """Who wrote the input files, when, and for which SWAT+ revision (what ``file.cio`` says)."""
    try:
        cio = resolve_txtinout_dir(Path(path)) / "file.cio"
        with cio.open(encoding="utf-8", errors="replace") as fh:
            first = fh.readline()
    except (OSError, ValueError):
        return {}
    found: dict[str, str] = {}
    if (editor := _EDITOR.search(first)) is not None:
        found["written_by"] = f"SWAT+ Editor v{editor.group(1)}"
    elif (toolbox := _TOOLBOX.search(first)) is not None:
        found["written_by"] = f"SWAT+ Toolbox {toolbox.group(1)}"
    if (on := _WRITTEN_ON.search(first)) is not None:
        found["written_on"] = on.group(1)
    if (rev := _FOR_REVISION.search(first)) is not None:
        found["swatplus_revision"] = rev.group(1)
    return found


def same_revision(input_files: str | None, run: str | None) -> bool | None:
    """Whether a run's SWAT+ revision is the one the input files were written for.

    Compared as far as both go: files "for rev. 62" match a 62.0.1 run,
    files for 61.0.2 match 61.0.2.61. None when either is unknown.
    """
    if not input_files or not run:
        return None
    files, ran = input_files.split("."), run.split(".")
    shared = min(len(files), len(ran))
    return files[:shared] == ran[:shared]


def _keep(path: Path, change: Any) -> None:
    """Write the change into the record of a project SWAT+ Studio opened (its folder exists).

    Keeping never creates ``swatplus_studio_v1/``: opening the project does
    (:func:`~swatplus_studio.project_state.open_project_state`), so a project
    that was not opened, or whose folder could not be made, stays as it is.
    """
    if project_state_dir(path).is_dir():
        update_manifest(path, change)


def _compared(path: Path, entry: Mapping[str, Any]) -> dict[str, Any]:
    """``entry`` with the input files' revision (read now) and whether it is the run's."""
    files = read_input_files(path).get("swatplus_revision")
    return {
        **entry,
        "input_files_swatplus_revision": files,
        "same_revision_as_input_files": same_revision(files, entry.get("swatplus_revision")),
    }


def note_opening(path: Path) -> None:
    """Keep what ``file.cio`` says of the input files, at every opening."""
    found = read_input_files(path)
    if found:
        _keep(path, lambda record: record | {"input_files": found})


def note_setup_check(
    path: Path, findings: Sequence[Finding], *, model_options: Mapping[str, str] | None = None
) -> None:
    """Keep when the setup check ran, what it found and the model options it checked.

    The options let the assistant tell when they changed after the check.
    """
    counts = {s: sum(f.severity == s for f in findings) for s in ("error", "warning", "info")}
    check: dict[str, Any] = {
        "checked_at": _now(),
        "errors": counts["error"],
        "warnings": counts["warning"],
        "notes": counts["info"],
    }
    if model_options is not None:
        check["model_options"] = dict(model_options)
    _keep(path, lambda record: record | {"setup_check": check})


def note_run(path: Path, entry: Mapping[str, Any]) -> None:
    """Add one run of the Run screen to the record (every run is kept)."""
    run = _compared(path, entry)
    _keep(path, lambda record: record | {"runs": [*record.get("runs", []), run]})


def note_analysis(
    path: Path, kind: Analysis, entry: Mapping[str, Any], *, block: Mapping[str, Any] | None = None
) -> None:
    """Add or update a sensitivity analysis or a calibration, by its ``id``.

    A calibration runs block by block: each ``block`` that ends is added
    to its ``blocks``, and the rest of the entry is the latest one.
    """
    done = _compared(path, entry)

    def change(record: dict[str, Any]) -> dict[str, Any]:
        items = [dict(item) for item in record.get(kind, [])]
        known = next((i for i in items if i.get("id") == done.get("id")), None)
        if known is None:
            known = {}
            items.append(known)
        blocks = list(known.get("blocks", []))
        known.update(done)
        if block is not None:
            known["blocks"] = [*blocks, dict(block)]
        return record | {kind: items}

    _keep(path, change)


def _top_of_rankings(analysis: Mapping[str, Any]) -> dict[str, Any]:
    """An analysis with each response's ranking cut to its most influential parameters."""
    results = analysis.get("results")
    if not isinstance(results, dict) or not isinstance(results.get("responses"), list):
        return dict(analysis)
    responses = []
    for response in results["responses"]:
        ranking = list(response.get("ranking", []))
        short = {**response, "ranking": ranking[:TOP_PARAMETERS_FOR_ASSISTANT]}
        if len(ranking) > TOP_PARAMETERS_FOR_ASSISTANT:
            short["parameters_after_these"] = len(ranking) - TOP_PARAMETERS_FOR_ASSISTANT
        responses.append(short)
    return {**analysis, "results": {**results, "responses": responses}}


def render_for_assistant(path: Path, *, latest: int = LATEST_FOR_ASSISTANT) -> str | None:
    """The record as the assistant reads it: no folder path, the latest entries only.

    A sensitivity analysis gives each response's most influential
    parameters only (an analysis of many stations lists many responses).
    None when the project has no record yet.
    """
    record = read_manifest(path)
    if not record:
        return None
    files = record.get("input_files") or {}
    view: dict[str, Any] = {
        "project": {"name": record.get("name")},
        "versions": {
            "swatplus_studio": record.get("swatplus_studio_version"),
            "input_files_written_by": files.get("written_by"),
            "input_files_written_on": files.get("written_on"),
            "input_files_for_swatplus_revision": files.get("swatplus_revision"),
        },
        "setup_check": record.get("setup_check"),
    }
    for key in ("runs", "sensitivity_analyses", "calibrations"):
        items = list(record.get(key, []))
        view[key] = items[-latest:]
        if len(items) > latest:
            view[f"{key}_before_these"] = len(items) - latest
    view["sensitivity_analyses"] = [_top_of_rankings(a) for a in view["sensitivity_analyses"]]
    return json.dumps(view, indent=2, ensure_ascii=False)
