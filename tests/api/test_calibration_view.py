"""Tests for the Calibration screen's view of a calibration folder and ``/api/calibration``."""

from __future__ import annotations

import json
import math
import shutil
import sys
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import yaml
from fastapi.testclient import TestClient

import swatplus_ai.api.server as server
from swatplus_ai.api.calibration import calibration_view, find_calibration, read_stored_config
from swatplus_ai.api.models import CalibrationBlockVM, CalibrationViewVM, SensitivityBlockVM
from swatplus_ai.calibration.config import load_config
from swatplus_ai.calibration.driver import run_calibration
from swatplus_ai.parser.txtinout import TxtInOutProject

FIXTURE = Path(__file__).parents[1] / "fixtures" / "txtinout_minimal"
FAKE = Path(__file__).parents[1] / "calibration" / "fake_swatplus_cal.py"
MOCK = Path(__file__).parents[2] / "ui" / "src" / "mock" / "calibration.json"


def _write_setup(folder: Path) -> Path:
    """A project copy, observed flow and ET, and a calibration YAML (as in the driver tests)."""
    project = Path(shutil.copytree(FIXTURE, folder / "TxtInOut"))
    with (project / "print.prt").open("a", encoding="utf-8") as prt:
        prt.write("lsunit_wb  n  n  n  n\naquifer  n  n  n  n\n")
    days = pd.date_range("2001-01-01", "2001-12-31", freq="D")
    flow = [10 * (1 + 0.5 * math.sin(d.dayofyear / 10)) for d in days]
    pd.DataFrame({"channel": 1, "date": days.strftime("%Y-%m-%d"), "flow": flow}).to_csv(
        folder / "flow.csv", index=False
    )
    months = pd.date_range("2001-01-01", periods=12, freq="MS").strftime("%Y-%m-%d")
    pd.DataFrame({"subbasin": 0, "date": months, "et_mm": 25.0}).to_csv(
        folder / "et.csv", index=False
    )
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
                "nse_min": -10,
            },
        ],
        "validation": {"first_year": 2000, "last_year": 2001, "warmup_years": 1},
    }
    path = folder / "calibration.yaml"
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    return path


