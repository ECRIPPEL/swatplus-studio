"""Reading a batch or a whole calibration back: progress, failures, CSV exports.

A long calibration runs for days; these helpers answer "how far is it, and
what failed?" from the ``runs.sqlite`` files alone, without the
configuration and while the batch may still be running (SQLite readers do
not block the writer):

* :func:`batch_status` counts a batch's runs by status, with the mean run
  time and a rough time left for a number of parallel workers;
* :func:`calibration_status` does it for every step of a calibration
  folder (``<iteration>/morris``, ``<iteration>/runs``, ``validation/runs``),
  in the order the steps run, and marks the steps whose ``scores.csv`` is
  written (finished);
* :func:`failures` lists the runs that failed or timed out, with their messages;
* :func:`export_tables` writes ``runs.csv`` and one CSV per kept output.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from swatplus_studio.runner.store import STORE_NAME, RunStore

_STATUSES = ("ok", "failed", "timeout", "pending")


@dataclass(frozen=True)
class BatchStatus:
    folder: Path
    total: int
    ok: int
    failed: int
    timeout: int
    pending: int
    mean_seconds: float | None  # of the runs that finished, ok or not
    finished: bool  # the calibration wrote this step's scores.csv

    def hours_left(self, workers: int) -> float | None:
        """Rough time left: the pending runs at the mean run time, ``workers`` at a time."""
        if self.mean_seconds is None or workers < 1:
            return None
        rounds = -(-self.pending // workers)  # ceiling
        return rounds * self.mean_seconds / 3600


def batch_status(folder: Path) -> BatchStatus:
    """The status counts of the batch in ``folder`` (a folder holding ``runs.sqlite``)."""
    folder = Path(folder)
    runs = _runs(folder)
    counts = runs["status"].value_counts()
    done = runs[runs["status"] != "pending"]["seconds"].dropna()
    return BatchStatus(
        folder=folder,
        total=len(runs),
        ok=int(counts.get("ok", 0)),
        failed=int(counts.get("failed", 0)),
        timeout=int(counts.get("timeout", 0)),
        pending=int(counts.get("pending", 0)),
        mean_seconds=float(done.mean()) if not done.empty else None,
        finished=(folder / "scores.csv").is_file(),
    )


def calibration_status(root: Path) -> pd.DataFrame:
    """One row per step of the calibration folder ``root``, in run order."""
    root = Path(root)
    rows = []
    for store in sorted(root.glob(f"*/*/{STORE_NAME}"), key=lambda p: _step_order(root, p.parent)):
        status = batch_status(store.parent)
        rows.append(
            {
                "step": store.parent.relative_to(root).as_posix(),
                "total": status.total,
                "ok": status.ok,
                "failed": status.failed,
                "timeout": status.timeout,
                "pending": status.pending,
                "mean_seconds": status.mean_seconds,
                "finished": status.finished,
            }
        )
    return pd.DataFrame(
        rows,
        columns=["step", "total", "ok", "failed", "timeout", "pending", "mean_seconds", "finished"],
    )


def failures(folder: Path) -> pd.DataFrame:
    """The runs of a batch that failed or timed out: ``run_id, status, worker, seconds, message``."""
    runs = _runs(Path(folder))
    bad = runs[runs["status"].isin(["failed", "timeout"])]
    return bad[["run_id", "status", "worker", "seconds", "message"]].reset_index(drop=True)


def export_tables(folder: Path, out: Path, names: Sequence[str] | None = None) -> list[Path]:
    """Write ``runs.csv`` (parameters and status) and one CSV per kept output (``names``: all)."""
    folder, out = Path(folder), Path(out)
    out.mkdir(parents=True, exist_ok=True)
    store = RunStore(folder / STORE_NAME)
    paths = [out / "runs.csv"]
    store.runs().to_csv(paths[0], index=False)
    for name in names if names is not None else output_names(folder):
        path = out / f"{name}.csv"
        store.load(name).to_csv(path, index=False)
        paths.append(path)
    return paths


def output_names(folder: Path) -> list[str]:
    """The outputs a batch keeps (its ``out_<name>`` tables)."""
    with closing(_connect(Path(folder))) as con:
        rows = con.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name LIKE 'out\\_%' ESCAPE '\\'"
        )
        return sorted(r[0][4:] for r in rows)


def _runs(folder: Path) -> pd.DataFrame:
    with closing(_connect(folder)) as con:
        return pd.read_sql(
            "SELECT run_id, status, worker, started, seconds, message FROM runs ORDER BY run_id",
            con,
        )


def _connect(folder: Path) -> sqlite3.Connection:
    path = folder / STORE_NAME
    if not path.is_file():
        raise FileNotFoundError(f"no {STORE_NAME} in {folder}")
    return sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)


def _step_order(root: Path, folder: Path) -> tuple[int, int, str]:
    """Iterations by when they were created, Morris before runs, validation last."""
    top = folder.parent
    created = min((p.stat().st_ctime_ns for p in top.glob(f"*/{STORE_NAME}")), default=0)
    last = 1 if top.name == "validation" else 0
    return (last, created, {"morris": "0", "runs": "1"}.get(folder.name, folder.name))


__all__ = [
    "BatchStatus",
    "batch_status",
    "calibration_status",
    "export_tables",
    "failures",
    "output_names",
]
