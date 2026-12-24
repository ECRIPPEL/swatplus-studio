"""Tests for :mod:`swatplus_studio.calibration.morris`.

``test_matches_hmscal_outputs`` compares the port with the outputs of
HMSCal runs (R) when ``SWATPLUS_STUDIO_HMSCAL_RESULTS`` names a folder of
``GSA<n>_v1`` / ``CAL<n>_v1`` result folders; it is skipped otherwise.
"""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from swatplus_studio.calibration.morris import (
    HIGH,
    HIGH_INTERACTION,
    LOW,
    NOT_SCREENED,
    auto_drop,
    classify,
    elementary_effects,
    lhoat_trajectories,
    morris_indices,
    narrow_ranges,
    narrowed,
    scale,
)
from swatplus_studio.runner import ParameterRange, step_rng

KEYS = ["a", "b", "c"]


def test_trajectories_move_one_parameter_per_step() -> None:
    design = lhoat_trajectories(KEYS, 4, delta=0.2, rng=step_rng(123, "morris1"))
    assert len(design) == 4 * (len(KEYS) + 1)
    assert list(design["step"][:4]) == [0, 1, 2, 3]
    values = design[KEYS].to_numpy()
    assert ((values >= 0) & (values <= 1)).all()
    for t in range(4):
        rows = values[t * 4 : t * 4 + 4]
        for j in range(3):
            moved = np.flatnonzero(~np.isclose(rows[j + 1], rows[j]))
            assert list(moved) == [j]
            expected = 0.2 if rows[j, j] <= 0.8 else -0.2
            assert rows[j + 1, j] - rows[j, j] == pytest.approx(expected)
    again = lhoat_trajectories(KEYS, 4, delta=0.2, rng=step_rng(123, "morris1"))
    pd.testing.assert_frame_equal(design, again)


def test_scale_maps_the_unit_design_to_the_ranges() -> None:
    ranges = [
        ParameterRange(name="cn2", change="pctchg", min=-25, max=25, label="a"),
        ParameterRange(name="esco", change="absval", min=0.0, max=1.0, label="b"),
        ParameterRange(name="alpha", change="absval", min=0.0, max=0.5, label="c"),
    ]
    design = pd.DataFrame(
        {"a": [0.0, 1.0], "b": [0.5, 0.5], "c": [0.2, 0.2], "trajectory": 1, "step": [0, 1]}
    )
    assert scale(design, ranges) == [
        {"a": -25.0, "b": 0.5, "c": 0.1},
        {"a": 25.0, "b": 0.5, "c": 0.1},
    ]


def test_effects_of_a_linear_model() -> None:
    design = lhoat_trajectories(KEYS, 5, rng=step_rng(1, "s"))
    metrics = pd.DataFrame({"y": 2.0 * design["a"] + 0.5 * design["b"]})
    effects = elementary_effects(design, metrics, KEYS)
    assert len(effects) == 5 * 3
    indices = morris_indices(effects).set_index("parameter")
    assert indices.loc["a", "mu_star"] == pytest.approx(2.0)
    assert indices.loc["b", "mu_star"] == pytest.approx(0.5)
    assert indices.loc["c", "mu_star"] == pytest.approx(0.0)
    assert indices.loc["a", "sigma"] == pytest.approx(0.0, abs=1e-12)
    assert list(indices.index) == ["a", "b", "c"]


def test_a_failed_run_gives_no_effect() -> None:
    design = lhoat_trajectories(KEYS, 2, rng=step_rng(1, "s"))
    y = design["a"].copy()
    y.iloc[2] = np.nan  # trajectory 1, step 2: the steps into and out of it have no effect
    effects = elementary_effects(design, pd.DataFrame({"y": y}), KEYS)
    assert effects["ee"].isna().sum() == 2
    assert morris_indices(effects).set_index("parameter").loc["a", "n_ee"] == 2


