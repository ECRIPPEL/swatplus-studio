"""End-to-end tests of :func:`swatplus_studio.calibration.driver.run_calibration` with a fake SWAT+."""

from __future__ import annotations

import math
import shutil
import sys
import threading
from pathlib import Path

import pandas as pd
import pytest
import yaml
from typer.testing import CliRunner

from swatplus_studio.calibration import driver
from swatplus_studio.calibration.config import load_config
from swatplus_studio.calibration.driver import CONFIG_NAME, run_calibration, workers_dir
from swatplus_studio.cli import app as root_app
from swatplus_studio.runner import STORE_NAME, BatchCancelledError, RunStore
from swatplus_studio.runner.engine import RunResult

FIXTURE = Path(__file__).parents[1] / "fixtures" / "txtinout_minimal"
FAKE = Path(__file__).with_name("fake_swatplus_cal.py")


@pytest.fixture
def setup(tmp_path: Path) -> Path:
    """A project copy, observed flow and ET of the cn2 = 0, esco = 0.5 run, and the YAML."""
    project = Path(shutil.copytree(FIXTURE, tmp_path / "TxtInOut"))
    with (project / "print.prt").open("a", encoding="utf-8") as prt:  # rows a full print.prt has
        prt.write("lsunit_wb  n  n  n  n\naquifer  n  n  n  n\n")
    days = pd.date_range("2001-01-01", "2001-12-31", freq="D")
    flow = [10 * (1 + 0.5 * math.sin(d.dayofyear / 10)) for d in days]
    pd.DataFrame({"channel": 1, "date": days.strftime("%Y-%m-%d"), "flow": flow}).to_csv(
        tmp_path / "flow.csv", index=False
    )
    months = pd.date_range("2001-01-01", periods=12, freq="MS").strftime("%Y-%m-%d")
    pd.DataFrame({"lsu": 1, "date": months, "et_mm": 25.0}).to_csv(tmp_path / "et.csv", index=False)
    config = {
        "name": "test",
        "project": "TxtInOut",
        "executable": [sys.executable, str(FAKE)],
        "seed": 123,
        "workers": 2,
        "window": {"start": "2001-01-01", "end": "2001-12-31"},
        "observed": {"flow": "flow.csv", "et": "et.csv"},
        "gauges": {"rc": [1], "bfi": [1]},
        "parameters": [
            {"name": "cn2", "change": "pctchg", "min": -20, "max": 20},
            {"name": "esco", "change": "absval", "min": 0.1, "max": 0.9},
        ],
        "iterations": [
            {
                "name": "iteration1",
                "morris": {"trajectories": 2},
                "runs": 20,
                "bfi_tolerance_pct": 500,
                "et_tolerance_pct": 40,
            },
            {
                "name": "iteration2",
                "step": "monthly",
                "morris": None,
                "runs": 10,
                "bfi_tolerance_pct": 500,
            },
        ],
        "validation": {"first_year": 2000, "last_year": 2001, "warmup_years": 1},
    }
    path = tmp_path / "calibration.yaml"
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    return path


