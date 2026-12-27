"""Run SWAT+ in a project's TxtInOut, as the SWAT+ Editor does (the Run tab).

* :func:`find_executables` gives the SWAT+ executable the user chose for
  the project with the Browse button. SWAT+ Studio never picks one by itself:
  the choice is kept in the user's own folder (:func:`remember_executable`),
  not in the project, so a project from someone else cannot make it run a
  program. :func:`editor_executables_folder` is where the Browse dialog
  opens, the SWAT+ Editor's ``swat_exe/`` folder when it is installed.
* :func:`read_run_setup` reads what the run will do: the simulation period
  and time step (``time.sim``), the warm-up years (``print.prt``
  ``nyskip``), and what SWAT+ prints (the ``print.prt`` objects and options).
* :func:`write_run_setup` writes the user's choices back to those two
  files, keeping a copy of the originals in ``swatplus_studio_v1/runs/simulation/original/``
  the first time.
* :class:`ProjectRun` runs the executable in the TxtInOut in a background
  thread and follows its console: SWAT+ writes one line per simulated day
  (``Original Simulation  1  2  1976 Yr  1 of  2``) and ends with
  ``Execution successfully completed``.
"""

from __future__ import annotations

import collections
import datetime as dt
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict

from swatplus_studio.project_state import project_simulation_dir, user_state_dir

__all__ = [
    "PrintObject",
    "PrintOptions",
    "ProjectRun",
    "RunSetup",
    "RunStatus",
    "SwatExecutable",
    "editor_executables_folder",
    "executable_revision",
    "find_executables",
    "read_run_setup",
    "remember_executable",
    "write_run_setup",
]

_LOG = logging.getLogger(__name__)

SUCCESS_TEXT: Final = "Execution successfully completed"
# The executable chosen for each project, in the user's own folder.
_CHOICES: Final = "executables.json"
_STEPS: Final = ("daily", "monthly", "yearly", "avann")
# A simulated day: month, day, year, then "Yr <i> of <n>".
_PROGRESS = re.compile(r"Simulation\s+(\d+)\s+(\d+)\s+(\d{4})\s+Yr\s+(\d+)\s+of\s+(\d+)")
_REVISION = re.compile(r"(?:rev|swatplus[-_]?)(\d+(?:\.\d+)+)", re.IGNORECASE)
# The first lines SWAT+ prints: "Revision 61.0.1".
_BANNER_REVISION = re.compile(r"^\s*Revision\s+(\S+)", re.IGNORECASE)
# Where the SWAT+ Editor keeps the SWAT+ executables, under its install folder.
_EDITOR_EXES: Final = Path("SWATPlusEditor/resources/app.asar.unpacked/static/swat_exe")
_LOG_LINES: Final = 14

RunState = Literal["idle", "running", "reading", "done", "failed", "stopped"]


class SwatExecutable(BaseModel):
    """The SWAT+ executable the user chose for a project."""

    model_config = ConfigDict(frozen=True)

    path: Path
    label: str
    revision: str | None


class PrintObject(BaseModel):
    """One ``print.prt`` object row: the steps it is printed at."""

    model_config = ConfigDict(frozen=True)

    name: str
    daily: bool
    monthly: bool
    yearly: bool
    avann: bool


class PrintOptions(BaseModel):
    """The other ``print.prt`` outputs."""

    model_config = ConfigDict(frozen=True)

    csvout: bool
    crop_yld: bool
    mgtout: bool
    hydcon: bool
    fdcout: bool


class RunSetup(BaseModel):
    """The period and the prints of a run, as ``time.sim`` and ``print.prt`` hold them."""

    model_config = ConfigDict(frozen=True)

    start: dt.date
    end: dt.date
    warmup_years: int
    outputs: tuple[PrintObject, ...]
    options: PrintOptions
    step: int = 0  # time.sim steps a day: 0 (or 1) daily, 24 hourly...


class RunStatus(BaseModel):
    """Where a run is."""

    model_config = ConfigDict(frozen=True)

    state: RunState
    year: int | None = None
    year_index: int | None = None
    years: int | None = None
    # Share of the simulated days done, 0 to 1.
    fraction: float | None = None
    started_at: str | None = None
    finished_at: str | None = None
    log: tuple[str, ...] = ()
    error: str | None = None
    swatplus_revision: str | None = None  # the "Revision" SWAT+ printed first


# --- executables -------------------------------------------------------------------------


def executable_revision(name: str) -> str | None:
    """The SWAT+ revision an executable's file name gives (``rev61.0.1_64rel.exe``: 61.0.1)."""
    found = _REVISION.search(name)
    return found.group(1) if found else None


