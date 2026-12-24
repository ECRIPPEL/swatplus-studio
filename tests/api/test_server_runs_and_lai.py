"""Tests for ``/api/calibration/runs``, ``/api/calibration/hydrograph`` and ``/api/lai``."""

from __future__ import annotations

import json
import shutil
from datetime import date
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

import swatplus_studio.api.server as server
from swatplus_studio.api.calibration_runs import (
    BlockNotReady,
    calibration_hydrograph,
    calibration_runs,
)
from swatplus_studio.api.models import CalibrationHydrographVM, CalibrationRunsVM, LaiCurvesVM
from swatplus_studio.calibration.results import read_stored_config
from tests.diagnostics.test_rule_lu_lai_curve import _forest, _month_ends, _write

FIXTURE = Path(__file__).parents[1] / "fixtures" / "txtinout_minimal"
MOCKS = Path(__file__).parents[2] / "ui" / "src" / "mock"


def test_the_runs_of_a_finished_block(finished_calibration: tuple[Path, Path]) -> None:
    root = finished_calibration[1]
    config = read_stored_config(root)
    view = calibration_runs(config, root, "iteration1/runs")
    scores = pd.read_csv(root / "iteration1" / "runs" / "scores.csv")
    assert [p.key for p in view.parameters] == ["cn2", "esco"]
    assert len(view.runs) == len(scores)
    assert sum(r.accepted for r in view.runs) == int(scores["accepted"].sum())
    first = view.runs[0]
    assert set(first.values) == {"cn2", "esco"}
    assert first.e_agg == pytest.approx(float(scores.loc[0, "e_agg"]))
    morris = calibration_runs(config, root, "iteration1/morris")
    assert len(morris.runs) == 6


def test_an_unfinished_or_unknown_block_has_no_runs(
    finished_calibration: tuple[Path, Path], tmp_path: Path
) -> None:
    root = Path(shutil.copytree(finished_calibration[1], tmp_path / "copy"))
    (root / "iteration2" / "runs" / "scores.csv").unlink()
    config = read_stored_config(root)
    with pytest.raises(BlockNotReady, match="has not finished"):
        calibration_runs(config, root, "iteration2/runs")
    with pytest.raises(BlockNotReady, match="no block"):
        calibration_runs(config, root, "iteration9/runs")


def test_the_accepted_runs_hydrograph(finished_calibration: tuple[Path, Path]) -> None:
    root = finished_calibration[1]
    config = read_stored_config(root)
    view = calibration_hydrograph(config, root, "iteration1/runs")
    scores = pd.read_csv(root / "iteration1" / "runs" / "scores.csv")
    accepted = scores[scores["accepted"]]
    assert view.gauge == 1 and view.step == "monthly"  # an annual block shows monthly means
    assert view.accepted == len(accepted)
    assert view.best_run == int(accepted.loc[accepted["e_agg"].idxmin(), "run_id"])
    assert len(view.points) == 12  # 2001, the calibration window
    assert all(p.low <= p.best <= p.high for p in view.points if p.best is not None)
    assert all(p.observed is not None for p in view.points)


def test_the_calibration_routes(finished_calibration: tuple[Path, Path]) -> None:
    yaml_path, root = finished_calibration
    client = TestClient(server.create_app(yaml_path.parent / "TxtInOut", calibration=root))
    runs = client.get("/api/calibration/runs", params={"block": "iteration2/runs"})
    assert runs.status_code == 200
    CalibrationRunsVM.model_validate(runs.json())
    hydro = client.get("/api/calibration/hydrograph", params={"block": "iteration1/runs"})
    assert hydro.status_code == 200
    assert hydro.json()["gaugeName"]  # named from the served project
    missing = client.get("/api/calibration/runs", params={"block": "nope"})
    assert missing.status_code == 404


def test_lai_route_with_and_without_hru_pw(tmp_path: Path) -> None:
    project = Path(shutil.copytree(FIXTURE, tmp_path / "TxtInOut"))
    res = TestClient(server.create_app(project)).get("/api/lai")
    assert res.status_code == 501
    assert "hru_pw monthly flag" in res.json()["detail"]
    _write(project, "hru_pw_mon.txt", _month_ends((2001, 2002)), _forest)
    body = TestClient(server.create_app(project)).get("/api/lai").json()
    view = LaiCurvesVM.model_validate(body)
    corn = next(lu for lu in view.land_uses if lu.name == "corn")
    assert (view.first_year, view.last_year) == (2001, 2002)
    assert corn.seasonal[0] == pytest.approx(0.75)
    assert len(corn.monthly) == 24
    assert corn.monthly[0].date == date(2001, 1, 31).isoformat()


@pytest.mark.parametrize(
    ("file", "model"),
    [
        ("calibration_runs.json", CalibrationRunsVM),
        ("calibration_hydrograph.json", CalibrationHydrographVM),
    ],
)
def test_the_calibration_mocks_follow_the_wire_contract(file: str, model: type) -> None:
    data = json.loads((MOCKS / file).read_text(encoding="utf-8"))
    for value in data.values():
        model.model_validate(value)


def test_the_lai_mock_follows_the_wire_contract() -> None:
    LaiCurvesVM.model_validate(json.loads((MOCKS / "lai.json").read_text(encoding="utf-8")))
