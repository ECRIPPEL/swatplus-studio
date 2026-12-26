"""Run a batch of SWAT+ runs in parallel worker folders, saving each finished run.

One call of :func:`run_batch`:

1. **Prepare.** Every parameter set is checked against the project's
   ``cal_parms.cal`` before anything runs. The batch is recorded in
   ``runs.sqlite``, or checked against the batch already there. Each
   parallel process gets its own worker folder, a copy of the project's
   inputs (:mod:`.workers`), and the caller's ``configure`` hook sets its
   outputs (for example :func:`.prints.trim_print_prt` and
   :func:`.prints.write_object_prt`).
2. **Run.** The runs not yet ``ok`` form a queue. A run takes a free
   worker, clears the previous run's outputs, writes ``calibration.cal``,
   runs the executable (below normal priority on Windows, with an optional
   timeout) and counts as ``ok`` on exit code 0 with SWAT+'s closing
   message in its console output (kept in the worker as ``swatplus_stdout.txt``).
3. **Extract.** The caller's ``extract`` reads what the batch keeps from
   the worker. Only the calling thread writes the store, one transaction
   per run, so an interrupted batch keeps every run it finished.

The computer is kept from sleeping while the batch runs (Windows). Calling
:func:`run_batch` again with the same arguments resumes the batch: runs
already ``ok`` are skipped, failed and unfinished ones run again.
"""

from __future__ import annotations

import hashlib
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Final, Literal

import pandas as pd

from swatplus_studio.runner.calibration_cal import (
    Parameter,
    changes_for,
    check_changes,
    write_calibration_cal,
)
from swatplus_studio.runner.sampling import DECIMALS, rounded
from swatplus_studio.runner.store import STORE_NAME, RunStore
from swatplus_studio.runner.workers import CALIBRATION_CAL, is_input_file, prepare_worker

SUCCESS_TEXT: Final = "Execution successfully completed"
STDOUT_NAME: Final = "swatplus_stdout.txt"
WORKERS_DIR: Final = "workers"
# inputs that configure hooks edit, copied fresh from the project for every batch
RESET_FILES: Final = ("print.prt", "time.sim", "object.prt")
_TAIL_BYTES: Final = 65536
_DISK_MARGIN: Final = 2**30
_TAG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")

Status = Literal["ok", "failed", "timeout"]
Extractor = Callable[[Path], Mapping[str, pd.DataFrame]]
Configure = Callable[[Path], None]


@dataclass(frozen=True)
class RunResult:
    run_id: int
    status: Status
    worker: str
    started: str
    seconds: float
    message: str | None


class BatchAbortedError(RuntimeError):
    """Too many runs in a row did not finish; the batch stopped."""


class BatchCancelledError(RuntimeError):
    """The batch was asked to stop (its ``cancel`` event was set); finished runs are kept."""


@dataclass
class _Worker:
    path: Path
    inputs: frozenset[str]


def default_workers() -> int:
    """The runs at once of this computer: 4, or the number chosen on the Settings screen.

    See :func:`swatplus_studio.computer_settings.parallel_runs`.
    """
    from swatplus_studio.computer_settings import parallel_runs

    return parallel_runs()


def default_runs_root(txtinout: Path) -> Path:
    """``<TxtInOut>/swatplus_studio_v1/runs``, next to the project's other SWAT+ Studio files."""
    from swatplus_studio.project_state import project_runs_dir

    return project_runs_dir(txtinout)


def next_batch_dir(root: Path, tag: str = "") -> Path:
    """``<root>/<tag>_v<N>`` (``<root>/v<N>`` without a tag), ``N`` one above the highest there."""
    if tag and not _TAG.match(tag):
        raise ValueError(f"batch tags are letters, digits, '_', '.' and '-': {tag!r}")
    prefix = f"{tag}_v" if tag else "v"
    pattern = re.compile(rf"^{re.escape(prefix)}(\d+)$")
    root = Path(root)
    taken = [int(m.group(1)) for p in root.glob(f"{prefix}*") if (m := pattern.match(p.name))]
    return root / f"{prefix}{max(taken, default=0) + 1}"


