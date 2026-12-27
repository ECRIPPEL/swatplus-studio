"""The validation started on the Validation screen, run in a thread.

:class:`ValidationJob` runs :func:`~swatplus_studio.validation.run_validation`
then its post-processing (``after``), one validation at a time, and says
where it is: the runs done and ``ok`` of the total, and, once it ended
well, the Evaluation source it gave (``GET /api/validation/job``).
Stopping kills the runs going on; starting the same validation again
resumes it.
"""

from __future__ import annotations

import datetime as dt
import logging
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

from swatplus_studio.runner.engine import BatchCancelledError, RunResult
from swatplus_studio.validation import ValidationSpec, run_validation

__all__ = ["JobPeriod", "ValidationJob", "ValidationJobStatus"]

_log = logging.getLogger(__name__)

JobState = Literal["idle", "running", "done", "stopped", "failed"]


class JobPeriod(BaseModel):
    """The period the validation runs (the screen's ``ValidationPeriod``)."""

    model_config = ConfigDict(frozen=True, alias_generator=to_camel, populate_by_name=True)

    start: str
    end: str
    warmup_years: int


class ValidationJobStatus(BaseModel):
    """Where the validation started on the screen is (the screen's ``ValidationJob``)."""

    model_config = ConfigDict(frozen=True, alias_generator=to_camel, populate_by_name=True)

    state: JobState
    folder: str | None = None  # "validation/v3"
    done: int = 0
    total: int = 0
    ok: int = 0
    started_at: str | None = None
    message: str | None = None
    source: str | None = None  # the Evaluation's source once it ended well: "validated-v3"
    # what it validates, so the screen shows the model and period of the job
    model: str | None = None
    period: JobPeriod | None = None


def _now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


class ValidationJob:
    """Runs one validation at a time in a thread."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._status = ValidationJobStatus(state="idle")
        self._cancel = threading.Event()

    def status(self) -> ValidationJobStatus:
        with self._lock:
            return self._status

    def running(self) -> bool:
        return self.status().state == "running"

    def start(
        self,
        spec: ValidationSpec,
        root: Path,
        *,
        workers_dir: Path,
        graph: Any,
        after: Callable[[], str],
        on_end: Callable[[ValidationJobStatus], None] | None = None,
    ) -> bool:
        """Run ``spec`` in ``root``, then ``after`` (which returns the source it wrote).

        False when a validation runs already. ``on_end`` gets the last
        status however it ended; an exception it raises is logged.
        """
        with self._lock:
            if self._status.state == "running":
                return False
            self._cancel = threading.Event()
            self._status = ValidationJobStatus(
                state="running",
                folder=f"validation/{Path(root).name}",
                total=len(spec.sets),
                started_at=_now(),
                model=spec.model,
                period=JobPeriod(
                    start=spec.period.start.isoformat(),
                    end=spec.period.end.isoformat(),
                    warmup_years=spec.period.warmup_years,
                ),
            )
            cancel = self._cancel
        thread = threading.Thread(
            target=self._run,
            args=(spec, Path(root), workers_dir, graph, after, on_end, cancel),
            daemon=True,
        )
        thread.start()
        return True

    def stop(self) -> ValidationJobStatus:
        """Ask the validation to stop; its runs going on are killed within a second."""
        with self._lock:
            if self._status.state == "running":
                self._cancel.set()
            return self._status

    def _progress(self, result: RunResult, ok: int, total: int) -> None:
        with self._lock:
            self._status = self._status.model_copy(
                update={"done": self._status.done + 1, "ok": ok, "total": total}
            )

    def _run(
        self,
        spec: ValidationSpec,
        root: Path,
        workers_dir: Path,
        graph: Any,
        after: Callable[[], str],
        on_end: Callable[[ValidationJobStatus], None] | None,
        cancel: threading.Event,
    ) -> None:
        state: JobState = "done"
        message: str | None = None
        source: str | None = None
        done = ok = 0
        try:
            store = run_validation(
                spec,
                root,
                workers_dir=workers_dir,
                graph=graph,
                progress=self._progress,
                cancel=cancel,
            )
            runs = store.runs()
            done = int(runs["status"].isin(["ok", "failed", "timeout"]).sum())
            ok = int((runs["status"] == "ok").sum())
            source = after()
        except BatchCancelledError:
            state = "stopped"
        except Exception as exc:  # the screen shows why it ended
            _log.exception("validation in %s failed", root)
            state, message = "failed", str(exc)
        with self._lock:
            update: dict[str, Any] = {"state": state, "message": message, "source": source}
            if state == "done":
                update |= {"done": done, "ok": ok}
            ended = self._status.model_copy(update=update)
        if on_end is not None:
            try:
                on_end(ended)
            except Exception:  # keeping the record must not change how it ended
                _log.warning("could not keep the validation in the project's record", exc_info=True)
        with self._lock:
            self._status = ended
