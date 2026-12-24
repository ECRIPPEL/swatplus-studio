"""End-to-end tests of :func:`swatplus_studio.calibration.sensitivity.run_sensitivity` with a fake SWAT+."""

from __future__ import annotations

import math
import shutil
import sys
from pathlib import Path

import pandas as pd
import pytest

from swatplus_studio.calibration.morris import HIGH, HIGH_INTERACTION, LOW
from swatplus_studio.calibration.sensitivity import (
    CONFIG_NAME,
    MORRIS_FILE,
    SensitivityConfig,
    finished,
    responses,
    run_sensitivity,
    sensitivity_root,
    versions,
)
from swatplus_studio.runner.keep import KeptOutput
from swatplus_studio.runner.sampling import ParameterRange
from swatplus_studio.runner.store import STORE_NAME, RunStore

FIXTURE = Path(__file__).parents[1] / "fixtures" / "txtinout_minimal"
FAKE = Path(__file__).with_name("fake_swatplus_cal.py")


def _config(tmp_path: Path, **changes: object) -> SensitivityConfig:
    project = tmp_path / "TxtInOut"
    if not project.exists():
        shutil.copytree(FIXTURE, project)
        days = pd.date_range("2001-01-01", "2001-12-31", freq="D")
        flow = [10 * (1 + 0.5 * math.sin(d.dayofyear / 10)) for d in days]
        pd.DataFrame({"channel": 1, "date": days.strftime("%Y-%m-%d"), "flow": flow}).to_csv(
            tmp_path / "flow.csv", index=False
        )
    values: dict[str, object] = {
        "project": project,
        "executable": (sys.executable, str(FAKE)),
        "parameters": (
            ParameterRange(name="cn2", change="pctchg", min=-20, max=20),
            ParameterRange(name="esco", change="absval", min=0.1, max=0.9),
            ParameterRange(name="alpha", change="absval", min=0.01, max=0.9, label="alpha_bf"),
        ),
        "trajectories": 3,
        "gauges": (1,),
        "observed_flow": tmp_path / "flow.csv",
        "workers": 2,
    }
    return SensitivityConfig.model_validate(values | changes)


@pytest.fixture(scope="module")
def analysis(tmp_path_factory: pytest.TempPathFactory) -> tuple[SensitivityConfig, Path]:
    tmp_path = tmp_path_factory.mktemp("sensitivity")
    config = _config(tmp_path)
    result = run_sensitivity(config)
    return config, result.root


def test_writes_the_tables_and_finds_what_moves_each_response(
    analysis: tuple[SensitivityConfig, Path],
) -> None:
    config, root = analysis
    assert root.name == "v1"
    assert finished(root)
    for name in ("parameters.csv", "design.csv", "runs.csv", "effects.csv", CONFIG_NAME):
        assert (root / name).is_file(), name
    runs = pd.read_csv(root / "runs.csv")
    assert len(runs) == config.runs == 3 * 4
    assert (runs["status"] == "ok").all()
    assert {"trajectory", "step", "cn2", "esco", "alpha_bf", "basin.wateryld"} <= set(runs.columns)
    morris = pd.read_csv(root / MORRIS_FILE)
    assert set(morris["group"]) <= {HIGH_INTERACTION, HIGH, LOW}

    def mu(response: str, parameter: str) -> float:
        row = morris[(morris["response"] == response) & (morris["parameter"] == parameter)]
        return float(row["mu_star"].iloc[0])

    # water yield is 430 (1 + cn2 / 100): only cn2 moves it, by 430 * 0.4 over its whole range
    assert mu("basin.wateryld", "cn2") == pytest.approx(430 * 0.4, rel=1e-3)
    assert mu("basin.wateryld", "esco") == pytest.approx(0, abs=1e-6)
    # ET is 400 + 500 esco; the flow at channel 1 follows cn2 only
    assert mu("basin.et", "esco") == pytest.approx(500 * 0.8, rel=1e-3)
    assert mu("cha001.q_mean", "cn2") > 0
    assert mu("cha001.nse_daily", "cn2") > 0
    assert mu("cha001.q_mean", "alpha_bf") == pytest.approx(0, abs=1e-9)


def test_runs_again_in_the_same_folder_until_something_changes(
    analysis: tuple[SensitivityConfig, Path],
) -> None:
    config, root = analysis
    assert sensitivity_root(config) == root
    assert sensitivity_root(config.model_copy(update={"workers": 1})) == root  # same analysis
    other = config.model_copy(update={"trajectories": 4})
    assert sensitivity_root(other) == root.with_name("v2")
    assert versions(config.project) == [root]


def test_responses_leave_out_the_fit_without_observed_flow(tmp_path: Path) -> None:
    config = _config(tmp_path, gauges=(1, 2), observed_flow=None)
    found = [r.id for r in responses(config, observed=[1])]
    assert "cha001.nse_daily" in found
    assert "cha002.q_mean" in found
    assert "cha002.nse_daily" not in found
    assert found[0] == "basin.wateryld"


def test_without_gauges_it_reads_the_basin_only(tmp_path: Path) -> None:
    config = _config(tmp_path, gauges=(), observed_flow=None, trajectories=2)
    root = run_sensitivity(config).root
    morris = pd.read_csv(root / MORRIS_FILE)
    terms = ("wateryld", "et", "surq_gen", "latq", "perc")
    assert set(morris["response"]) == {f"basin.{t}" for t in terms}


def test_every_run_keeps_the_outputs_the_keep_column_chose(tmp_path: Path) -> None:
    kept = KeptOutput(name="basin_wb", steps=("avann",), variables=("wateryld", "et"))
    config = _config(tmp_path, gauges=(), observed_flow=None, trajectories=2, keep=(kept,))
    root = run_sensitivity(config).root
    table = RunStore(root / STORE_NAME).load("basin_wb_aa")
    assert list(table.columns) == ["name", "wateryld", "et", "run_id"]
    assert sorted(table["run_id"]) == list(range(1, config.runs + 1)), "one row a run"
    assert table["wateryld"].nunique() > 1, "each run's own values"


def test_refuses_repeated_keys(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="distinct"):
        _config(
            tmp_path,
            parameters=(
                ParameterRange(name="cn2", change="pctchg", min=-20, max=20),
                ParameterRange(name="cn2", change="pctchg", min=-10, max=10),
            ),
        )