@contextmanager
def keep_awake() -> Iterator[None]:
    """Keep Windows from sleeping while the block runs (no effect elsewhere)."""
    if sys.platform == "win32":
        import ctypes

        es_continuous, es_system_required = 0x80000000, 0x00000001
        kernel32 = ctypes.windll.kernel32
        kernel32.SetThreadExecutionState(es_continuous | es_system_required)
        try:
            yield
        finally:
            kernel32.SetThreadExecutionState(es_continuous)
    else:
        yield


def run_batch(
    txtinout: Path,
    batch_dir: Path,
    parameters: Sequence[Parameter],
    parameter_sets: Sequence[Mapping[str, float]],
    *,
    executable: Path | Sequence[str | Path],
    extract: Extractor,
    configure: Configure | None = None,
    settings: Mapping[str, Any] | None = None,
    workers: int | None = None,
    timeout: float | None = None,
    stop_after_failures: int | None = 5,
    workers_dir: Path | None = None,
    retry_failed: bool = True,
    progress: Callable[[RunResult, int, int], None] | None = None,
    cancel: threading.Event | None = None,
    decimals: int | None = DECIMALS,
) -> RunStore:
    """Run every parameter set not yet ``ok`` in ``batch_dir``; return the batch's store.

    ``executable`` is the SWAT+ executable, or a program and its
    arguments. ``parameter_sets`` holds one mapping per run, keyed by
    :attr:`Parameter.key`; run ids follow its order from 1. ``settings``
    describes ``configure`` and ``extract`` (gauges, printed objects...)
    for the batch record, since a resumed batch must keep them. The batch
    stops with :class:`BatchAbortedError` after ``stop_after_failures``
    runs in a row that are not ``ok`` (``None``: never). Worker folders go
    in ``workers_dir`` (default ``<batch_dir>/workers``), which batches of
    one calibration can share. ``retry_failed=False`` leaves failed and
    timed-out runs as they are (a finished batch stays as it was). ``progress`` is
    called after each run with the result, the runs ``ok`` so far and the total.
    Setting ``cancel`` stops the batch within a second with
    :class:`BatchCancelledError`: the runs going on are killed, the finished
    ones stay in the store, and calling again resumes.
    The values run with ``decimals`` decimal places (``None``: as given);
    a batch started before values were rounded resumes with them as they were.
    """
    txtinout, batch_dir = Path(txtinout).resolve(), Path(batch_dir).resolve()
    command = _command(executable)
    store = RunStore(batch_dir / STORE_NAME)
    before = store.definition()
    places = before.get("decimals") if before else decimals
    sets = rounded(parameter_sets, places)
    _check_parameters(txtinout, parameters, sets)
    fingerprint, input_bytes = _inputs_fingerprint(txtinout)
    definition: dict[str, Any] = {
        "txtinout": str(txtinout),
        "executable": command,
        "parameters": [p.model_dump() for p in parameters],
        "inputs": fingerprint,
        "settings": dict(settings or {}),
    }
    if places is not None:
        definition["decimals"] = places
    store.initialize(definition, sets)
    pending = store.pending(include_failed=retry_failed)
    if not pending:
        return store
    count = min(workers or default_workers(), len(pending))
    pool_dir = Path(workers_dir).resolve() if workers_dir is not None else batch_dir / WORKERS_DIR
    folders = [pool_dir / f"w{i:02d}" for i in range(1, count + 1)]
    _check_disk(batch_dir, input_bytes * sum(not f.exists() for f in folders))
    free: queue.SimpleQueue[_Worker] = queue.SimpleQueue()
    for folder in folders:
        free.put(_prepare(txtinout, folder, configure))

    stop = threading.Event()
    active: set[subprocess.Popen[bytes]] = set()
    lock = threading.Lock()

    def stopping() -> bool:
        return stop.is_set() or (cancel is not None and cancel.is_set())

    def task(run_id: int) -> tuple[RunResult, Mapping[str, pd.DataFrame]] | None:
        # A stop asked for starts no new run, even before this loop sees it.
        if stopping():
            return None
        worker = free.get()
        if stopping():
            free.put(worker)
            return None
        try:
            return _run_one(
                worker,
                run_id,
                parameters,
                sets[run_id - 1],
                command=command,
                extract=extract,
                timeout=timeout,
                active=active,
                lock=lock,
                stop=stop,
            )
        finally:
            free.put(worker)

    total = len(sets)
    ok = total - len(pending)
    in_a_row = 0
    with keep_awake(), ThreadPoolExecutor(count, thread_name_prefix="swatplus-run") as pool:
        futures: set[Future[tuple[RunResult, Mapping[str, pd.DataFrame]] | None]] = {
            pool.submit(task, run_id) for run_id in pending
        }
        try:
            while futures:
                # a timeout lets Ctrl+C reach this thread on every platform
                done, futures = wait(futures, timeout=1.0, return_when=FIRST_COMPLETED)
                aborted: str | None = None
                for future in done:  # record every finished run before stopping
                    outcome = future.result()
                    if outcome is None:
                        continue
                    result, outputs = outcome
                    store.record(
                        result.run_id,
                        status=result.status,
                        worker=result.worker,
                        started=result.started,
                        seconds=result.seconds,
                        message=result.message,
                        outputs=outputs,
                    )
                    ok += result.status == "ok"
                    in_a_row = 0 if result.status == "ok" else in_a_row + 1
                    if progress is not None:
                        progress(result, ok, total)
                    if stop_after_failures is not None and in_a_row >= stop_after_failures:
                        aborted = (
                            f"{in_a_row} runs in a row did not finish; last: run "
                            f"{result.run_id} {result.status}: {result.message}"
                        )
                if aborted is not None:
                    raise BatchAbortedError(aborted)
                if cancel is not None and cancel.is_set():
                    raise BatchCancelledError(f"stopped with {ok} of {total} runs ok")
        except BaseException:
            stop.set()
            for future in futures:
                future.cancel()
            with lock:
                for proc in active:
                    proc.kill()
            raise
    return store


