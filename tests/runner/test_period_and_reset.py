"""Tests for :func:`swatplus_studio.runner.prints.set_period` and the per-batch reset of edited inputs."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

from swatplus_studio.parser.inputs.print_prt import parse_print_prt
from swatplus_studio.parser.inputs.time_sim import parse_time_sim
from swatplus_studio.runner import (
    Parameter,
    first_printed_year,
    read_object_flows,
    run_batch,
    write_object_prt,
)
from swatplus_studio.runner.prints import set_period

FIXTURE = Path(__file__).parents[1] / "fixtures" / "txtinout_minimal"
FAKE = [sys.executable, str(Path(__file__).with_name("fake_swatplus.py"))]


def test_set_period_rewrites_time_sim_and_nyskip(tmp_path: Path) -> None:
    worker = Path(shutil.copytree(FIXTURE, tmp_path / "w01"))
    set_period(worker, first_year=1986, last_year=1999, warmup_years=4)
    sim = parse_time_sim(worker / "time.sim")
    assert (sim.day_start, sim.yrc_start, sim.day_end, sim.yrc_end, sim.step) == (
        0,
        1986,
        0,
        1999,
        0,
    )
    prints = parse_print_prt(worker / "print.prt")
    assert (prints.nyskip, prints.day_start, prints.yrc_start, prints.day_end, prints.yrc_end) == (
        4,
        0,
        0,
        0,
        0,
    )
    assert first_printed_year(worker) == 1990
    with pytest.raises(ValueError, match="nothing to print"):
        set_period(worker, first_year=2000, last_year=2001, warmup_years=2)


def test_edited_inputs_are_reset_for_every_batch(tmp_path: Path) -> None:
    project = Path(shutil.copytree(FIXTURE, tmp_path / "TxtInOut"))
    pool = tmp_path / "workers"
    parameters = [Parameter(name="cn2", change="pctchg")]

    def shifted(worker: Path) -> None:
        write_object_prt(worker, [1])
        set_period(worker, first_year=2000, last_year=2001, warmup_years=0)

    def extract(worker: Path) -> dict[str, object]:
        return {"flow": read_object_flows(worker, [1])}

    first = run_batch(
        project, tmp_path / "a", parameters, [{"cn2": 0.0}], executable=FAKE,
        extract=extract, configure=shifted, workers=1, workers_dir=pool,
    )  # fmt: skip
    assert first.load("flow")["date"].min() == "2000-01-01"  # nyskip 0
    second = run_batch(
        project, tmp_path / "b", parameters, [{"cn2": 0.0}], executable=FAKE,
        extract=extract, configure=lambda w: write_object_prt(w, [1]), workers=1, workers_dir=pool,
    )  # fmt: skip
    assert second.load("flow")["date"].min() == "2001-01-01"  # the project's nyskip 1 again
    assert (pool / "w01" / "time.sim").read_bytes() == (project / "time.sim").read_bytes()
