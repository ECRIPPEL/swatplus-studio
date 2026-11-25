"""One calibration block at a time, run from the Calibration screen.

:class:`CalibrationJob` runs :func:`~swatplus_ai.calibration.driver.run_calibration`
in a thread up to one step (``stop_after``), so the screen runs the
calibration block by block. The screen follows the runs through the
calibration folder, as it follows one started from the command line;
the job only says whether a block is running here, and why the last one
ended (``GET /api/calibration/job``). Stopping kills the runs going on;
the finished ones are kept, and running the block again resumes it.
"""

from __future__ import annotations

import datetime as dt
import logging
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

from swatplus_ai.calibration.config import CalibrationConfig
from swatplus_ai.calibration.driver import run_calibration
from swatplus_ai.runner.engine import BatchCancelledError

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
    """Runs one block of a calibration in a thread; one at a time."""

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
        block: str,
        *,
        on_end: Callable[[JobStatus], None] | None = None,
        after: Callable[[], None] | None = None,
    ) -> bool:
        """Run ``config`` in ``root`` up to ``block``; False when a block runs already.

        ``after`` runs once the block has ended well, before the job says so
        (the post-processing of a calibration's last block); an exception it
        raises ends the job as failed, the block's runs kept. ``on_end`` gets
        the block's last status, however it ended (the server keeps it in the
        project's record); an exception it raises is logged.
        """
        with self._lock:
            if self._status.state == "running":
                return False
            self._cancel = threading.Event()
            self._status = JobStatus(
                state="running", block=block, root=Path(root).as_posix(), started_at=_now()
            )
            cancel = self._cancel
        thread = threading.Thread(
            target=self._run, args=(config, Path(root), block, cancel, on_end, after), daemon=True
        )
        thread.start()
        return True

    def stop(self) -> JobStatus:
        """Ask the running block to stop; its runs going on are killed within a second."""
        with self._lock:
            if self._status.state == "running":
                self._cancel.set()
            return self._status

    def _finish(self, state: JobState, error: str | None = None) -> None:
        with self._lock:
            self._status = self._status.model_copy(
                update={"state": state, "finished_at": _now(), "error": error}
            )

    def _run(
        self,
        config: CalibrationConfig,
        root: Path,
        block: str,
        cancel: threading.Event,
        on_end: Callable[[JobStatus], None] | None = None,
        after: Callable[[], None] | None = None,
    ) -> None:
        try:
            run_calibration(config, root=root, stop_after=block, cancel=cancel)
        except BatchCancelledError:
            self._finish("stopped")
        except Exception as exc:  # the screen shows why the block ended
            _log.exception("calibration block %s failed", block)
            self._finish("failed", str(exc))
        else:
            try:
                if after is not None:
                    after()
            except Exception as exc:  # the runs are kept; the post-processing can run again
                _log.exception("post-processing after %s failed", block)
                self._finish("failed", f"post-processing: {exc}")
            else:
                self._finish("done")
        if on_end is not None:
            try:
                on_end(self.status())
            except Exception:  # keeping the record must not change how the block ended
                _log.warning("could not keep the block in the project's record", exc_info=True)
