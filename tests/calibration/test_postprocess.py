"""Tests for the post-processing of a finished calibration (``swatplus_studio.calibration.postprocess``)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pandas as pd
import pytest

from swatplus_studio.calibration.config import load_config
from swatplus_studio.calibration.postprocess import (
    _mean_of_runs,
    model_label,
    postprocess,
    read_band,
    read_models,
)


def test_the_calibrated_model_and_the_final_ranges(
    finished_calibration: tuple[Path, Path], tmp_path: Path
) -> None:
    yaml_path, done = finished_calibration
    root = Path(shutil.copytree(done, tmp_path / done.name))
    config = load_config(yaml_path)
    cache = tmp_path / "cache"
    workers = tmp_path / "workers"
    (workers / "w01").mkdir(parents=True)
    model = postprocess(
        config, root, cache_dir=cache, channel_names={1: "cha01"}, workers_dir=workers
    )

    scores = pd.read_csv(root / "iteration2" / "runs" / "scores.csv")
    accepted = scores[scores["accepted"].astype(bool)]
    assert model.accepted == len(accepted) > 0
    assert model.label == f"Calibrated model {root.name} ({len(accepted)} accepted runs)"
    assert model_label(root, 1).endswith("(1 accepted run)")
    assert not workers.exists(), "the worker copies go"

    ranges = pd.read_csv(root / "final_ranges.csv")
    assert list(ranges.columns) == [
        "parameter",
        "change",
        "initial_min",
        "initial_max",
        "final_min",
        "final_max",
    ]
    cn2 = ranges.set_index("parameter").loc["cn2"]
    assert (cn2["change"], cn2["initial_min"], cn2["initial_max"]) == ("pctchg", -20, 20)
    assert cn2["final_min"] == pytest.approx(accepted["cn2"].min(), abs=1e-5)
    assert cn2["final_max"] == pytest.approx(accepted["cn2"].max(), abs=1e-5)

    daily = read_band(cache, model.id, "daily")
    assert daily is not None
    assert list(daily.columns) == [
        "date",
        "unit",
        "name",
        "flo_out",
        "flo_out_p025",
        "flo_out_p975",
    ]
    assert set(daily["name"]) == {"cha01"} and set(daily["unit"]) == {1}
    assert (daily["flo_out_p025"] <= daily["flo_out"] + 1e-9).all()
    assert (daily["flo_out"] <= daily["flo_out_p975"] + 1e-9).all()
    assert daily["date"].min() >= pd.Timestamp("2001-01-01"), "the calibration's window"
    monthly = read_band(cache, model.id, "monthly")
    assert monthly is not None and len(monthly) <= 12

    (meta,) = read_models(cache)
    assert (meta["id"], meta["label"], meta["band"]) == (model.id, model.label, [2.5, 97.5])
    again = postprocess(config, root, cache_dir=cache, channel_names={1: "cha01"})
    assert again.id == model.id and len(read_models(cache)) == 1, "a second run replaces the first"


def test_a_calibration_whose_last_block_did_not_finish_is_refused(
    finished_calibration: tuple[Path, Path], tmp_path: Path
) -> None:
    yaml_path, done = finished_calibration
    root = Path(shutil.copytree(done, tmp_path / done.name))
    (root / "iteration2" / "runs" / "scores.csv").unlink()
    with pytest.raises(ValueError, match="has not finished"):
        postprocess(load_config(yaml_path), root, cache_dir=tmp_path / "cache", channel_names={})


def test_a_kept_table_is_averaged_over_the_accepted_runs() -> None:
    table = pd.DataFrame(
        {
            "date": ["2001-01", "2001-01", "2001-01", "2001-01"],
            "name": ["hru1", "hru2", "hru1", "hru2"],
            "lai": [1.0, 3.0, 2.0, 5.0],
            "run_id": [1, 1, 2, 2],
        }
    )
    mean = _mean_of_runs(table)
    assert mean.to_dict(orient="list") == {
        "date": ["2001-01", "2001-01"],
        "name": ["hru1", "hru2"],
        "lai": [1.5, 4.0],
    }
