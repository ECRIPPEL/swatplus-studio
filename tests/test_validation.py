"""Tests for the validation of a model (``swatplus_studio.validation``) and its routes' helpers."""

from __future__ import annotations

import json
import shutil
import sys
import time
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from swatplus_studio.api import validation_job
from swatplus_studio.api.validation_routes import overlap_text, propose
from swatplus_studio.calibration.config import load_config
from swatplus_studio.calibration.postprocess import postprocess, read_band, read_models
from swatplus_studio.metrics.balance import balance
from swatplus_studio.metrics.model_balance import ModelBalanceUnavailableError, model_balance
from swatplus_studio.parser.txtinout import TxtInOutProject
from swatplus_studio.runner.engine import BatchCancelledError
from swatplus_studio.runner.keep import KeptOutput
from swatplus_studio.runner.project_run import PrintObject, read_run_setup
from swatplus_studio.validation import (
    BALANCE_KEPT,
    VALIDATED_PREFIX,
    ValidationPeriod,
    ValidationSpec,
    calibrated_sets,
    labelled,
    merged_kept,
    postprocess_validation,
    printed,
    run_validation,
    validation_label,
)
from tests.calibration.project import FAKE, write_setup

MINIMAL = Path(__file__).parent / "fixtures" / "txtinout_minimal"


def test_the_period_compares_after_its_warm_up() -> None:
    period = ValidationPeriod(start=date(2008, 1, 1), end=date(2019, 12, 31), warmup_years=2)
    assert period.compared_start == date(2010, 1, 1)
    assert period.window.start == date(2010, 1, 1) and period.window.end == date(2019, 12, 31)
    leap = ValidationPeriod(start=date(2008, 2, 29), end=date(2012, 12, 31), warmup_years=1)
    assert leap.compared_start == date(2009, 3, 1)
    with pytest.raises(ValueError, match="nothing to compare"):
        ValidationPeriod(start=date(2018, 1, 1), end=date(2019, 12, 31), warmup_years=2)
    with pytest.raises(ValueError, match="before it starts"):
        ValidationPeriod(start=date(2019, 1, 1), end=date(2018, 12, 31))


def test_the_period_proposed_is_after_the_model_else_before() -> None:
    window = (date(2000, 1, 1), date(2009, 12, 31))
    after = propose(window, (date(1990, 1, 1), date(2019, 12, 31)))
    assert after == {"start": "2008-01-01", "end": "2019-12-31", "warmupYears": 2}
    before = propose(window, (date(1990, 1, 1), date(2009, 12, 31)))
    assert before == {"start": "1990-01-01", "end": "1999-12-31", "warmupYears": 2}
    unknown = propose(window, None)
    assert unknown["start"] == "2008-01-01" and unknown["end"] == "2014-12-31"


def test_validation_years_may_not_overlap_the_model() -> None:
    model = {"id": "calibrated-v1", "window": {"start": "2000-01-01", "end": "2009-12-31"}}
    warm_up_on_it = ValidationPeriod(start=date(2008, 1, 1), end=date(2019, 12, 31), warmup_years=2)
    assert overlap_text(model, warm_up_on_it) is None  # only the warm-up falls on it
    before = ValidationPeriod(start=date(1990, 1, 1), end=date(1999, 12, 31), warmup_years=2)
    assert overlap_text(model, before) is None
    on_it = ValidationPeriod(start=date(2005, 1, 1), end=date(2019, 12, 31), warmup_years=2)
    assert overlap_text(model, on_it) == (
        "Validation can't overlap the calibration period (2000 to 2009). "
        "Choose years before or after it."
    )
    last = {"id": "last", "window": {"start": "2000-01-01", "end": "2009-12-31"}}
    assert "the last run's period" in (overlap_text(last, on_it) or "")


def test_the_runs_keep_the_balance_and_print_what_they_keep() -> None:
    own = KeptOutput(name="hru_wb", steps=("monthly",), variables=("precip",))
    kept = merged_kept([own, KeptOutput(name="channel_sd", steps=("daily",))])
    by_name = {k.name: k for k in kept}
    assert set(by_name) == {"hru_wb", "hru_nb", "hru_ls", "aquifer", "channel_sd"}
    assert by_name["hru_wb"].steps == ("monthly", "avann") and by_name["hru_wb"].variables is None
    off = dict.fromkeys(("daily", "monthly", "yearly", "avann"), False)
    rows = [PrintObject(name=n, **off) for n in ("basin_wb", "hru_wb", "hru_nb", "hru_ls")]
    on = {r.name: r for r in printed(rows, BALANCE_KEPT)}
    assert on["hru_wb"].avann and on["hru_nb"].avann and on["hru_ls"].avann
    assert not on["basin_wb"].avann and not on["hru_wb"].daily