def _command(executable: Path | Sequence[str | Path]) -> list[str]:
    """The command line of a run: the executable, or a program and its arguments.

    A program that is not a file at the given path is looked up on PATH.
    """
    parts = [executable] if isinstance(executable, (str, Path)) else list(executable)
    if not parts:
        raise ValueError("empty SWAT+ command")
    program = Path(parts[0]).resolve()
    if not program.is_file():
        found = shutil.which(str(parts[0]))
        if found is None:
            raise FileNotFoundError(f"no SWAT+ executable at {program}, nor {parts[0]} on PATH")
        program = Path(found).resolve()
    return [str(program), *(str(a) for a in parts[1:])]


def _check_parameters(
    txtinout: Path, parameters: Sequence[Parameter], parameter_sets: Sequence[Mapping[str, float]]
) -> None:
    from swatplus_studio.parser.inputs.cal_parms_cal import parse_cal_parms_cal

    keys = [p.key for p in parameters]
    if len(set(keys)) != len(keys):
        raise ValueError(f"parameter keys must be distinct: {keys}")
    if not parameter_sets:
        raise ValueError("no parameter sets to run")
    path = txtinout / "cal_parms.cal"
    cal_parms = parse_cal_parms_cal(path) if path.is_file() else None
    for run_id, values in enumerate(parameter_sets, start=1):
        try:
            check_changes(changes_for(parameters, values), cal_parms)
        except ValueError as exc:
            raise ValueError(f"parameter set {run_id}: {exc}") from exc


def _inputs_fingerprint(txtinout: Path) -> tuple[str, int]:
    """A hash of the input files' names, sizes and times, and their total size."""
    digest = hashlib.sha256()
    total = 0
    for entry in sorted(txtinout.iterdir()):
        if entry.is_file() and is_input_file(entry.name):
            stat = entry.stat()
            total += stat.st_size
            digest.update(f"{entry.name}\0{stat.st_size}\0{stat.st_mtime_ns}\n".encode())
    return digest.hexdigest(), total


def inputs_fingerprint(txtinout: Path) -> str:
    """The hash a batch keeps of the project's input files (names, sizes and times)."""
    return _inputs_fingerprint(Path(txtinout).resolve())[0]


def _check_disk(batch_dir: Path, needed: int) -> None:
    probe = batch_dir
    while not probe.exists():
        probe = probe.parent
    free = shutil.disk_usage(probe).free
    if free < needed + _DISK_MARGIN:
        raise OSError(
            f"{probe}: {free / 2**30:.1f} GB free, the worker folders need about "
            f"{(needed + _DISK_MARGIN) / 2**30:.1f} GB"
        )