def _editor_roots() -> list[Path]:
    """Folders a SWAT+ install may be in (the SWAT+ installer's default is C:/SWAT/SWATPlus)."""
    roots = [Path("C:/SWAT/SWATPlus")]
    for variable in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        base = os.environ.get(variable)
        if base:
            roots += [Path(base) / "SWATPlus", Path(base) / "SWAT" / "SWATPlus"]
    return roots


def editor_executables_folder() -> Path | None:
    """The SWAT+ Editor's ``swat_exe/`` folder, where the Browse dialog opens; None if absent."""
    for root in _editor_roots():
        folder = root / _EDITOR_EXES
        if folder.is_dir():
            return folder
    return None


def _project_key(txtinout: Path) -> str:
    return os.path.normcase(str(txtinout.resolve()))


def _choices() -> dict[str, str]:
    try:
        kept = json.loads((user_state_dir() / _CHOICES).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(kept, dict):
        return {}
    return {str(k): str(v) for k, v in kept.items()}


def remember_executable(txtinout: Path, executable: Path) -> None:
    """Keep the executable the user chose for the project, in the user's own folder.

    Never in the project folder: a project shared by someone else would
    then carry a program for SWAT+ Studio to run.
    """
    choices = _choices()
    choices[_project_key(txtinout)] = str(executable)
    path = user_state_dir() / _CHOICES
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(choices, indent=2) + "\n", encoding="utf-8")


def remembered_executable(txtinout: Path) -> Path | None:
    """The executable the user chose last for the project, when it still exists."""
    kept = _choices().get(_project_key(txtinout))
    if not kept:
        return None
    chosen = Path(kept)
    return chosen if chosen.is_file() else None


def find_executables(txtinout: Path) -> tuple[SwatExecutable, ...]:
    """The executable the user chose for the project with the Browse button (none before)."""
    last = remembered_executable(txtinout)
    if last is None:
        return ()
    return (SwatExecutable(path=last, label=last.name, revision=executable_revision(last.name)),)


# --- time.sim and print.prt --------------------------------------------------------------


def _day_of_year(year: int, day: int, *, end: bool) -> dt.date:
    """The date of ``time.sim`` day ``day`` of ``year``; 0 is the whole year (its first or last day)."""
    if day == 0:
        return dt.date(year, 12, 31) if end else dt.date(year, 1, 1)
    return dt.date(year, 1, 1) + dt.timedelta(days=day - 1)


def read_run_setup(txtinout: Path) -> RunSetup:
    """The simulation period, the warm-up years and the prints of ``txtinout``."""
    from swatplus_studio.parser.inputs.print_prt import parse_print_prt
    from swatplus_studio.parser.inputs.time_sim import parse_time_sim

    sim = parse_time_sim(txtinout / "time.sim")
    prints = parse_print_prt(txtinout / "print.prt")
    return RunSetup(
        start=_day_of_year(sim.yrc_start, sim.day_start, end=False),
        end=_day_of_year(sim.yrc_end, sim.day_end, end=True),
        warmup_years=prints.nyskip,
        outputs=tuple(
            PrintObject(
                name=o.name, daily=o.daily, monthly=o.monthly, yearly=o.yearly, avann=o.avann
            )
            for o in prints.objects
        ),
        options=PrintOptions(
            csvout=prints.csvout,
            crop_yld=prints.crop_yld,
            mgtout=prints.mgtout,
            hydcon=prints.hydcon,
            fdcout=prints.fdcout,
        ),
        step=sim.step,
    )


def _keep_original(txtinout: Path, name: str) -> None:
    original = project_simulation_dir(txtinout) / "original" / name
    if not original.exists():
        original.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(txtinout / name, original)


def _flag(value: bool) -> str:
    return "y" if value else "n"


