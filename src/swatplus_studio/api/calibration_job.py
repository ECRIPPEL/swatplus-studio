"""The blocks of a calibration, run one after another from the Calibration screen.

:class:`CalibrationJob` runs :func:`~swatplus_studio.calibration.driver.run_calibration`
in a thread up to one step (``stop_after``) at a time, for each block of
a chain (the block started and the ones after it), with one
configuration: the setup as it was at the start. The screen follows the
runs through the calibration folder, as it follows one started from the
command line; the job only says which block is running here, and why the
last one ended (``GET /api/calibration/job``). Stopping kills the runs
going on and ends the chain; the finished runs are kept, and running the
block again resumes it.
"""

from __future__ import annotations

import datetime as dt
import logging
import threading
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

from swatplus_studio.calibration.config import CalibrationConfig
from swatplus_studio.calibration.driver import run_calibration
from swatplus_studio.runner.engine import BatchCancelledError

__all__ = ["CalibrationJob", "JobStatus"]

_log = logging.getLogger(__name__)

JobState = Literal["idle", "running", "done", "stopped", "failed"]


class JobStatus(BaseModel):
    """Where the block started on the screen is."""

    model_config = ConfigDict(frozen=True, alias_generator=to_camel, populate_by_name=True)

    state: JobState
    block: str | None = None  # the step, "iteration1/morris"
    root: str | None = None  # the calibration folder
    started_at: str | None = None
    finished_at: str | None = None
    error: str | None = None


def _now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


class CalibrationJob:
    """Runs blocks of a calibration in a thread, one after another; one chain at a time."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._status = JobStatus(state="idle")
        self._cancel = threading.Event()

    def status(self) -> JobStatus:
        with self._lock:
            return self._status

    def running(self, root: Path | None = None) -> bool:
        """Whether a block runs (in ``root``, when given)."""
        status = self.status()
        if status.state != "running":
            return False
        return root is None or status.root == Path(root).as_posix()

    def start(
        self,
        config: CalibrationConfig,
        root: Path,
        blocks: str | Sequence[str],
        *,
        on_end: Callable[[JobStatus], None] | None = None,
        after: Callable[[], None] | None = None,
    ) -> bool:
        """Run ``config`` in ``root`` through ``blocks``, in order; False when a block runs already.

        Each block starts when the one before it has ended well; one that
        stops or fails ends the chain. ``after`` runs once the last block has
        ended well, before the job says so (the post-processing of a
        calibration's last block); an exception it raises ends the job as
        failed, the block's runs kept. ``on_end`` gets each block's last
        status, however it ended (the server keeps it in the project's
        record); an exception it raises is logged.
        """
        chain = (blocks,) if isinstance(blocks, str) else tuple(blocks)
        if not chain:
            raise ValueError("no block to run")
        with self._lock:
            if self._status.state == "running":
                return False
            self._cancel = threading.Event()
            self._status = JobStatus(
                state="running", block=chain[0], root=Path(root).as_posix(), started_at=_now()
            )
            cancel = self._cancel
        thread = threading.Thread(
            target=self._run, args=(config, Path(root), chain, cancel, on_end, after), daemon=True
        )
        thread.start()
        return True

    def stop(self) -> JobStatus:
        """Ask the running block to stop; its runs going on are killed within a second."""
        with self._lock:
            if self._status.state == "running":
                self._cancel.set()
            return self._status

    def _next(self, block: str) -> JobStatus:
        """The block that ran has ended well: ``block`` runs now; the status the ended one had."""
        with self._lock:
            ended = self._status.model_copy(update={"state": "done", "finished_at": _now()})
            self._status = self._status.model_copy(
                update={"block": block, "started_at": _now(), "finished_at": None}
            )
        return ended

    @staticmethod
    def _keep(on_end: Callable[[JobStatus], None] | None, status: JobStatus) -> None:
        if on_end is None:
            return
        try:
            on_end(status)
        except Exception:  # keeping the record must not change how the block ended
            _log.warning("could not keep the block in the project's record", exc_info=True)

    def _run(
        self,
        config: CalibrationConfig,
        root: Path,
        chain: tuple[str, ...],
        cancel: threading.Event,
        on_end: Callable[[JobStatus], None] | None = None,
        after: Callable[[], None] | None = None,
    ) -> None:
        state: JobState = "done"
        error: str | None = None
        for position, block in enumerate(chain):
            if position > 0 and cancel.is_set():
                break  # stopped as the block before ended: it stays done, the next waits
            if position > 0:
                self._keep(on_end, self._next(block))
            try:
                run_calibration(config, root=root, stop_after=block, cancel=cancel)
            except BatchCancelledError:
                state = "stopped"
                break
            except Exception as exc:  # the screen shows why the block ended
                _log.exception("calibration block %s failed", block)
                state, error = "failed", str(exc)
                break
        else:
            try:
                if after is not None:
                    after()
            except Exception as exc:  # the runs are kept; the post-processing can run again
                _log.exception("post-processing after %s failed", chain[-1])
                state, error = "failed", f"post-processing: {exc}"
        # Kept in the record before the job says it ended, so a reader that
        # sees the end also finds the block in the record.
        with self._lock:
            ended = self._status.model_copy(
                update={"state": state, "finished_at": _now(), "error": error}
            )
        self._keep(on_end, ended)
        with self._lock:
            self._status = ended
