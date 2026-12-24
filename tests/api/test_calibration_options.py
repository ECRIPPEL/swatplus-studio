"""Tests for the advanced calibration options (``swatplus_studio.api.calibration_options``)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

import swatplus_studio.api.server as server
from swatplus_studio.api.calibration_options import (
    CalibrationOptions,
    options_file,
    read_options,
    standard_values,
    write_options,
)
from swatplus_studio.calibration import morris
from swatplus_studio.calibration.config import IterationConfig, MorrisSettings

FIXTURE = Path(__file__).parents[1] / "fixtures" / "txtinout_minimal"


@pytest.fixture
def project(tmp_path: Path) -> Path:
    return Path(shutil.copytree(FIXTURE, tmp_path / "TxtInOut"))


def test_the_standard_values_are_those_of_the_calibration_code() -> None:
    standard = standard_values()
    assert standard.runs == IterationConfig(name="i").runs == 250
    assert standard.sampling == "lhs"
    assert (standard.trajectories, standard.delta) == (15, MorrisSettings().delta)
    narrowing = standard.narrowing
    assert (narrowing.high_interaction.low, narrowing.high_interaction.high) == (5, 95)
    assert (narrowing.high.low, narrowing.high.high) == (10, 90)
    assert (narrowing.low.low, narrowing.low.high) == (25, 75)
    assert narrowing.not_screened.low / 100 == morris.QUANTILES[morris.NOT_SCREENED][0]
    tolerances = standard.tolerances
    assert (tolerances.rc, tolerances.bfi, tolerances.et) == (20, 20, 20)
    assert tolerances.rc == IterationConfig(name="i").rc_tolerance_pct
    assert (standard.fit.monthly.nse, standard.fit.monthly.kge) == (0.7, 0.7)
    assert (standard.fit.daily.nse, standard.fit.daily.kge) == (0.5, 0.5)


def test_a_project_starts_on_the_standard_method_and_keeps_its_own_values(project: Path) -> None:
    assert read_options(project) == CalibrationOptions()
    own = standard_values().model_copy(update={"runs": 500, "sampling": "random"})
    write_options(project, CalibrationOptions(standard=False, values=own))
    assert options_file(project).parent.name == "settings"
    saved = read_options(project)
    assert saved.effective.runs == 500 and saved.effective.sampling == "random"
    # back on the standard method: the standard values are used, the own ones are kept
    write_options(project, saved.model_copy(update={"standard": True}))
    again = read_options(project)
    assert again.effective == standard_values() and again.values.runs == 500
    options_file(project).write_text("not json")
    assert read_options(project) == CalibrationOptions()


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"runs": 1}, "greater than or equal to 2"),
        ({"trajectories": 1}, "greater than or equal to 2"),
        ({"delta": 1}, "less than 1"),
        ({"sampling": "sobol"}, "'lhs' or 'random'"),
        ({"tolerances": {"rc": 0, "bfi": 20, "et": 20}}, "greater than 0"),
        (
            {"fit": {"monthly": {"nse": 1.2, "kge": 0.7}, "daily": {"nse": 0.5, "kge": 0.5}}},
            "less than or equal to 1",
        ),
    ],
)
def test_values_out_of_range_are_refused(change: dict[str, object], message: str) -> None:
    values = standard_values().model_dump() | change
    with pytest.raises(ValidationError, match=message):
        CalibrationOptions.model_validate({"standard": False, "values": values})


def test_options_saved_before_the_acceptance_limits_still_load(project: Path) -> None:
    old = CalibrationOptions(standard=False, values=standard_values()).model_dump(by_alias=True)
    old["values"]["runs"] = 300
    del old["values"]["tolerances"], old["values"]["fit"]
    options_file(project).parent.mkdir(parents=True, exist_ok=True)
    options_file(project).write_text(json.dumps(old))
    loaded = read_options(project)
    assert loaded.values.runs == 300  # the user's values are not lost
    assert loaded.values.tolerances == standard_values().tolerances
    assert loaded.values.fit == standard_values().fit


def test_a_quantile_interval_must_be_ordered() -> None:
    values = standard_values().model_dump()
    values["narrowing"]["low"] = {"low": 80, "high": 20}
    with pytest.raises(ValidationError, match="must be below the upper one"):
        CalibrationOptions.model_validate({"standard": False, "values": values})


def test_the_options_through_the_api(project: Path) -> None:
    client = TestClient(server.create_app(project))
    first = client.get("/api/calibration/options").json()
    assert first["standard"] is True and first["values"] == first["defaults"]
    assert first["defaults"]["narrowing"]["highInteraction"] == {"low": 5.0, "high": 95.0}
    assert first["defaults"]["tolerances"] == {"rc": 20.0, "bfi": 20.0, "et": 20.0}
    assert first["defaults"]["fit"]["daily"] == {"nse": 0.5, "kge": 0.5}
    values = first["defaults"] | {"runs": 400, "trajectories": 20}
    saved = client.post("/api/calibration/options", json={"standard": False, "values": values})
    assert saved.status_code == 200, saved.text
    assert client.get("/api/calibration/options").json()["values"]["runs"] == 400
    assert client.get("/api/calibration/options").json()["defaults"]["runs"] == 250
    bad = client.post(
        "/api/calibration/options", json={"standard": False, "values": values | {"delta": 2}}
    )
    assert bad.status_code == 422
    assert client.get("/api/calibration/options").json()["values"]["delta"] == 0.2