def write_run_setup(txtinout: Path, setup: RunSetup, *, keep_original: bool = True) -> None:
    """Write the period to ``time.sim`` and the warm-up and prints to ``print.prt``.

    ``time.sim`` gets the start and end as day of year (0 for a whole first
    or last year, as the SWAT+ Editor writes it; ``time_control.f90``) and
    the time step (steps a day; SWAT+ reads 0 as 1, daily: ``time_read.f90``). ``print.prt`` gets ``nyskip``, its own print
    period at 0 (the whole run), the object flags (rows not in ``setup``
    are kept as they are, in their order) and the options; ``crop_yld``
    keeps its ``a`` / ``y`` / ``b`` value when it stays on. A copy of both
    files as they were first is kept in ``swatplus_studio_v1/runs/simulation/original/``
    (``keep_original=False``: none, for a worker copy that a batch writes to).
    """
    if setup.end < setup.start:
        raise ValueError(f"the run ends ({setup.end}) before it starts ({setup.start})")
    years = setup.end.year - setup.start.year + 1
    if not 0 <= setup.step <= 1440:
        raise ValueError(f"the time step must be 0 to 1440 steps a day, got {setup.step}")
    if not 0 <= setup.warmup_years < years:
        raise ValueError(
            f"{setup.warmup_years} warm-up years leave no year to print in a {years}-year run"
        )
    if keep_original:
        for name in ("time.sim", "print.prt"):
            _keep_original(txtinout, name)

    start_day = (
        0 if (setup.start.month, setup.start.day) == (1, 1) else setup.start.timetuple().tm_yday
    )
    end_day = 0 if (setup.end.month, setup.end.day) == (12, 31) else setup.end.timetuple().tm_yday
    sim = txtinout / "time.sim"
    lines = sim.read_text(encoding="utf-8", errors="replace").splitlines()
    if len(lines) < 3:
        raise ValueError(f"{sim}: no value row")
    step = setup.step
    lines[2] = f"{start_day:>8}{setup.start.year:>10}{end_day:>10}{setup.end.year:>10}{step:>10}"
    sim.unlink()  # a worker's file can be a hardlink to the project's: never write through it
    sim.write_text("\n".join(lines) + "\n", encoding="utf-8")

    flags = {o.name: o for o in setup.outputs}
    options = {
        "csvout": setup.options.csvout,
        "mgtout": setup.options.mgtout,
        "hydcon": setup.options.hydcon,
        "fdcout": setup.options.fdcout,
    }
    prt = txtinout / "print.prt"
    out: list[str] = []
    header: list[str] = []
    in_objects = False
    for line in prt.read_text(encoding="utf-8", errors="replace").splitlines():
        tokens = line.split()
        if in_objects and tokens:
            row = flags.get(tokens[0])
            if row is not None:
                line = f"{row.name:<22}" + "".join(f"{_flag(getattr(row, s)):>14}" for s in _STEPS)
            out.append(line)
            continue
        if header and tokens:
            if header[0] == "nyskip":
                tokens = [str(setup.warmup_years), "0", "0", "0", "0", *tokens[5:]]
            else:
                tokens = [
                    _crop_yld(t, setup.options.crop_yld)
                    if h in ("crop_yld", "soilout")
                    else _flag(options[h])
                    if h in options
                    else t
                    for h, t in zip(header, tokens, strict=False)
                ]
            line = "".join(f"{t:<14}" for t in tokens).rstrip()
            header = []
        elif tokens and tokens[0] in ("nyskip", "csvout", "crop_yld", "soilout"):
            header = tokens
        elif tokens and tokens[0] == "objects":
            in_objects = True
        out.append(line)
    prt.unlink()
    prt.write_text("\n".join(out) + "\n", encoding="utf-8")


def _crop_yld(token: str, on: bool) -> str:
    if not on:
        return "n"
    return token if token.lower() in ("a", "y", "b") else "b"


# --- the run -----------------------------------------------------------------------------


def _now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