def test_labels_name_the_validated_model() -> None:
    assert validation_label("calibrated-v1", 73) == "Validated model v1 (73 runs)"
    assert validation_label("last", 1) == "Validated last run (Run SWAT+)"
    assert (
        validation_label("calibrated-v2", 1, "1996\u20132013")
        == "Validated model v2, 1996\u20132013 (1 run)"
    )


def _meta(n: int, model: str, start: str, runs: int = 7) -> dict[str, object]:
    return {
        "id": f"validated-v{n}",
        "validation": f"v{n}",
        "model": model,
        "runs": runs,
        "period": {"start": start, "end": "2013-12-31", "warmup_years": 2},
    }


def test_labelled_shows_years_only_for_a_repeated_model() -> None:
    # the folder number (v2) is not the calibrated model's version (v1)
    one = labelled([_meta(1, "last", "1996-01-01", 1), _meta(2, "calibrated-v1", "1994-01-01")])
    assert [m["label"] for m in one] == [
        "Validated last run (Run SWAT+)",
        "Validated model v1 (7 runs)",
    ]
    two = labelled(
        [_meta(3, "calibrated-v1", "2000-01-01"), _meta(2, "calibrated-v1", "1994-01-01")]
    )
    assert [m["label"] for m in two] == [
        "Validated model v1, 2002\u20132013 (7 runs)",
        "Validated model v1, 1996\u20132013 (7 runs)",
    ]
    same = labelled([_meta(3, "last", "1996-01-01", 1), _meta(1, "last", "1996-01-01", 1)])
    assert [m["label"] for m in same] == [
        "Validated last run, 1998\u20132013 (Run SWAT+) (validation v3)",
        "Validated last run, 1998\u20132013 (Run SWAT+) (validation v1)",
    ]


def _spec(project: Path, **changes: object) -> ValidationSpec:
    base = read_run_setup(project)
    fields: dict[str, object] = {
        "model": "last",
        "model_label": "Last run (Run SWAT+)",
        "project": project,
        "executable": (sys.executable, str(FAKE)),
        "period": ValidationPeriod(start=date(2000, 1, 1), end=date(2001, 12, 31), warmup_years=1),
        "sets": ({},),
        "gauges": (1,),
        "outputs": base.outputs,
        "options": base.options,
        "kept": merged_kept(()),
        "workers": 2,
    }
    return ValidationSpec.model_validate(fields | changes)


def test_the_last_run_validated_shows_in_the_evaluation(tmp_path: Path) -> None:
    project = write_setup(tmp_path).parent / "TxtInOut"
    spec = _spec(project)
    root = tmp_path / "validation" / "v1"
    graph = TxtInOutProject.read(project).topology.graph()
    store = run_validation(spec, root, workers_dir=tmp_path / "workers", graph=graph)
    assert store.runs()["status"].tolist() == ["ok"]
    assert json.loads((root / "validation.json").read_text(encoding="utf-8"))["model"] == "last"
    cache = tmp_path / "cache"
    meta = postprocess_validation(
        spec, root, cache_dir=cache, channel_names={1: "cha01"}, workers_dir=tmp_path / "workers"
    )
    assert meta["id"] == "validated-v1" and meta["accepted"] is None
    assert meta["label"] == "Validated last run (Run SWAT+)"
    assert not (tmp_path / "workers").exists()
    [listed] = read_models(cache, VALIDATED_PREFIX)
    assert listed["id"] == "validated-v1"
    band = read_band(cache, "validated-v1", "daily")
    assert band is not None and band["date"].min() == pd.Timestamp(
        "2001-01-01"
    )  # after the warm-up
    assert set(band["name"]) == {"cha01"}


