"""SQLite store of one batch of runs: its definition, each run, and the extracted outputs.

One file, ``runs.sqlite``, in the batch folder:

* ``batch``: key/value definition of the batch (project, executable,
  parameter changes, output names), checked when a batch is resumed;
* ``runs``: one row per parameter set (``run_id``, ``status``
  ``pending`` / ``ok`` / ``failed`` / ``timeout``, worker, start time,
  seconds, message), then one column per parameter key with its value;
* ``out_<name>``: one table per extracted output, the extractor's columns
  plus ``run_id``.

A store written before the parameters had their own columns keeps them
as JSON in a ``parameters`` column; it is read and resumed as it is.
Only the batch's orchestrating process writes, one committed transaction
per finished run, so an interrupted batch keeps every run it finished.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Iterator, Mapping, Sequence
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any, Final

import pandas as pd

STORE_NAME: Final = "runs.sqlite"
# The columns of ``runs`` before the parameters' own; a parameter key may not repeat them.
_RUN_COLUMNS: Final = ("run_id", "status", "worker", "started", "seconds", "message")
_LEGACY_PARAMETERS: Final = "parameters"  # the JSON column of the stores written before


class BatchMismatchError(ValueError):
    """A batch folder already holds runs defined differently."""


class RunStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as con, con:
            yield con

    def definition(self) -> dict[str, Any]:
        """The definition of the batch already in the store (empty when there is none)."""
        if not self.path.is_file():
            return {}
        with closing(sqlite3.connect(self.path)) as con:
            if not _has_table(con, "batch"):
                return {}
            rows = con.execute("SELECT key, value FROM batch").fetchall()
        return {key: json.loads(value) for key, value in rows}

    def initialize(
        self, definition: Mapping[str, Any], parameter_sets: Sequence[Mapping[str, float]]
    ) -> None:
        """Record the batch, or check it against a batch already in the store."""
        wanted = {key: json.dumps(value, sort_keys=True) for key, value in definition.items()}
        sets = [dict(p) for p in parameter_sets]
        with self._db() as con:
            con.execute("CREATE TABLE IF NOT EXISTS batch (key TEXT PRIMARY KEY, value TEXT)")
            stored = dict(con.execute("SELECT key, value FROM batch").fetchall())
            if stored:
                changed = sorted(
                    k for k in wanted.keys() | stored.keys() if wanted.get(k) != stored.get(k)
                )
                if changed:
                    raise BatchMismatchError(
                        f"{self.path} holds a batch defined differently ({', '.join(changed)})"
                    )
                if _saved_sets(con) != sets:
                    raise BatchMismatchError(f"{self.path} holds other parameter sets")
                return
            keys = _parameter_keys(sets)
            columns = ", ".join(f"{_quoted(k)} REAL" for k in keys)
            con.execute("DROP TABLE IF EXISTS runs")  # left by a first start that failed
            con.execute(
                "CREATE TABLE runs (run_id INTEGER PRIMARY KEY, status TEXT, worker TEXT,"
                f" started TEXT, seconds REAL, message TEXT{', ' + columns if keys else ''})"
            )
            con.executemany("INSERT INTO batch VALUES (?, ?)", wanted.items())
            names = "".join(f", {_quoted(k)}" for k in keys)
            marks = "".join(", ?" for _ in keys)
            con.executemany(
                f"INSERT INTO runs (run_id, status{names}) VALUES (?, 'pending'{marks})",
                ((i, *(s[k] for k in keys)) for i, s in enumerate(sets, start=1)),
            )

    def pending(self, *, include_failed: bool = True) -> list[int]:
        """Run ids still to run: never run, and with ``include_failed`` also failed or timed out."""
        where = "status != 'ok'" if include_failed else "status = 'pending'"
        with self._db() as con:
            rows = con.execute(f"SELECT run_id FROM runs WHERE {where} ORDER BY run_id")
            return [r[0] for r in rows]

    def record(
        self,
        run_id: int,
        *,
        status: str,
        worker: str,
        started: str,
        seconds: float,
        message: str | None,
        outputs: Mapping[str, pd.DataFrame],
    ) -> None:
        """Store one finished run and its outputs in a single transaction."""
        with self._db() as con:
            for name, frame in outputs.items():
                table = _table(name)
                if _has_table(con, table):  # a rerun of a failed run replaces nothing stale
                    con.execute(f'DELETE FROM "{table}" WHERE run_id = ?', (run_id,))
                frame.assign(run_id=run_id).to_sql(table, con, if_exists="append", index=False)
            con.execute(
                "UPDATE runs SET status = ?, worker = ?, started = ?, seconds = ?, message = ?"
                " WHERE run_id = ?",
                (status, worker, started, seconds, message, run_id),
            )

    def runs(self) -> pd.DataFrame:
        """Every run with its status and parameter values (one column per parameter)."""
        with self._db() as con:
            frame = pd.read_sql("SELECT * FROM runs ORDER BY run_id", con)
        if _LEGACY_PARAMETERS not in frame.columns:
            return frame
        params = pd.DataFrame(
            [json.loads(p) for p in frame.pop(_LEGACY_PARAMETERS)], index=frame.index
        )
        return pd.concat([frame, params], axis=1)

    def load(self, name: str, runs: Sequence[int] | None = None) -> pd.DataFrame:
        """The extracted output ``name``, optionally for some run ids only."""
        with self._db() as con:
            table = _table(name)
            if not _has_table(con, table):
                raise KeyError(f"no output {name!r} in {self.path}")
            if runs is None:
                return pd.read_sql(f'SELECT * FROM "{table}"', con)
            marks = ", ".join("?" for _ in runs)
            return pd.read_sql(
                f'SELECT * FROM "{table}" WHERE run_id IN ({marks})', con, params=list(runs)
            )


_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")


def _table(name: str) -> str:
    """``out_<name>``; output names are identifiers, so they are safe in SQL."""
    if not _NAME.match(name):
        raise ValueError(f"output names are letters, digits and _: {name!r}")
    return f"out_{name}"


def _has_table(con: sqlite3.Connection, name: str) -> bool:
    row = con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,))
    return row.fetchone() is not None


def _parameter_keys(sets: Sequence[Mapping[str, float]]) -> list[str]:
    """The parameter keys every set has, sorted; they become the columns of ``runs``."""
    keys = sorted(sets[0]) if sets else []
    for run_id, values in enumerate(sets, start=1):
        if sorted(values) != keys:
            raise ValueError(f"parameter set {run_id} has the keys {sorted(values)}, not {keys}")
    taken = {c.casefold() for c in _RUN_COLUMNS} | {_LEGACY_PARAMETERS}
    folded = [k.casefold() for k in keys]  # SQLite column names ignore case
    clash = sorted(
        {k for k, f in zip(keys, folded, strict=True) if f in taken or folded.count(f) > 1}
    )
    if clash:
        raise ValueError(f"parameter keys that cannot be columns of the runs table: {clash}")
    return keys


def _quoted(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _saved_sets(con: sqlite3.Connection) -> list[dict[str, Any]]:
    """The parameter sets in the store, in run order, from either layout of ``runs``."""
    columns = [row[1] for row in con.execute("PRAGMA table_info(runs)")]
    if _LEGACY_PARAMETERS in columns:
        rows = con.execute(f"SELECT {_LEGACY_PARAMETERS} FROM runs ORDER BY run_id")
        return [json.loads(row[0]) for row in rows]
    keys = [c for c in columns if c not in _RUN_COLUMNS]
    if not keys:
        return [{} for _ in con.execute("SELECT run_id FROM runs")]
    selected = ", ".join(_quoted(k) for k in keys)
    rows = con.execute(f"SELECT {selected} FROM runs ORDER BY run_id")
    return [dict(zip(keys, row, strict=True)) for row in rows]


__all__ = ["STORE_NAME", "BatchMismatchError", "RunStore"]