class ProjectRun:
    """One SWAT+ run at a time in a project's TxtInOut, followed from its console output.

    ``after`` runs when SWAT+ ends well (the server reads the new outputs
    there), with the status in the ``reading`` state; an exception it
    raises fails the run with its message. ``on_end`` gets the last status
    of every run, however it ended (the server keeps it in the project's
    record); an exception it raises is logged and changes nothing.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._status = RunStatus(state="idle")
        self._proc: subprocess.Popen[bytes] | None = None
        self._stopping = False

    def status(self) -> RunStatus:
        with self._lock:
            return self._status

    def _set(self, **changes: object) -> None:
        with self._lock:
            self._status = self._status.model_copy(update=changes)

    def running(self) -> bool:
        return self.status().state in ("running", "reading")

    def _finish(self, on_end: Callable[[RunStatus], None] | None, **changes: object) -> None:
        """End the run with ``changes``: kept in the record first, then said.

        So a reader that sees the run ended also finds it in the project's
        record (``on_end``); an exception ``on_end`` raises is logged.
        """
        with self._lock:
            final = self._status.model_copy(update=changes)
        if on_end is not None:
            try:
                on_end(final)
            except Exception:  # keeping the record must not change how the run ended
                _LOG.warning("could not keep the run in the project's record", exc_info=True)
        with self._lock:
            self._status = final

    def start(
        self,
        command: Sequence[str],
        txtinout: Path,
        *,
        after: Callable[[], None] | None = None,
        on_end: Callable[[RunStatus], None] | None = None,
    ) -> bool:
        """Start ``command`` in ``txtinout``; False when a run is going on already."""
        with self._lock:
            if self._status.state in ("running", "reading"):
                return False
            self._status = RunStatus(state="running", started_at=_now())
            self._stopping = False
        flags = 0
        if sys.platform == "win32":  # no console window from the desktop app
            flags = subprocess.CREATE_NO_WINDOW
        try:
            proc = subprocess.Popen(
                list(command),
                cwd=txtinout,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                creationflags=flags,
            )
        except OSError as exc:
            self._finish(
                on_end, state="failed", finished_at=_now(), error=f"SWAT+ did not start: {exc}"
            )
            return True
        self._proc = proc
        threading.Thread(
            target=self._follow, args=(proc, txtinout, after, on_end), daemon=True
        ).start()
        return True

    def stop(self) -> RunStatus:
        """Stop the run going on (its outputs are left incomplete)."""
        with self._lock:
            proc = self._proc
            self._stopping = proc is not None and self._status.state == "running"
        if proc is not None and self._stopping:
            proc.kill()
        return self.status()

    def _follow(
        self,
        proc: subprocess.Popen[bytes],
        txtinout: Path,
        after: Callable[[], None] | None,
        on_end: Callable[[RunStatus], None] | None = None,
    ) -> None:
        try:
            self._watch(proc, txtinout, after, on_end)
        except Exception as exc:  # following the run failed: it ends, and says why
            _LOG.exception("following the SWAT+ run failed")
            self._finish(on_end, state="failed", finished_at=_now(), error=str(exc))

    def _watch(
        self,
        proc: subprocess.Popen[bytes],
        txtinout: Path,
        after: Callable[[], None] | None,
        on_end: Callable[[RunStatus], None] | None,
    ) -> None:
        head: list[str] = []
        tail: collections.deque[str] = collections.deque(maxlen=_LOG_LINES)
        last_day: str | None = None
        log_path = project_simulation_dir(txtinout) / "swatplus_stdout.txt"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        success = False
        assert proc.stdout is not None
        with log_path.open("w", encoding="utf-8") as log:
            for raw in proc.stdout:
                line = raw.decode("utf-8", errors="replace").rstrip()
                log.write(line + "\n")
                if SUCCESS_TEXT in line:
                    success = True
                progress = _PROGRESS.search(line)
                if progress is None:
                    banner = _BANNER_REVISION.match(line) if last_day is None else None
                    if banner is not None:
                        self._set(swatplus_revision=banner.group(1))
                    if line.strip():
                        (head if len(head) < 8 and last_day is None else tail).append(line)
                    continue
                last_day = line
                month, day, year, index, years = (int(g) for g in progress.groups())
                try:
                    doy = dt.date(year, month, day).timetuple().tm_yday
                except ValueError:
                    doy = 1
                fraction = min(1.0, ((index - 1) + doy / 365.0) / max(1, years))
                self._set(
                    year=year,
                    year_index=index,
                    years=years,
                    fraction=round(fraction, 4),
                    log=(*head, *([last_day] if last_day else []), *tail),
                )
        code = proc.wait()
        self._proc = None
        log_lines = (*head, *([last_day] if last_day else []), *tail)
        if self._stopping:
            self._finish(on_end, state="stopped", finished_at=_now(), log=log_lines)
            return
        if code != 0 or not success:
            # SWAT+'s last words, before its progress began too: a file it cannot read
            # stops it there ("The output object ... is not a valid object").
            written = [line.strip() for line in log_lines if line.strip()]
            last = " | ".join(written[-4:])
            detail = f"SWAT+ ended with exit code {code}" + (f": {last}" if last else "")
            self._finish(on_end, state="failed", finished_at=_now(), log=log_lines, error=detail)
            return
        self._set(state="reading", fraction=1.0, log=log_lines)
        if after is not None:
            try:
                after()
            except Exception as exc:  # the run is done; reading its outputs failed
                self._finish(
                    on_end,
                    state="failed",
                    finished_at=_now(),
                    error=f"SWAT+ finished, but its outputs could not be read: {exc}",
                )
                return
        self._finish(on_end, state="done", finished_at=_now())


def setup_from_choice(
    current: RunSetup,
    *,
    start: dt.date,
    end: dt.date,
    warmup_years: int,
    outputs: Sequence[Mapping[str, object]],
    options: Mapping[str, bool],
    step: int | None = None,
) -> RunSetup:
    """``current`` with the user's choices (unknown object names are ignored; no ``step``: kept)."""
    known = {o.name for o in current.outputs}
    rows = tuple(PrintObject.model_validate(o) for o in outputs if o.get("name") in known)
    return RunSetup(
        start=start,
        end=end,
        warmup_years=warmup_years,
        outputs=rows,
        options=PrintOptions.model_validate(options),
        step=current.step if step is None else step,
    )
