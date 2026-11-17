"""Run SWAT+ in a project's TxtInOut, as the SWAT+ Editor does (the Run tab).

* :func:`find_executables` lists the SWAT+ executables of this computer:
  the ones the SWAT+ Editor installs (``swat_exe/`` under its install
  folder), SWAT+ executables kept in the TxtInOut or the folder above it,
  ``swatplus`` on PATH, and the one chosen last for the project.
* :func:`read_run_setup` reads what the run will do: the simulation period
  and time step (``time.sim``), the warm-up years (``print.prt``
  ``nyskip``), and what SWAT+ prints (the ``print.prt`` objects and options).
* :func:`write_run_setup` writes the user's choices back to those two
  files, keeping a copy of the originals in ``swatplusai/run/original/``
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

from swatplus_ai.project_state import project_state_dir

__all__ = [
    "PrintObject",
    "PrintOptions",
    "ProjectRun",
    "RunSetup",
    "RunStatus",
    "SwatExecutable",
    "find_executables",
    "read_run_setup",
    "remember_executable",
    "write_run_setup",
]

SUCCESS_TEXT: Final = "Execution successfully completed"
_RUN_DIR: Final = "run"
_SETTINGS: Final = "run.json"
_STEPS: Final = ("daily", "monthly", "yearly", "avann")
# A simulated day: month, day, year, then "Yr <i> of <n>".
_PROGRESS = re.compile(r"Simulation\s+(\d+)\s+(\d+)\s+(\d{4})\s+Yr\s+(\d+)\s+of\s+(\d+)")
_REVISION = re.compile(r"(?:rev|swatplus[-_]?)(\d+(?:\.\d+)+)", re.IGNORECASE)
_EXE_NAME = re.compile(r"^(rev\d|swatplus).*\.exe$", re.IGNORECASE)
# Where the SWAT+ Editor keeps the SWAT+ executables, under its install folder.
_EDITOR_EXES: Final = Path("SWATPlusEditor/resources/app.asar.unpacked/static/swat_exe")
_LOG_LINES: Final = 14

RunState = Literal["idle", "running", "reading", "done", "failed", "stopped"]


class SwatExecutable(BaseModel):
    """A SWAT+ executable found on this computer."""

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


# --- executables -------------------------------------------------------------------------


def _revision(name: str) -> str | None:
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


def _settings_file(txtinout: Path) -> Path:
    return project_state_dir(txtinout) / _SETTINGS


def remember_executable(txtinout: Path, executable: Path) -> None:
    """Keep the executable chosen for the project (``swatplusai/run.json``)."""
    path = _settings_file(txtinout)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"executable": str(executable)}, indent=2) + "\n", encoding="utf-8")


def remembered_executable(txtinout: Path) -> Path | None:
    """The executable chosen last for the project, when it still exists."""
    try:
        chosen = Path(
            json.loads(_settings_file(txtinout).read_text(encoding="utf-8"))["executable"]
        )
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return chosen if chosen.is_file() else None


def find_executables(
    txtinout: Path, *, roots: Sequence[Path] | None = None
) -> tuple[SwatExecutable, ...]:
    """The SWAT+ executables of this computer, the one chosen last for the project first."""
    found: dict[str, SwatExecutable] = {}

    def add(path: Path, where: str) -> None:
        key = os.path.normcase(str(path.resolve()))
        if key not in found and path.is_file():
            found[key] = SwatExecutable(
                path=path, label=f"{where} · {path.name}", revision=_revision(path.name)
            )

    last = remembered_executable(txtinout)
    if last is not None:
        add(last, "Chosen before")
    for root in _editor_roots() if roots is None else roots:
        folder = root / _EDITOR_EXES
        if folder.is_dir():
            # Release builds first, then the newest revision.
            exes = sorted(folder.glob("*.exe"), key=lambda p: ("debug" in p.name.lower(), p.name))
            for exe in sorted(exes, key=lambda p: _revision(p.name) or "", reverse=True):
                add(exe, "SWAT+ Editor")
    for folder, where in ((txtinout, "TxtInOut"), (txtinout.parent, txtinout.parent.name)):
        if folder.is_dir():
            for exe in sorted(folder.glob("*.exe")):
                if _EXE_NAME.match(exe.name):
                    add(exe, where)
    on_path = shutil.which("swatplus")
    if on_path:
        add(Path(on_path), "PATH")
    return tuple(found.values())


# --- time.sim and print.prt --------------------------------------------------------------


def _day_of_year(year: int, day: int, *, end: bool) -> dt.date:
    """The date of ``time.sim`` day ``day`` of ``year``; 0 is the whole year (its first or last day)."""
    if day == 0:
        return dt.date(year, 12, 31) if end else dt.date(year, 1, 1)
    return dt.date(year, 1, 1) + dt.timedelta(days=day - 1)


def read_run_setup(txtinout: Path) -> RunSetup:
    """The simulation period, the warm-up years and the prints of ``txtinout``."""
    from swatplus_ai.parser.inputs.print_prt import parse_print_prt
    from swatplus_ai.parser.inputs.time_sim import parse_time_sim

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
    original = project_state_dir(txtinout) / _RUN_DIR / "original" / name
    if not original.exists():
        original.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(txtinout / name, original)


def _flag(value: bool) -> str:
    return "y" if value else "n"


def write_run_setup(txtinout: Path, setup: RunSetup) -> None:
    """Write the period to ``time.sim`` and the warm-up and prints to ``print.prt``.

    ``time.sim`` gets the start and end as day of year (0 for a whole first
    or last year, as the SWAT+ Editor writes it; ``time_control.f90``) and
    the time step (steps a day; SWAT+ reads 0 as 1, daily: ``time_read.f90``). ``print.prt`` gets ``nyskip``, its own print
    period at 0 (the whole run), the object flags (rows not in ``setup``
    are kept as they are, in their order) and the options; ``crop_yld``
    keeps its ``a`` / ``y`` / ``b`` value when it stays on. A copy of both
    files as they were first is kept in ``swatplusai/run/original/``.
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
    raises fails the run with its message.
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

    def start(
        self,
        command: Sequence[str],
        txtinout: Path,
        *,
        after: Callable[[], None] | None = None,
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
            self._set(state="failed", finished_at=_now(), error=f"SWAT+ did not start: {exc}")
            return True
        self._proc = proc
        threading.Thread(target=self._follow, args=(proc, txtinout, after), daemon=True).start()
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
        self, proc: subprocess.Popen[bytes], txtinout: Path, after: Callable[[], None] | None
    ) -> None:
        head: list[str] = []
        tail: collections.deque[str] = collections.deque(maxlen=_LOG_LINES)
        last_day: str | None = None
        log_path = project_state_dir(txtinout) / _RUN_DIR / "swatplus_stdout.txt"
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
            self._set(state="stopped", finished_at=_now(), log=log_lines)
            return
        if code != 0 or not success:
            last = " | ".join(line.strip() for line in list(tail)[-4:] if line.strip())
            detail = f"SWAT+ ended with exit code {code}" + (f": {last}" if last else "")
            self._set(state="failed", finished_at=_now(), log=log_lines, error=detail)
            return
        self._set(state="reading", fraction=1.0, log=log_lines)
        if after is not None:
            try:
                after()
            except Exception as exc:  # the run is done; reading its outputs failed
                self._set(
                    state="failed",
                    finished_at=_now(),
                    error=f"SWAT+ finished, but its outputs could not be read: {exc}",
                )
                return
        self._set(state="done", finished_at=_now())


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