def test_two_iterations_narrow_the_ranges_and_resume(
    setup: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(driver, "_remove_workers", lambda folder: None)  # to look inside them
    config = load_config(setup)
    seen: list[str] = []
    outcome = run_calibration(config, progress=lambda step, r, ok, total: seen.append(step))
    results = outcome.iterations
    assert [r.name for r in results] == ["iteration1", "iteration2"]
    first = results[0]
    assert first.runs == 20
    assert first.ok == 20
    assert 2 <= first.accepted < 20
    assert set(first.classes) == {"cn2", "esco"}
    narrowed = {r.key: r for r in first.next_ranges}
    assert -20 < narrowed["cn2"].min < narrowed["cn2"].max < 20  # accepted runs have |cn2| <= 10
    assert 0.1 < narrowed["esco"].min < narrowed["esco"].max < 0.9
    assert results[1].ranges == first.next_ranges
    assert seen.count("iteration1/morris") == 6  # 2 trajectories of 3 runs
    assert seen.count("iteration1/sample") == 20

    root = first.folder.parent
    assert root == outcome.root
    assert root.name == "test_v1"
    assert root.parent == setup.parent / "TxtInOut" / "swatplus_studio_v1" / "runs" / "calibration"
    assert (root / CONFIG_NAME).is_file()
    scores = pd.read_csv(first.folder / "runs" / "scores.csv")
    assert {"e_rc", "e_bfi", "e_et", "e_agg", "accepted"} <= set(scores.columns)
    accepted = scores[scores["accepted"]]
    assert (accepted["e_rc"] <= 0.2 + 1e-9).all()
    assert (accepted["e_et"] <= 0.4 + 1e-9).all()
    second = pd.read_csv(results[1].folder / "runs" / "scores.csv")
    assert second["nse"].notna().all()  # monthly step: NSE and KGE enter
    indices = pd.read_csv(first.folder / "morris" / "indices.csv")
    assert set(indices["metric"]) >= {"e_rc", "e_et", "e_agg"}
    pool = workers_dir(config, root)
    assert pool == root.parents[2] / "app" / "cache" / "workers" / "calibration-test_v1"
    assert sorted(p.name for p in pool.iterdir()) == ["w01", "w02"]
    check = outcome.validation
    assert check is not None
    assert check.runs == results[1].accepted  # the last iteration's accepted sets
    assert check.ok == check.runs
    assert check.accepted == check.runs  # the fake gives the same flows in every period
    assert seen.count("validation") == check.runs
    worker_sim = (pool / "w01" / "time.sim").read_text().splitlines()[2].split()
    assert worker_sim[:4] == ["0", "2000", "0", "2001"]  # set_period on the shared worker

    again: list[str] = []
    rerun = run_calibration(config, progress=lambda step, r, ok, total: again.append(step))
    assert again == []  # every run was already saved
    assert rerun.iterations[0].folder == first.folder
    assert [r.next_ranges for r in rerun.iterations] == [r.next_ranges for r in results]


def test_a_gauge_at_the_start_of_its_channel_keeps_the_inflow(
    setup: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``gauges.positions``: the runs keep the channel's inflow, 80 % of the fake's outflow."""
    monkeypatch.setattr(driver, "_remove_workers", lambda folder: None)  # to look inside them
    data = yaml.safe_load(setup.read_text())
    data.pop("validation")
    data |= {
        "name": "inlet",
        "gauges": {"rc": [1], "bfi": [1], "positions": {1: "inlet"}},
        "iterations": [
            data["iterations"][0] | {"runs": 2, "rc_tolerance_pct": 500, "et_tolerance_pct": 500}
        ],
    }
    setup.write_text(yaml.safe_dump(data))
    (first,) = run_calibration(load_config(setup)).iterations
    pool = workers_dir(load_config(setup), first.folder.parent)
    rows = (pool / "w01" / "object.prt").read_text().splitlines()[2:]
    assert [r.split()[3] for r in rows] == ["tot", "cha_fp"]
    store = RunStore(first.folder / "runs" / STORE_NAME)
    cn2 = store.runs().set_index("run_id").filter(like="cn2").iloc[:, 0]
    flow = store.load("flow")
    doy = pd.to_datetime(flow["date"]).dt.dayofyear
    outflow = (10 + flow["run_id"].map(cn2) / 5) * (1 + 0.5 * (doy / 10).map(math.sin))
    assert (flow["cha001"] / outflow).to_numpy() == pytest.approx(0.8, rel=1e-6)


def test_the_command_runs_the_calibration(setup: Path) -> None:
    result = CliRunner().invoke(root_app, ["calibrate", str(setup)])
    assert result.exit_code == 0, result.output
    assert "iteration2" in result.output
    assert "runs accepted" in result.output
    assert "still accepted" in result.output


def test_a_bad_yaml_is_reported_without_a_traceback(tmp_path: Path) -> None:
    bad = tmp_path / "bad.yaml"
    bad.write_text("seed: 1\n")
    result = CliRunner().invoke(root_app, ["calibrate", str(bad)])
    assert result.exit_code == 1
    assert "calibrate failed" in result.output
    assert "Traceback" not in result.output


def test_one_step_at_a_time_and_a_stop_that_resumes(setup: Path) -> None:
    config = load_config(setup)
    first = run_calibration(config, stop_after="iteration1/morris")
    root = first.root
    assert first.iterations == ()  # the screening alone finishes no iteration
    assert (root / "iteration1" / "morris" / "scores.csv").is_file()
    assert not (root / "iteration1" / "runs").exists()
    with pytest.raises(ValueError, match="unknown step"):
        run_calibration(config, stop_after="iteration9/runs")

    cancel = threading.Event()

    def stop_after_three(step: str, result: RunResult, ok: int, total: int) -> None:
        if step == "iteration1/sample" and ok >= 3:
            cancel.set()

    with pytest.raises(BatchCancelledError):
        run_calibration(
            config, stop_after="iteration1/runs", cancel=cancel, progress=stop_after_three
        )
    saved = RunStore(root / "iteration1" / "runs" / STORE_NAME).runs()
    assert 3 <= int((saved["status"] == "ok").sum()) < 20  # the finished runs are kept

    again = run_calibration(config, stop_after="iteration1/runs")
    assert again.root == root
    assert [r.name for r in again.iterations] == ["iteration1"] and again.iterations[0].ok == 20
    assert not (root / "iteration2").exists()


def test_the_narrowing_quantiles_can_be_set(setup: Path, tmp_path: Path) -> None:
    data = yaml.safe_load(setup.read_text())
    classes = ["High importance + interaction", "High importance", "Low importance", "Not screened"]
    data["narrowing"] = {name: [0.4, 0.6] for name in classes}
    path = setup.with_name("narrow.yaml")
    path.write_text(yaml.safe_dump(data))
    tight = run_calibration(load_config(path), stop_after="iteration1/runs").iterations[0]
    standard = run_calibration(load_config(setup), stop_after="iteration1/runs").iterations[0]
    width = {r.key: r.max - r.min for r in standard.next_ranges}
    assert all(r.max - r.min < width[r.key] for r in tight.next_ranges)
    for bad, message in (
        ({"Very low": [0.1, 0.9]}, "unknown Morris class"),
        ({"Low importance": [0.9, 0.1]}, "low < high"),
    ):
        data["narrowing"] = bad
        path.write_text(yaml.safe_dump(data))
        with pytest.raises(ValueError, match=message):
            load_config(path)


def test_config_errors(setup: Path, tmp_path: Path) -> None:
    data = yaml.safe_load(setup.read_text())
    data["iterations"][0]["morris"] = None
    bad = tmp_path / "bad.yaml"
    bad.write_text(yaml.safe_dump(data))
    with pytest.raises(ValueError, match="first iteration needs a Morris"):
        load_config(bad)
    data = yaml.safe_load(setup.read_text())
    data["gauges"]["bfi"] = [2]
    bad.write_text(yaml.safe_dump(data))
    with pytest.raises(ValueError, match="not in chandeg"):
        run_calibration(load_config(bad))
    for change, message in (
        (
            {"iterations": [{"name": "i1", "nse_min": 0.5}]},
            "only scored at a monthly or daily step",
        ),
        (
            {
                "iterations": [
                    {"name": "i1"},
                    {"name": "i2", "morris": None, "auto_drop_threshold": 0},
                ]
            },
            "needs this iteration's own Morris",
        ),
        ({"et_lsus": [1], "observed": {"flow": "flow.csv"}}, "et_lsus needs observed ET"),
        ({"gauges": {"rc": [1], "positions": {2: "inlet"}}}, "channels that are not gauges"),
        ({"gauges": {"rc": [1], "positions": {1: "top"}}}, "'inlet', 'middle' or 'outlet'"),
        (
            {"validation": {"first_year": 2000, "last_year": 2001, "warmup_years": 2}},
            "prints nothing",
        ),
    ):
        data = yaml.safe_load(setup.read_text()) | change
        bad.write_text(yaml.safe_dump(data))
        with pytest.raises(ValueError, match=message):
            load_config(bad)


def test_the_workers_go_when_the_calibration_ends(setup: Path) -> None:
    data = yaml.safe_load(setup.read_text())
    data.pop("validation")
    data |= {
        "name": "short",
        "iterations": [
            data["iterations"][0] | {"runs": 2, "rc_tolerance_pct": 500, "et_tolerance_pct": 500}
        ],
    }
    setup.write_text(yaml.safe_dump(data))
    config = load_config(setup)
    outcome = run_calibration(config)
    assert outcome.iterations, "the calibration ran to its end"
    assert not workers_dir(config, outcome.root).exists()
