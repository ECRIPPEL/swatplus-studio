"""What blocks or weakens the work on a project, worked out by SWAT+ Studio for the assistant.

The assistant's context comes in levels: the project (its record and
settings), its status (this module), the screen the question was asked
on, then passages of the SWAT+ documentation. The status is computed
here, from the files and the findings, so the AI relays it instead of
having to find it among the findings:

* ``blocking``: what makes any work on the project unreliable, raised
  whatever the question: errors of the Setup Check; a Setup Check never
  run, or older than the input files or the model options; a last run
  that failed or was stopped; a run, analysis or calibration whose SWAT+
  revision is not the one the input files were written for;
* ``attention``: what is worth raising when the question bears on it:
  the Setup Check's warnings and the findings on the last run's outputs.

:func:`documentation_terms` gives the SWAT+ names the documentation is
searched for (level 4): those the question names, the files of the
Setup Check's findings, and the parameters of the latest analysis or
calibration. Plain words of the question are not searched: the
documentation is in English and the question may not be.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from swatplus_studio.diagnostics.finding import Finding
from swatplus_studio.project_state import project_setup_check_file, read_manifest
from swatplus_studio.runner.model_options import OPTIONS, read_model_options

__all__ = [
    "MAX_DOCUMENTATION_TERMS",
    "ProjectStatus",
    "documentation_terms",
    "project_status",
    "render_status",
    "swatplus_names",
]

# What the Run screen writes when SWAT+ runs: a run after the check changes
# them without making the check stale (the model options are compared
# themselves, see project_status).
_RUN_WRITES: Final = frozenset({"time.sim", "print.prt", "codes.bsn", "file.cio"})
# A file saved within this many seconds after the check counts as before it.
_MTIME_SLACK_S: Final = 2.0
_MAX_NAMED: Final = 5  # rules or files named in one line
MAX_DOCUMENTATION_TERMS: Final = 8


@dataclass(frozen=True)
class ProjectStatus:
    blocking: tuple[str, ...] = ()
    attention: tuple[str, ...] = ()


def _listed(names: Iterable[str]) -> str:
    unique = list(dict.fromkeys(names))
    shown = ", ".join(unique[:_MAX_NAMED])
    return shown + (f" and {len(unique) - _MAX_NAMED} more" if len(unique) > _MAX_NAMED else "")


def _counted(findings: Sequence[Finding], severity: str) -> tuple[int, str]:
    chosen = [f for f in findings if f.severity == severity]
    return len(chosen), _listed(f.rule_ref for f in chosen)


def _checked_at(txtinout: Path) -> float | None:
    """When the Setup Check last ran (seconds since the epoch); None when it never did."""
    try:
        saved = json.loads(project_setup_check_file(txtinout).read_text(encoding="utf-8"))
        return dt.datetime.fromisoformat(str(saved["checkedAt"])).timestamp()
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _input_files(txtinout: Path) -> list[str]:
    """The files ``file.cio`` names (its first line excluded), as SWAT+ reads them."""
    try:
        lines = (txtinout / "file.cio").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    names: list[str] = []
    for line in lines[1:]:
        names.extend(t for t in line.split()[1:] if t.lower() != "null" and "." in t)
    return list(dict.fromkeys(names))


def _changed_after(txtinout: Path, checked: float) -> list[str]:
    changed = []
    for name in _input_files(txtinout):
        if name.lower() in _RUN_WRITES:
            continue
        path = txtinout / name
        try:
            if path.stat().st_mtime > checked + _MTIME_SLACK_S:
                changed.append(name)
        except OSError:
            continue
    return changed


def _revision_line(what: str, entry: Mapping[str, Any]) -> str | None:
    if entry.get("same_revision_as_input_files") is not False:
        return None
    ran, files = entry.get("swatplus_revision"), entry.get("input_files_swatplus_revision")
    exe = entry.get("executable")
    return (
        f"{what} used SWAT+ {ran}{f' ({exe})' if exe else ''}, but the input files were written "
        f"for SWAT+ rev {files}: run with rev {files} and, if possible, the latest SWAT+ "
        "(writing the files again with its Editor); pick the executable in Run SWAT+, step 1."
    )


def project_status(
    txtinout: Path, setup: Sequence[Finding], evaluation: Sequence[Finding]
) -> ProjectStatus:
    """What blocks or weakens any answer about the project at ``txtinout``.

    ``setup`` are the last Setup Check's findings, ``evaluation`` the
    findings on the last run's outputs.
    """
    txtinout = Path(txtinout)
    record = read_manifest(txtinout)
    blocking: list[str] = []
    attention: list[str] = []

    checked = _checked_at(txtinout)
    if checked is None:
        blocking.append(
            "The Setup Check has not run on this project: run it (Setup Check, step 1) "
            "before running, calibrating or reading results."
        )
    else:
        changed = _changed_after(txtinout, checked)
        if changed:
            blocking.append(
                f"{len(changed)} input files changed after the last Setup Check "
                f"({_listed(changed)}): run the Setup Check again, its findings may be out of date."
            )
        kept = (record.get("setup_check") or {}).get("model_options")
        if isinstance(kept, dict):
            now = read_model_options(txtinout)
            labels = {o.key: o.label for o in OPTIONS}
            moved = [labels.get(k, k) for k, v in now.items() if k in kept and kept[k] != v]
            if moved:
                blocking.append(
                    f"The model options changed after the last Setup Check ({_listed(moved)}): "
                    "run the Setup Check again."
                )

    errors, error_rules = _counted(setup, "error")
    if errors:
        blocking.append(
            f"The Setup Check found {errors} errors ({error_rules}): SWAT+ may not run, or its "
            "results may be wrong. Fix them before running, calibrating or reading results."
        )

    runs = list(record.get("runs") or [])
    if runs:
        last = runs[-1]
        if last.get("status") in ("failed", "stopped"):
            how = "failed" if last["status"] == "failed" else "was stopped"
            blocking.append(
                f"The last run ({last.get('finished_at') or 'date unknown'}) {how}: its outputs "
                "are missing or incomplete, so the Evaluation and the findings on the outputs "
                "may not describe the project."
                + (f" SWAT+ said: {last['error']}" if last.get("error") else "")
            )
        line = _revision_line("The last run", last)
        if line:
            blocking.append(line)
    for key, what in (
        ("sensitivity_analyses", "sensitivity analysis"),
        ("calibrations", "calibration"),
    ):
        items = list(record.get(key) or [])
        if items:
            line = _revision_line(f"The latest {what} ({items[-1].get('id')})", items[-1])
            if line:
                blocking.append(line)

    warnings, warning_rules = _counted(setup, "warning")
    if warnings:
        attention.append(f"The Setup Check found {warnings} warnings ({warning_rules}).")
    for severity in ("error", "warning"):
        count, rules = _counted(evaluation, severity)
        if count:
            attention.append(
                f"The rules on the last run's outputs found {count} {severity}s ({rules})."
            )
    return ProjectStatus(blocking=tuple(blocking), attention=tuple(attention))


def render_status(status: ProjectStatus) -> str:
    """The status as the assistant reads it, blocking items first."""
    if not status.blocking and not status.attention:
        return "Nothing blocks the work on this project, and nothing needs attention."
    parts = []
    if status.blocking:
        parts.append(
            "Blocking (raise these first, whatever the question):\n"
            + "\n".join(f"- {line}" for line in status.blocking)
        )
    else:
        parts.append("Blocking: nothing.")
    if status.attention:
        parts.append(
            "Attention (raise only when they bear on the question):\n"
            + "\n".join(f"- {line}" for line in status.attention)
        )
    return "\n\n".join(parts)


def swatplus_names(project: Any) -> frozenset[str]:
    """The SWAT+ names a question may use: the project's calibratable parameters, its files
    and the model options (``project`` is a parsed :class:`TxtInOutProject`)."""
    names: set[str] = {o.key for o in OPTIONS}
    table = getattr(project, "cal_parms_cal", None)
    for row in getattr(table, "rows", ()) or ():
        names.add(str(row.name).lower())
    cio = getattr(project, "file_cio", None)
    for section in getattr(cio, "sections", ()) or ():
        names.update(f.lower() for f in section.files if f and f.lower() != "null")
    return frozenset(names)


_TOKEN: Final = re.compile(r"[A-Za-z][A-Za-z0-9_.\-]*[A-Za-z0-9_]|[A-Za-z]")


def documentation_terms(
    question: str,
    setup: Sequence[Finding],
    names: frozenset[str],
    record: Mapping[str, Any] | None = None,
) -> list[str]:
    """What the documentation is searched for, most relevant first.

    The SWAT+ names the question uses (in ``names``), then the files of the
    Setup Check's errors and warnings, then the parameters of the latest
    sensitivity analysis and calibration.
    """
    terms = [t.lower() for t in _TOKEN.findall(question) if t.lower() in names]
    for severity in ("error", "warning"):
        for finding in setup:
            if finding.severity == severity and finding.location:
                terms.append(finding.location.split(":")[0].strip())
    record = record or {}
    analyses = list(record.get("sensitivity_analyses") or [])
    if analyses:
        terms.extend(str(p) for p in analyses[-1].get("parameters") or [])
    calibrations = list(record.get("calibrations") or [])
    if calibrations:
        for block in reversed(calibrations[-1].get("blocks") or []):
            ranges = (block.get("results") or {}).get("ranges") or []
            if ranges:
                terms.extend(str(r.get("parameter")) for r in ranges)
                break
    return list(dict.fromkeys(t for t in terms if t))[:MAX_DOCUMENTATION_TERMS]