def test_a_calibrated_model_runs_its_accepted_sets(
    finished_calibration: tuple[Path, Path], tmp_path: Path
) -> None:
    yaml_path, done = finished_calibration
    root = Path(shutil.copytree(done, tmp_path / done.name))
    config = load_config(yaml_path)
    cache = tmp_path / "cache"
    model = postprocess(config, root, cache_dir=cache, channel_names={1: "cha01"})
    [meta] = read_models(cache)
    parameters, sets = calibrated_sets(meta)
    assert {p.key for p in parameters} <= {"cn2", "esco"} and len(sets) == model.accepted
    project = Path(config.project)
    spec = _spec(
        project,
        model=model.id,
        model_label=model.label,
        parameters=parameters,
        sets=sets,
    )
    vroot = tmp_path / "validation" / "v3"
    graph = TxtInOutProject.read(project).topology.graph()
    store = run_validation(spec, vroot, workers_dir=tmp_path / "workers", graph=graph)
    assert (store.runs()["status"] == "ok").sum() == len(sets)
    meta = postprocess_validation(spec, vroot, cache_dir=cache, channel_names={1: "cha01"})
    assert meta["accepted"] == len(sets)
    assert (
        meta["label"]
        == f"Validated model {model.id.removeprefix('calibrated-')} ({len(sets)} runs)"
    )


def test_a_set_must_give_the_model_parameters(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="does not give the model's parameters"):
        _spec(MINIMAL, sets=({"cn2": 1.0},))


def _kept_table(frame: pd.DataFrame, names: dict[int, str], factor: float) -> pd.DataFrame:
    """An output table as the runs keep it: the object's name and its variables (times ``factor``)."""
    values = frame.drop(
        columns=[c for c in ("unit", "gis_id", "name", "jday", "mon", "day", "yr") if c in frame]
    )
    numeric = values.select_dtypes("number") * factor
    return pd.concat([frame["unit"].map(names).rename("name"), numeric], axis=1)


def test_a_model_balance_is_the_mean_of_its_runs(tmp_path: Path) -> None:
    project = TxtInOutProject.read(MINIMAL)
    assert project.hru_con is not None and project.outputs.hru_wb_aa is not None
    names = {row.id: row.name for row in project.hru_con.rows}
    cache = tmp_path / "cache"
    cache.mkdir()
    for stem in ("hru_wb_aa", "hru_nb_aa", "hru_ls_aa"):
        frame = getattr(project.outputs, stem)
        if frame is not None:
            _kept_table(frame, names, 2.0).to_parquet(cache / f"{stem}.calibrated-v1.parquet")
    last = balance(project, "hru", "hru00001")
    doubled = model_balance(
        project, cache, "calibrated-v1", "Calibrated model v1", 3, "hru", "hru00001"
    )
    assert doubled.water["precip"] == pytest.approx(2 * last.water["precip"])
    assert doubled.notes[0].startswith("Calibrated model v1: the mean of its 3 runs")
    assert all(v is None for v in doubled.carbon.values())


def test_a_model_with_the_basin_kept_only_has_the_basin(tmp_path: Path) -> None:
    project = TxtInOutProject.read(MINIMAL)
    basin = project.outputs.basin_wb_aa
    assert basin is not None
    cache = tmp_path / "cache"
    cache.mkdir()
    kept = basin.select_dtypes("number").drop(
        columns=["unit", "gis_id", "jday", "mon", "day", "yr"], errors="ignore"
    )
    kept.insert(0, "name", "basin")
    kept.to_parquet(cache / "basin_wb_aa.validated-v1.parquet")
    result = model_balance(
        project, cache, "validated-v1", "Validated model v1", 4, "basin", "basin"
    )
    assert result.water["precip"] == pytest.approx(float(basin["precip"].iloc[0]))
    assert result.aquifer is None or all(v is None for v in result.aquifer.values())
    with pytest.raises(ModelBalanceUnavailableError, match="basin's balance only"):
        model_balance(project, cache, "validated-v1", "Validated model v1", 4, "hru", "hru00001")
    with pytest.raises(ModelBalanceUnavailableError, match="no average annual water balance"):
        model_balance(project, cache, "calibrated-v9", "Calibrated model v9", 4, "basin", "basin")


def test_the_job_says_what_it_validates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # the screen shows the job's model and period when it opens again
    def cancelled(*_: object, **__: object) -> None:
        raise BatchCancelledError

    monkeypatch.setattr(validation_job, "run_validation", cancelled)
    spec = _spec(MINIMAL)
    job = validation_job.ValidationJob()
    assert job.start(
        spec, tmp_path / "v1", workers_dir=tmp_path / "w", graph=None, after=lambda: ""
    )
    for _ in range(100):
        if not job.running():
            break
        time.sleep(0.05)
    status = job.status().model_dump(by_alias=True)
    assert status["state"] == "stopped" and status["model"] == spec.model
    assert status["period"] == {
        "start": spec.period.start.isoformat(),
        "end": spec.period.end.isoformat(),
        "warmupYears": spec.period.warmup_years,
    }
