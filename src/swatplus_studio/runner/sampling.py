"""Parameter sets for a batch: drawn from ranges, or read from a table.

* :class:`ParameterRange` is a :class:`~.calibration_cal.Parameter` with
  the ``min`` and ``max`` it is drawn between.
* :func:`sample` draws ``n`` sets by Latin Hypercube (``lhs``: each
  parameter has one value in each of ``n`` equal strata of its range) or
  plain uniform sampling (``random``).
* Seeds: a calibration has one base ``seed``; each step (``"iteration1/morris"``,
  ``"iteration1/sample"``...) draws from a generator derived from the seed and the
  step's name, so steps never reuse each other's draws and every step is
  reproduced from the base seed alone. Only uniform doubles of numpy's
  PCG64 are used, which numpy keeps stable across versions.
* :func:`read_table` reads sets from a CSV (one column per parameter key,
  one row per run); :func:`read_swatrunr_inputs` reads the parameters and
  sets of a SWATrunR ``inputs.sqlite``, to rerun an R batch exactly.
* :func:`rounded`: a batch runs its values with :data:`DECIMALS` decimal
  places, so the value SWAT+ reads in ``calibration.cal``, the one the
  batch stores and the one its tables show are the same number.
"""

from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Mapping, Sequence
from contextlib import closing
from pathlib import Path
from typing import Final, Literal, Self

import numpy as np
import pandas as pd
from pydantic import model_validator

from swatplus_studio.runner.calibration_cal import Parameter

SamplingMethod = Literal["lhs", "random"]
DECIMALS: Final = 5  # the decimal places of the parameter values a batch runs


def rounded(
    parameter_sets: Sequence[Mapping[str, float]], decimals: int | None = DECIMALS
) -> list[dict[str, float]]:
    """The sets with each value rounded to ``decimals`` places (``None``: as they are)."""
    if decimals is None:
        return [dict(s) for s in parameter_sets]
    # ``+ 0.0`` turns the -0.0 a small negative value rounds to into 0.0
    return [{k: round(float(v), decimals) + 0.0 for k, v in s.items()} for s in parameter_sets]


class ParameterRange(Parameter):
    """A parameter and the range its values are drawn from."""

    min: float
    max: float

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if not self.min < self.max:
            raise ValueError(f"{self.key}: min {self.min:g} must be below max {self.max:g}")
        return self

    def parameter(self) -> Parameter:
        return Parameter(name=self.name, change=self.change, label=self.label)


def step_rng(seed: int, step: str) -> np.random.Generator:
    """The generator of one step of a calibration with base ``seed``."""
    word = int.from_bytes(hashlib.sha256(step.encode("utf-8")).digest()[:8], "little")
    return np.random.Generator(np.random.PCG64(np.random.SeedSequence([seed, word])))


def unit_sample(n: int, k: int, method: SamplingMethod, rng: np.random.Generator) -> np.ndarray:
    """``n`` points in the unit hypercube of dimension ``k``."""
    if n < 1 or k < 1:
        raise ValueError(f"need at least one run and one parameter, got n={n}, k={k}")
    if method == "random":
        return rng.random((n, k))
    if method == "lhs":
        points = np.empty((n, k))
        for j in range(k):
            strata = np.argsort(rng.random(n), kind="stable")  # a random order of the strata
            points[:, j] = (strata + rng.random(n)) / n
        return points
    raise ValueError(f"unknown sampling method {method!r}; use 'lhs' or 'random'")


def sample(
    ranges: Sequence[ParameterRange],
    n: int,
    *,
    method: SamplingMethod = "lhs",
    seed: int,
    step: str,
) -> list[dict[str, float]]:
    """``n`` parameter sets drawn from ``ranges``, keyed by :attr:`Parameter.key`."""
    keys = [r.key for r in ranges]
    if len(set(keys)) != len(keys):
        raise ValueError(f"parameter keys must be distinct: {keys}")
    unit = unit_sample(n, len(ranges), method, step_rng(seed, step))
    low = np.array([r.min for r in ranges])
    high = np.array([r.max for r in ranges])
    values = low + unit * (high - low)
    return [dict(zip(keys, map(float, row), strict=True)) for row in values]


def read_table(path: Path, parameters: Sequence[Parameter]) -> list[dict[str, float]]:
    """Parameter sets from a CSV with one column per parameter key (``run_id`` is ignored)."""
    frame = pd.read_csv(path)
    frame = frame.drop(columns=[c for c in frame.columns if c == "run_id"])
    keys = [p.key for p in parameters]
    missing = [k for k in keys if k not in frame.columns]
    extra = [c for c in frame.columns if c not in keys]
    if missing or extra:
        raise ValueError(
            f"{path}: columns do not match the parameters: missing {missing}, extra {extra}"
        )
    if frame[keys].isna().any().any():
        raise ValueError(f"{path}: empty cells")
    return [dict(zip(keys, map(float, row), strict=True)) for row in frame[keys].to_numpy()]


def read_swatrunr_inputs(path: Path) -> tuple[list[Parameter], list[dict[str, float]]]:
    """The parameters and parameter sets of a SWATrunR ``inputs.sqlite``.

    ``parameter_definition`` gives each column (``par_name``) its SWAT+
    name (``parameter``) and change type; ``parameter_values`` holds one
    row per run, in run order.
    """
    with closing(sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)) as con:
        definition = pd.read_sql(
            "SELECT par_name, parameter, change FROM parameter_definition", con
        )
        values = pd.read_sql("SELECT * FROM parameter_values", con)
    parameters: list[Parameter] = []
    for row in definition.itertuples(index=False):
        if row.change not in ("absval", "pctchg", "abschg"):
            raise ValueError(
                f"{path}: {row.par_name} uses change {row.change!r}, not in calibration.cal"
            )
        label = None if row.par_name == row.parameter else str(row.par_name)
        parameters.append(Parameter(name=str(row.parameter), change=row.change, label=label))
    keys = [p.key for p in parameters]
    if list(values.columns) != keys:
        raise ValueError(
            f"{path}: parameter_values columns {list(values.columns)} differ from {keys}"
        )
    return parameters, [dict(zip(keys, map(float, r), strict=True)) for r in values.to_numpy()]


__all__ = [
    "DECIMALS",
    "ParameterRange",
    "SamplingMethod",
    "read_swatrunr_inputs",
    "read_table",
    "rounded",
    "sample",
    "step_rng",
    "unit_sample",
]