@pytest.fixture(scope="module")
def finished(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    """The YAML and the folder of a calibration that ran to the end (fake SWAT+)."""
    yaml_path = _write_setup(tmp_path_factory.mktemp("calibration"))
    outcome = run_calibration(load_config(yaml_path))
    return yaml_path, outcome.root


@pytest.fixture
def copy(finished: tuple[Path, Path], tmp_path: Path) -> Path:
    """A copy of the finished calibration folder, to cut back to an earlier state."""
    return Path(shutil.copytree(finished[1], tmp_path / finished[1].name))


def _sensitivity(view: CalibrationViewVM, index: int) -> SensitivityBlockVM:
    block = view.blocks[index]
    assert isinstance(block, SensitivityBlockVM)
    return block


def _calibration(view: CalibrationViewVM, index: int) -> CalibrationBlockVM:
    block = view.blocks[index]
    assert isinstance(block, CalibrationBlockVM)
    return block


def test_a_calibration_not_started_shows_the_plan(tmp_path: Path) -> None:
    config = load_config(_write_setup(tmp_path))
    view = calibration_view(config, tmp_path / "runs" / "test_v1")

    assert [(b.id, b.kind, b.scale, b.status) for b in view.blocks] == [
        ("iteration1/morris", "sensitivity", "annual", "waiting"),
        ("iteration1/runs", "calibration", "annual", "waiting"),
        ("iteration2/runs", "calibration", "monthly", "waiting"),  # reuses the Morris classes
    ]
    first = _sensitivity(view, 0)
    assert [(p.key, p.min, p.max, p.range_from, p.active) for p in first.parameters] == [
        ("cn2", -20, 20, "initial", True),
        ("esco", 0.1, 0.9, "initial", True),
    ]
    assert first.settings.trajectories == 2
    assert all(p.mu_star is None and p.group is None for p in first.parameters)
    later = _calibration(view, 2)
    assert later.settings.nse_min == -10
    assert [(p.min, p.max, p.range_from) for p in later.parameters] == [
        (-20, 20, "previous"),  # the ranges iteration 1 will narrow, until it does
        (0.1, 0.9, "previous"),
    ]
    assert later.accepted is None and later.best is None and later.progress is None
    assert view.validation is not None and view.validation.status == "waiting"
    assert (view.folder, view.workers, view.sampling) == ("test_v1", 2, "lhs")
    assert view.gauges.rc == ("1",) and view.gauges.fit == ("1",)


def test_a_finished_calibration_shows_its_results(finished: tuple[Path, Path]) -> None:
    root = finished[1]
    view = calibration_view(read_stored_config(root), root, channel_names={1: "cha01"})

    assert [b.status for b in view.blocks] == ["finished"] * 3
    morris = _sensitivity(view, 0)
    assert morris.progress is not None
    assert (morris.progress.total, morris.progress.ok, morris.progress.finished) == (6, 6, True)
    classes = pd.read_csv(root / "iteration1" / "morris" / "classes.csv").set_index("parameter")
    for p in morris.parameters:
        assert p.mu_star == pytest.approx(classes.at[p.key, "mu_star"])
        assert p.group == classes.at[p.key, "group"]

    first = _calibration(view, 1)
    scores = pd.read_csv(root / "iteration1" / "runs" / "scores.csv")
    accepted = scores[scores["accepted"]]
    assert first.accepted == len(accepted)
    assert first.best is not None
    assert first.best.e_agg == pytest.approx(accepted["e_agg"].min())
    assert first.best.nse is None  # annual step: no NSE or KGE
    ranges = pd.read_csv(root / "iteration1" / "runs" / "ranges.csv").set_index("parameter")
    narrowed = {p.key: (p.new_min, p.new_max) for p in first.parameters}
    assert narrowed == {k: (ranges.at[k, "new_min"], ranges.at[k, "new_max"]) for k in narrowed}

    second = _calibration(view, 2)
    assert {p.key: (p.min, p.max) for p in second.parameters} == narrowed
    assert all(p.range_from == "previous" for p in second.parameters)
    assert second.best is not None and second.best.nse is not None

    assert view.validation is not None
    assert view.validation.status == "finished"
    assert view.validation.runs == second.accepted
    assert view.gauges.bfi == ("cha01",)
    assert view.root == root.as_posix()


def test_a_step_without_scores_is_running_then_stopped(copy: Path) -> None:
    (copy / "iteration2" / "runs" / "scores.csv").unlink()
    shutil.rmtree(copy / "validation")
    config = read_stored_config(copy)
    saved = (copy / "iteration2" / "runs" / "runs.sqlite").stat().st_mtime

    running = calibration_view(config, copy, now=saved + 60)
    assert [b.status for b in running.blocks] == ["finished", "finished", "running"]
    block = _calibration(running, 2)
    assert block.progress is not None and not block.progress.finished
    assert block.accepted is None and all(p.new_min is None for p in block.parameters)
    assert running.validation is not None and running.validation.status == "waiting"

    # no run saved for 20 minutes, with runs that take a fraction of a second
    stopped = calibration_view(config, copy, now=saved + 20 * 60)
    assert stopped.blocks[2].status == "stopped"


def test_auto_drop_and_drop_switch_parameters_off(copy: Path) -> None:
    config = read_stored_config(copy)
    classes = pd.read_csv(copy / "iteration1" / "morris" / "classes.csv")
    weakest = classes.sort_values("mu_star")["parameter"].iloc[0]
    first, second = config.iterations
    config = config.model_copy(
        update={
            "iterations": (
                first.model_copy(update={"auto_drop_threshold": float(classes["mu_star"].min())}),
                second.model_copy(update={"drop": (weakest,)}),
            )
        }
    )
    view = calibration_view(config, copy)
    assert {p.key for p in _sensitivity(view, 0).parameters} == {"cn2", "esco"}
    assert weakest not in {p.key for p in _calibration(view, 1).parameters}


def test_find_calibration(finished: tuple[Path, Path], tmp_path: Path) -> None:
    yaml_path, root = finished
    by_folder = find_calibration(tmp_path, root)
    assert by_folder is not None and by_folder[1] == root
    by_yaml = find_calibration(tmp_path, yaml_path)
    assert by_yaml is not None and by_yaml[1] == root  # the folder started with this YAML
    latest = find_calibration(yaml_path.parent / "TxtInOut")
    assert latest is not None and latest[1] == root
    assert find_calibration(tmp_path) is None
    with pytest.raises(FileNotFoundError, match=r"calibration\.json"):
        find_calibration(tmp_path, tmp_path)


def test_the_endpoint_serves_the_view(finished: tuple[Path, Path]) -> None:
    yaml_path, root = finished
    project = yaml_path.parent / "TxtInOut"
    res = TestClient(server.create_app(project)).get("/api/calibration")
    assert res.status_code == 200
    body: dict[str, Any] = res.json()
    assert body["folder"] == root.name
    assert [b["status"] for b in body["blocks"]] == ["finished"] * 3
    assert {"muStar", "newMin", "rangeFrom"} <= set(body["blocks"][0]["parameters"][0])
    names = {c.id: c.name for c in TxtInOutProject.read(project).topology.graph().channels.values()}
    assert body["gauges"]["rc"] == [names[1]]  # named from the served project
    CalibrationViewVM.model_validate(body)


def test_the_endpoint_without_a_calibration_says_how_to_start_one() -> None:
    res = TestClient(server.create_app(FIXTURE)).get("/api/calibration")
    assert res.status_code == 501
    assert "--calibration" in res.json()["detail"]


def test_a_bad_calibration_path_stops_the_server(tmp_path: Path) -> None:
    with pytest.raises(server.ProjectLoadError, match="calibration"):
        server.create_app(FIXTURE, calibration=tmp_path)


def test_the_ui_mock_follows_the_wire_contract() -> None:
    """The Calibration screen's example data must parse as what the server sends."""
    view = CalibrationViewVM.model_validate(json.loads(MOCK.read_text(encoding="utf-8")))
    assert len(view.blocks) == 6