def _clear(folder: Path, keep: frozenset[str]) -> None:
    for entry in folder.iterdir():
        if entry.is_file() and entry.name not in keep:
            entry.unlink()


def _prepare(txtinout: Path, folder: Path, configure: Configure | None) -> _Worker:
    """Build or refresh a worker; its input files are the ones present after ``configure``.

    The files ``configure`` hooks edit (:data:`RESET_FILES`) are copied
    fresh from the project first, so a batch never inherits the edits of
    another batch that shared the worker.
    """
    prepare_worker(txtinout, folder)
    sources = {e.name for e in txtinout.iterdir() if e.is_file() and is_input_file(e.name)}
    _clear(folder, frozenset(sources))  # outputs of an interrupted run
    for name in RESET_FILES:
        (folder / name).unlink(missing_ok=True)
        if (txtinout / name).is_file():
            shutil.copy2(txtinout / name, folder / name)
    if configure is not None:
        configure(folder)
    names = {e.name for e in folder.iterdir() if e.is_file()}
    return _Worker(path=folder, inputs=frozenset(names | {CALIBRATION_CAL}))


def _run_one(
    worker: _Worker,
    run_id: int,
    parameters: Sequence[Parameter],
    values: Mapping[str, float],
    *,
    command: Sequence[str],
    extract: Extractor,
    timeout: float | None,
    active: set[subprocess.Popen[bytes]],
    lock: threading.Lock,
    stop: threading.Event,
) -> tuple[RunResult, Mapping[str, pd.DataFrame]] | None:
    _clear(worker.path, worker.inputs)
    write_calibration_cal(
        worker.path / CALIBRATION_CAL,
        changes_for(parameters, values),
        title=f"calibration.cal: swatplus-ai run {run_id}",
    )
    started = datetime.now().astimezone().isoformat(timespec="seconds")
    t0 = time.perf_counter()
    log = worker.path / STDOUT_NAME
    status: Status
    message: str | None = None
    with log.open("wb") as out:
        proc = subprocess.Popen(
            list(command),
            cwd=worker.path,
            stdout=out,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            creationflags=_creation_flags(),
        )
        with lock:
            if stop.is_set():  # the batch stopped while this run was starting
                proc.kill()
            active.add(proc)
        try:
            code = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            code = None
        finally:
            with lock:
                active.discard(proc)
    if stop.is_set():
        return None  # killed by an interruption: the run stays pending
    tail = _tail(log)
    if code is None:
        status, message = "timeout", f"no result after {timeout:g} s"
    elif code == 0 and SUCCESS_TEXT in tail:
        status = "ok"
    else:
        last = " | ".join(line.strip() for line in tail.splitlines()[-4:] if line.strip())
        status, message = "failed", f"exit code {code}: {last}"[:1000]
    outputs: Mapping[str, pd.DataFrame] = {}
    if status == "ok":
        try:
            outputs = extract(worker.path)
        except Exception as exc:  # a bad output file fails this run only
            status, message = "failed", f"extraction failed: {exc!r}"[:1000]
    return (
        RunResult(
            run_id=run_id,
            status=status,
            worker=worker.path.name,
            started=started,
            seconds=round(time.perf_counter() - t0, 1),
            message=message,
        ),
        outputs,
    )


def _creation_flags() -> int:
    """On Windows: below normal priority, and no console window for each run.

    SWAT+ is a console program; started from the desktop app (which has no
    console) each run would open a window of its own over the user's.
    """
    if sys.platform == "win32":
        return subprocess.BELOW_NORMAL_PRIORITY_CLASS | subprocess.CREATE_NO_WINDOW
    return 0


def _tail(path: Path) -> str:
    with path.open("rb") as handle:
        handle.seek(0, os.SEEK_END)
        handle.seek(max(0, handle.tell() - _TAIL_BYTES))
        return handle.read().decode("utf-8", errors="replace")


__all__ = [
    "RESET_FILES",
    "STDOUT_NAME",
    "SUCCESS_TEXT",
    "WORKERS_DIR",
    "BatchAbortedError",
    "Configure",
    "Extractor",
    "RunResult",
    "Status",
    "default_runs_root",
    "default_workers",
    "inputs_fingerprint",
    "keep_awake",
    "next_batch_dir",
    "run_batch",
]
