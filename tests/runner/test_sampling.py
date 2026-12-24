"""Tests for :mod:`swatplus_studio.runner.sampling`."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError

from swatplus_studio.runner import (
    Parameter,
    ParameterRange,
    read_swatrunr_inputs,
    read_table,
    sample,
)

RANGES = [
    ParameterRange(name="cn2", change="pctchg", min=-25, max=25),
    ParameterRange(name="alpha", change="absval", min=0.001, max=0.3, label="alpha_bf"),
    ParameterRange(name="esco", change="absval", min=0.01, max=1.0),
]


def _matrix(sets: list[dict[str, float]]) -> np.ndarray:
    return np.array([[s[r.key] for r in RANGES] for s in sets])


def test_lhs_puts_one_value_in_each_stratum() -> None:
    values = _matrix(sample(RANGES, 250, method="lhs", seed=123, step="iteration1"))
    for j, r in enumerate(RANGES):
        strata = np.floor((values[:, j] - r.min) / (r.max - r.min) * 250).astype(int)
        assert sorted(strata) == list(range(250))


def test_random_stays_in_range_without_strata() -> None:
    values = _matrix(sample(RANGES, 250, method="random", seed=123, step="iteration1"))
    lows, highs = np.array([r.min for r in RANGES]), np.array([r.max for r in RANGES])
    assert ((values >= lows) & (values <= highs)).all()
    strata = np.floor((values[:, 0] + 25) / 50 * 250).astype(int)
    assert len(set(strata)) < 200  # about 63% of the strata, not all


def test_one_seed_reproduces_every_step_and_steps_differ() -> None:
    first = sample(RANGES, 20, seed=123, step="iteration1")
    assert sample(RANGES, 20, seed=123, step="iteration1") == first
    other_step = _matrix(sample(RANGES, 20, seed=123, step="iteration2"))
    other_seed = _matrix(sample(RANGES, 20, seed=124, step="iteration1"))
    unit = (_matrix(first) - _matrix(first).min(0)) / np.ptp(_matrix(first), 0)
    for other in (other_step, other_seed):
        normal = (other - other.min(0)) / np.ptp(other, 0)
        assert abs(np.corrcoef(unit[:, 0], normal[:, 0])[0, 1]) < 0.9
    assert list(first[0]) == ["cn2", "alpha_bf", "esco"]


def test_ranges_must_be_ordered() -> None:
    with pytest.raises(ValidationError, match="must be below"):
        ParameterRange(name="cn2", change="pctchg", min=5, max=5)


def test_read_table(tmp_path: Path) -> None:
    parameters = [r.parameter() for r in RANGES]
    path = tmp_path / "sets.csv"
    path.write_text("run_id,cn2,alpha_bf,esco\n1,-5,0.1,0.5\n2,10,0.2,0.9\n")
    assert read_table(path, parameters)[1] == {"cn2": 10.0, "alpha_bf": 0.2, "esco": 0.9}
    path.write_text("cn2,alpha,esco\n1,2,3\n")
    with pytest.raises(ValueError, match="missing \\['alpha_bf'\\], extra \\['alpha'\\]"):
        read_table(path, parameters)


def test_read_swatrunr_inputs(tmp_path: Path) -> None:
    path = tmp_path / "inputs.sqlite"
    with closing(sqlite3.connect(path)) as con, con:
        con.execute(
            "CREATE TABLE parameter_definition (par_name, parameter, file_name, change, full_name)"
        )
        con.executemany(
            "INSERT INTO parameter_definition VALUES (?, ?, ?, ?, ?)",
            [
                ("cn2", "cn2", "hru", "pctchg", "cn2::cn2.hru | change = pctchg"),
                ("alpha_bf", "alpha", "aqu", "absval", "alpha_bf::alpha.aqu | change = absval"),
            ],
        )
        con.execute("CREATE TABLE parameter_values (cn2 REAL, alpha_bf REAL)")
        con.executemany(
            "INSERT INTO parameter_values VALUES (?, ?)", [(-10.6, 0.146), (14.4, 0.002)]
        )
    parameters, sets = read_swatrunr_inputs(path)
    assert parameters == [
        Parameter(name="cn2", change="pctchg"),
        Parameter(name="alpha", change="absval", label="alpha_bf"),
    ]
    assert sets == [{"cn2": -10.6, "alpha_bf": 0.146}, {"cn2": 14.4, "alpha_bf": 0.002}]