def test_classes_use_the_means_as_cut_offs() -> None:
    ranking = pd.DataFrame(
        {
            "parameter": ["p", "q", "r", "s"],
            "mu_star": [4.0, 3.0, 1.0, 0.0],
            "sigma": [3.0, 0.5, 0.5, np.nan],
        }
    )
    groups = classify(ranking).set_index("parameter")["group"]
    assert groups.to_dict() == {"p": HIGH_INTERACTION, "q": HIGH, "r": LOW, "s": LOW}
    assert auto_drop(ranking, 0.0) == ["s"]
    assert auto_drop(ranking, 1.0, protect=["r"]) == ["s"]
    assert auto_drop(ranking, None) == []


def test_narrowing_uses_type_8_quantiles_per_group() -> None:
    accepted = pd.DataFrame({"a": np.arange(1.0, 11.0), "b": np.arange(1.0, 11.0), "c": [5.0] * 10})
    table = narrow_ranges(accepted, {"a": LOW, "b": HIGH_INTERACTION}, KEYS).set_index("parameter")
    assert table.loc["a", "new_min"] == pytest.approx(2.917)  # R: quantile(1:10, 0.25, type = 8)
    assert table.loc["a", "new_max"] == pytest.approx(8.083)
    assert table.loc["c", "group"] == NOT_SCREENED
    assert list(table.index) == ["b", "a", "c"]  # by group, then by width
    ranges = [ParameterRange(name=k, change="absval", min=0, max=20) for k in KEYS]
    with pytest.raises(ValueError, match="c: the accepted runs leave no range"):
        narrowed(ranges, table.reset_index())
    new = narrowed(ranges[:2], table.reset_index())
    assert (new[1].min, new[1].max) == (table.loc["b", "new_min"], table.loc["b", "new_max"])
    wider = narrow_ranges(accepted, {"a": LOW}, KEYS, quantiles={LOW: (0.1, 0.9)})
    row = wider.set_index("parameter").loc["a"]
    assert (row["q_low"], row["q_high"]) == (0.1, 0.9)
    assert row["new_min"] < 2.917 and row["new_max"] > 8.083  # more of the accepted values kept


RESULTS = os.environ.get("SWATPLUS_STUDIO_HMSCAL_RESULTS")


@pytest.mark.skipif(
    RESULTS is None, reason="set SWATPLUS_STUDIO_HMSCAL_RESULTS to HMSCal result folders"
)
def test_matches_hmscal_outputs() -> None:
    root = Path(str(RESULTS))
    for gsa, cal in (("GSA1", "CAL1"), ("GSA2", "CAL2"), ("GSA3", "CAL3.1")):
        metrics = pd.read_csv(root / f"{gsa}_v1" / f"morris_metrics_{gsa}_v1.csv")
        info = pd.read_csv(root / f"{gsa}_v1" / f"param_info_{gsa}_v1.csv")
        keys = list(info["short"])
        design = metrics[[*keys, "traj_id", "step_id"]].rename(
            columns={"traj_id": "trajectory", "step_id": "step"}
        )
        ref = pd.read_csv(root / f"{gsa}_v1" / f"morris_sensitivity_{gsa}_v1.csv").set_index(
            ["parameter", "metric"]
        )
        names = sorted(set(ref.index.get_level_values("metric")))
        ours = morris_indices(elementary_effects(design, metrics[names], keys)).set_index(
            ["parameter", "metric"]
        )
        assert np.allclose(
            ours.loc[ref.index, ["mu_star", "sigma"]], ref[["mu_star", "sigma"]], atol=1e-12
        )

        ranking = pd.read_csv(root / f"{gsa}_v1" / f"morris_ranking_{gsa}_v1.csv")
        classes = classify(ranking)
        groups = dict(zip(classes["parameter"], classes["group"], strict=True))
        accepted = pd.read_csv(
            root / f"{cal}_v1" / f"simulation_results_satisfactories_{cal}_v1.csv"
        )
        accepted = accepted.rename(columns=dict(zip(info["par_name"], info["short"], strict=True)))
        inherited = pd.read_csv(root / f"{cal}_v1" / f"inherited_ranges_{cal}_v1.csv")
        table = narrow_ranges(accepted, groups, list(inherited["parameter"]))
        assert list(table["parameter"]) == list(inherited["parameter"])
        assert list(table["group"]) == list(inherited["grupo"])
        cols = ["new_min", "new_max", "post_min", "post_max"]
        assert np.allclose(table[cols], inherited[cols])
