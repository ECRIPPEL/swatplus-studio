"""Unit tests for swatplus_studio.metrics.

Test strategy: pin each metric against a hand-computed reference value
on small arrays, plus boundary cases (perfect fit, mean baseline,
zero variance, NaN pairs, length mismatch). Moriasi classification is
parameterised across the boundary values of each published threshold.
"""

from __future__ import annotations

import math
from collections.abc import Callable

import numpy as np
import pytest

from swatplus_studio.metrics import (
    Constituent,
    MetricName,
    TimeStep,
    band_factors,
    classify,
    kling_gupta,
    nash_sutcliffe,
    p_factor,
    pbias,
    r_factor,
    r_squared,
)

# --- NSE ---------------------------------------------------------------------


def test_nse_perfect_match_is_one() -> None:
    obs = [1.0, 2.0, 3.0, 4.0, 5.0]
    assert nash_sutcliffe(obs, obs) == 1.0


def test_nse_predicting_the_mean_is_zero() -> None:
    obs = np.array([1.0, 2.0, 3.0, 4.0, 5.0])
    sim = np.full_like(obs, obs.mean())
    assert nash_sutcliffe(obs, sim) == pytest.approx(0.0)


def test_nse_worse_than_mean_is_negative() -> None:
    obs = [1.0, 2.0, 3.0, 4.0, 5.0]
    sim = [5.0, 4.0, 3.0, 2.0, 1.0]
    assert nash_sutcliffe(obs, sim) < 0.0


def test_nse_hand_computed() -> None:
    # obs mean = 3; denom = (2² + 1² + 0 + 1² + 2²) = 10
    # sim residuals (obs-sim) = [0.5, -0.5, 0, 0.5, -0.5]; num = 1.0
    obs = [1.0, 2.0, 3.0, 4.0, 5.0]
    sim = [0.5, 2.5, 3.0, 3.5, 5.5]
    assert nash_sutcliffe(obs, sim) == pytest.approx(1.0 - 1.0 / 10.0)


def test_nse_zero_variance_obs_raises() -> None:
    with pytest.raises(ValueError, match="zero variance"):
        nash_sutcliffe([5.0, 5.0, 5.0], [1.0, 2.0, 3.0])


# --- KGE ---------------------------------------------------------------------


def test_kge_perfect_match_is_one() -> None:
    obs = [1.0, 2.0, 3.0, 4.0, 5.0]
    assert kling_gupta(obs, obs) == pytest.approx(1.0)


def test_kge_2009_vs_2012_differ_on_biased_sim() -> None:
    # sim has same shape as obs but scaled/shifted, so mean bias ≠ 1 and
    # variance bias ≠ 1 — the two formulations diverge.
    obs = [1.0, 2.0, 3.0, 4.0, 5.0]
    sim = [2.0, 3.0, 5.0, 6.0, 9.0]
    kge_2009 = kling_gupta(obs, sim, variant="2009")
    kge_2012 = kling_gupta(obs, sim, variant="2012")
    assert kge_2009 != pytest.approx(kge_2012)


def test_kge_zero_obs_variance_raises() -> None:
    with pytest.raises(ValueError, match="zero variance"):
        kling_gupta([5.0, 5.0, 5.0], [1.0, 2.0, 3.0])


def test_kge_zero_obs_mean_raises() -> None:
    with pytest.raises(ValueError, match="zero mean"):
        kling_gupta([-1.0, 0.0, 1.0], [1.0, 2.0, 3.0])


def test_kge2012_zero_sim_mean_raises() -> None:
    with pytest.raises(ValueError, match="zero mean"):
        kling_gupta([1.0, 2.0, 3.0], [-1.0, 0.0, 1.0], variant="2012")


# --- PBIAS -------------------------------------------------------------------


def test_pbias_perfect_match_is_zero() -> None:
    obs = [10.0, 20.0, 30.0]
    assert pbias(obs, obs) == pytest.approx(0.0)


def test_pbias_positive_when_sim_underestimates() -> None:
    # sim = 0.5 × obs  ⇒  Σ(obs - sim) = 0.5·Σobs  ⇒  PBIAS = 50
    obs = [10.0, 20.0, 30.0]
    sim = [5.0, 10.0, 15.0]
    assert pbias(obs, sim) == pytest.approx(50.0)


def test_pbias_negative_when_sim_overestimates() -> None:
    obs = [10.0, 20.0, 30.0]
    sim = [15.0, 30.0, 45.0]
    assert pbias(obs, sim) == pytest.approx(-50.0)


def test_pbias_zero_sum_obs_raises() -> None:
    with pytest.raises(ValueError, match="Σ\\(obs\\) is zero"):
        pbias([1.0, -1.0], [0.0, 0.0])


# --- R² ----------------------------------------------------------------------


def test_r_squared_perfect_linear_transform_is_one() -> None:
    obs = np.array([1.0, 2.0, 3.0, 4.0, 5.0])
    sim = 2.0 * obs + 3.0
    assert r_squared(obs, sim) == pytest.approx(1.0)


def test_r_squared_independent_inputs_is_low() -> None:
    rng = np.random.default_rng(seed=42)
    obs = rng.standard_normal(500)
    sim = rng.standard_normal(500)
    assert r_squared(obs, sim) < 0.05


def test_r_squared_zero_variance_raises() -> None:
    with pytest.raises(ValueError, match="zero variance"):
        r_squared([5.0, 5.0, 5.0], [1.0, 2.0, 3.0])


# --- P-factor / R-factor -----------------------------------------------------


def test_p_factor_all_inside_is_one() -> None:
    obs = [1.0, 2.0, 3.0]
    lo = [0.0, 1.0, 2.0]
    up = [2.0, 3.0, 4.0]
    assert p_factor(obs, lo, up) == 1.0


def test_p_factor_all_outside_is_zero() -> None:
    obs = [5.0, 5.0, 5.0]
    lo = [0.0, 0.0, 0.0]
    up = [1.0, 1.0, 1.0]
    assert p_factor(obs, lo, up) == 0.0


def test_p_factor_partial() -> None:
    obs = [1.0, 5.0, 2.0, 10.0]
    lo = [0.0, 0.0, 0.0, 0.0]
    up = [2.0, 2.0, 2.0, 2.0]
    assert p_factor(obs, lo, up) == pytest.approx(0.5)


def test_p_factor_boundary_inclusive() -> None:
    # obs values sitting exactly on the band edges count as inside.
    obs = [0.0, 2.0]
    lo = [0.0, 0.0]
    up = [2.0, 2.0]
    assert p_factor(obs, lo, up) == 1.0


def test_r_factor_band_width_over_obs_std() -> None:
    obs = np.array([1.0, 2.0, 3.0, 4.0, 5.0])
    # constant band width = 2 everywhere
    lo = obs - 1.0
    up = obs + 1.0
    expected = 2.0 / float(obs.std(ddof=0))
    assert r_factor(obs, lo, up) == pytest.approx(expected)


def test_r_factor_zero_obs_variance_raises() -> None:
    with pytest.raises(ValueError, match="zero variance"):
        r_factor([5.0, 5.0], [4.0, 4.0], [6.0, 6.0])


# --- band_factors: the p-factor and r-factor the Evaluation shows -------------
#
# Reference values: observed 1..n, a band one unit below and above each value.
# The r-factor divides by the population standard deviation (divisor n), the
# convention r_factor has used since it was written; the screen used n - 1 until
# the factors moved here (2.000000, 0.554700 and 0.018955 for these cases).


@pytest.mark.parametrize(
    ("n", "expected_r"),
    [(3, 2.449489742783), (12, 0.579365459502), (365, 0.018981449952)],
)
def test_band_factors_reference_cases(n: int, expected_r: float) -> None:
    obs = np.arange(1.0, n + 1.0)
    factors = band_factors(obs, obs - 1.0, obs + 1.0)
    assert factors.p_factor == 1.0
    assert factors.r_factor == pytest.approx(expected_r, rel=1e-9)
    assert factors.r_factor == pytest.approx(r_factor(obs, obs - 1.0, obs + 1.0))
    assert factors.n == n
    assert factors.note is None


def test_band_factors_bounds_are_inclusive() -> None:
    factors = band_factors([0.0, 2.0, 3.0], [0.0, 0.0, 0.0], [2.0, 2.0, 2.0])
    assert factors.p_factor == pytest.approx(2 / 3)


def test_band_factors_constant_observed_keeps_the_p_factor() -> None:
    factors = band_factors([5.0, 5.0, 5.0], [4.0, 4.0, 6.0], [6.0, 6.0, 7.0])
    assert factors.p_factor == pytest.approx(2 / 3)
    assert factors.r_factor is None
    assert factors.note is not None and "does not vary" in factors.note


def test_band_factors_drop_missing_and_count_the_rest() -> None:
    nan = float("nan")
    factors = band_factors(
        [1.0, 2.0, nan, 4.0, 5.0], [0.0, nan, 2.0, 3.0, 4.0], [2.0, 3.0, 4.0, 5.0, 6.0]
    )
    assert factors.n == 3
    assert factors.p_factor == 1.0
    assert factors.r_factor == pytest.approx(r_factor([1.0, 4.0, 5.0], [0, 3, 4], [2, 5, 6]))


@pytest.mark.parametrize(
    ("obs", "lower", "upper", "words"),
    [
        ([], [], [], "fewer than 2"),
        ([1.0], [0.0], [2.0], "fewer than 2"),
        ([1.0, float("nan")], [0.0, 1.0], [2.0, 3.0], "fewer than 2"),
        ([1.0, 2.0], [float("nan")] * 2, [float("nan")] * 2, "fewer than 2"),
        ([1.0, 2.0, 3.0], [0.0, 3.0, 2.0], [2.0, 1.0, 4.0], "above its upper"),
        ([1.0, float("inf")], [0.0, 1.0], [2.0, 3.0], "not finite"),
    ],
)
def test_band_factors_undefined_cases_say_why(
    obs: list[float], lower: list[float], upper: list[float], words: str
) -> None:
    factors = band_factors(obs, lower, upper)
    assert factors.p_factor is None and factors.r_factor is None
    assert factors.note is not None and words in factors.note


# --- Alignment guardrails ----------------------------------------------------


def test_length_mismatch_raises() -> None:
    with pytest.raises(ValueError, match="same shape"):
        nash_sutcliffe([1.0, 2.0, 3.0], [1.0, 2.0])


def test_nan_pairs_are_dropped() -> None:
    # A NaN at index i in either series should drop the pair entirely,
    # so NSE on [1,2,3] vs [1,2,3] (after drop) is 1.0.
    obs = [1.0, 2.0, float("nan"), 3.0]
    sim = [1.0, float("nan"), 100.0, 3.0]
    assert nash_sutcliffe(obs, sim) == 1.0


def test_empty_after_nan_drop_raises() -> None:
    with pytest.raises(ValueError, match="no valid"):
        nash_sutcliffe([float("nan"), float("nan")], [1.0, 2.0])


def test_non_1d_raises() -> None:
    obs = np.ones((3, 3))
    sim = np.ones((3, 3))
    with pytest.raises(ValueError, match="1-D"):
        nash_sutcliffe(obs, sim)


def test_accepts_pandas_series() -> None:
    pd = pytest.importorskip("pandas")
    obs = pd.Series([1.0, 2.0, 3.0])
    sim = pd.Series([1.0, 2.0, 3.0])
    assert nash_sutcliffe(obs, sim) == 1.0


def test_p_factor_shape_mismatch_raises() -> None:
    with pytest.raises(ValueError, match="same shape"):
        p_factor([1.0, 2.0], [0.0, 0.0, 0.0], [2.0, 2.0, 2.0])


# --- Moriasi classification --------------------------------------------------


@pytest.mark.parametrize(
    "value,expected",
    [
        (0.81, "very_good"),
        (0.80, "good"),  # boundary: strictly above goes to VG
        (0.75, "good"),
        (0.70, "satisfactory"),
        (0.55, "satisfactory"),
        (0.50, "unsatisfactory"),
        (0.40, "unsatisfactory"),
        (-0.5, "unsatisfactory"),
    ],
)
def test_classify_streamflow_nse(value: float, expected: str) -> None:
    assert classify("NSE", value, constituent="streamflow") == expected


@pytest.mark.parametrize(
    "value,expected",
    [
        (0.86, "very_good"),
        (0.80, "good"),
        (0.75, "satisfactory"),
        (0.65, "satisfactory"),
        (0.60, "unsatisfactory"),
        (0.30, "unsatisfactory"),
    ],
)
def test_classify_streamflow_r2(value: float, expected: str) -> None:
    assert classify("R2", value, constituent="streamflow") == expected


@pytest.mark.parametrize(
    "value,expected",
    [
        (2.0, "very_good"),
        (-2.0, "very_good"),  # sign-insensitive
        (5.0, "good"),
        (-9.9, "good"),
        (10.0, "satisfactory"),
        (14.9, "satisfactory"),
        (15.0, "unsatisfactory"),
        (-50.0, "unsatisfactory"),
    ],
)
def test_classify_streamflow_pbias(value: float, expected: str) -> None:
    assert classify("PBIAS", value, constituent="streamflow") == expected


@pytest.mark.parametrize(
    "value,expected",
    [
        (0.85, "very_good"),
        (0.70, "good"),
        (0.50, "satisfactory"),
        (0.40, "unsatisfactory"),
    ],
)
def test_classify_sediment_r2(value: float, expected: str) -> None:
    assert classify("R2", value, constituent="sediment") == expected


@pytest.mark.parametrize(
    "value,expected",
    [
        (5.0, "very_good"),
        (12.0, "good"),
        (18.0, "satisfactory"),
        (25.0, "unsatisfactory"),
    ],
)
def test_classify_sediment_pbias(value: float, expected: str) -> None:
    assert classify("PBIAS", value, constituent="sediment") == expected


@pytest.mark.parametrize(
    "value,expected",
    [
        (0.81, "very_good"),
        (0.80, "good"),
        (0.71, "good"),
        (0.70, "satisfactory"),
        (0.48, "satisfactory"),  # satisfactory for sediment, not for streamflow
        (0.45, "unsatisfactory"),
        (0.30, "unsatisfactory"),
    ],
)
def test_classify_sediment_nse(value: float, expected: str) -> None:
    assert classify("NSE", value, constituent="sediment") == expected


# Moriasi et al. (2015) Table 9, watershed scale: every row as
# (metric, constituent, very good, good, satisfactory) bound. NSE and R2
# ratings are exclusive at the lower bound ("0.70 < NSE <= 0.80" is
# good); PBIAS ratings are exclusive at the upper bound on |PBIAS|
# ("+-5 <= PBIAS < +-10" is good).
_MORIASI_2015_TABLE_9 = [
    ("NSE", "streamflow", 0.80, 0.70, 0.50),
    ("R2", "streamflow", 0.85, 0.75, 0.60),
    ("PBIAS", "streamflow", 5.0, 10.0, 15.0),
    ("NSE", "sediment", 0.80, 0.70, 0.45),
    ("R2", "sediment", 0.80, 0.65, 0.40),
    ("PBIAS", "sediment", 10.0, 15.0, 20.0),
]


@pytest.mark.parametrize(
    ("metric", "constituent", "very_good", "good", "satisfactory"),
    _MORIASI_2015_TABLE_9,
    ids=[f"{row[0]}-{row[1]}" for row in _MORIASI_2015_TABLE_9],
)
def test_classify_matches_moriasi_2015_table_9(
    metric: MetricName,
    constituent: Constituent,
    very_good: float,
    good: float,
    satisfactory: float,
) -> None:
    eps = 1e-6

    def rate(value: float) -> str:
        return classify(metric, value, constituent=constituent)

    if metric == "PBIAS":
        assert rate(very_good - eps) == "very_good"
        assert rate(very_good) == "good"
        assert rate(good - eps) == "good"
        assert rate(good) == "satisfactory"
        assert rate(satisfactory - eps) == "satisfactory"
        assert rate(satisfactory) == "unsatisfactory"
        # Sign-insensitive.
        assert rate(-(very_good - eps)) == "very_good"
        assert rate(-satisfactory) == "unsatisfactory"
    else:
        assert rate(very_good + eps) == "very_good"
        assert rate(very_good) == "good"
        assert rate(good + eps) == "good"
        assert rate(good) == "satisfactory"
        assert rate(satisfactory + eps) == "satisfactory"
        assert rate(satisfactory) == "unsatisfactory"


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
@pytest.mark.parametrize("metric", ["NSE", "R2", "PBIAS"])
def test_classify_rejects_non_finite_values(metric: MetricName, value: float) -> None:
    with pytest.raises(ValueError, match="not finite"):
        classify(metric, value)


@pytest.mark.parametrize(
    "fn", [nash_sutcliffe, kling_gupta, pbias, r_squared], ids=lambda f: f.__name__
)
@pytest.mark.parametrize("bad", [math.inf, -math.inf])
@pytest.mark.parametrize("where", ["obs", "sim"])
def test_metrics_reject_infinite_inputs(
    fn: Callable[[list[float], list[float]], float], bad: float, where: str
) -> None:
    clean = [1.0, 2.0, 3.0, 4.0]
    dirty = [1.0, bad, 3.0, 4.0]
    obs, sim = (dirty, clean) if where == "obs" else (clean, dirty)
    with pytest.raises(ValueError, match=f"{where} contains infinite values"):
        fn(obs, sim)


@pytest.mark.parametrize("fn", [p_factor, r_factor], ids=lambda f: f.__name__)
def test_band_metrics_reject_infinite_bounds(
    fn: Callable[[list[float], list[float], list[float]], float],
) -> None:
    obs = [1.0, 2.0, 3.0]
    with pytest.raises(ValueError, match="sim_upper contains infinite values"):
        fn(obs, [0.0, 1.0, 2.0], [2.0, math.inf, 4.0])


def test_nan_is_still_a_dropped_pair_not_an_error() -> None:
    # NaN marks a missing value and keeps the pairwise-drop contract;
    # only +-inf is rejected.
    assert nash_sutcliffe([1.0, math.nan, 3.0, 4.0], [1.0, 2.0, 3.0, 4.0]) == 1.0


def test_classify_kge_not_implemented() -> None:
    with pytest.raises(NotImplementedError, match="KGE"):
        classify("KGE", 0.9, constituent="streamflow")


def test_classify_nitrogen_not_implemented() -> None:
    with pytest.raises(NotImplementedError, match="nitrogen"):
        classify("NSE", 0.8, constituent="nitrogen")


def test_classify_phosphorus_not_implemented() -> None:
    with pytest.raises(NotImplementedError, match="phosphorus"):
        classify("NSE", 0.8, constituent="phosphorus")


def test_classify_unsupported_version_raises() -> None:
    with pytest.raises(ValueError, match="unsupported Moriasi version"):
        classify("NSE", 0.8, version="2007")  # type: ignore[arg-type]


# Moriasi et al. (2015) Table 9 "Temporal Scale" column: every row is
# D-M-A except sediment NSE and R2, which are M only.
_TABLE_9_TIME_STEPS: list[tuple[MetricName, Constituent, set[TimeStep]]] = [
    ("NSE", "streamflow", {"daily", "monthly", "annual"}),
    ("R2", "streamflow", {"daily", "monthly", "annual"}),
    ("PBIAS", "streamflow", {"daily", "monthly", "annual"}),
    ("NSE", "sediment", {"monthly"}),
    ("R2", "sediment", {"monthly"}),
    ("PBIAS", "sediment", {"daily", "monthly", "annual"}),
]


@pytest.mark.parametrize(("metric", "constituent", "allowed"), _TABLE_9_TIME_STEPS)
@pytest.mark.parametrize("time_step", ["daily", "monthly", "annual"])
def test_classify_enforces_table_9_time_steps(
    metric: MetricName, constituent: Constituent, allowed: set[TimeStep], time_step: TimeStep
) -> None:
    value = 0.9 if metric != "PBIAS" else 1.0
    if time_step in allowed:
        assert classify(metric, value, constituent=constituent, time_step=time_step) == "very_good"
    else:
        with pytest.raises(ValueError, match="at the monthly time step only"):
            classify(metric, value, constituent=constituent, time_step=time_step)


def test_classify_without_time_step_does_not_check_it() -> None:
    # Backward compatible default: a sediment NSE is rated even when the
    # caller does not say it came from a monthly series.
    assert classify("NSE", 0.6, constituent="sediment") == "satisfactory"


def test_classify_time_step_does_not_change_the_rating() -> None:
    steps: tuple[TimeStep, ...] = ("daily", "monthly", "annual")
    for step in steps:
        assert classify("NSE", 0.75, time_step=step) == classify("NSE", 0.75)


def test_classify_unknown_time_step_raises() -> None:
    with pytest.raises(ValueError, match="unknown time_step"):
        classify("NSE", 0.8, time_step="hourly")  # type: ignore[arg-type]


# --- Sanity: module exports what __init__ declares ---------------------------


def test_public_api_is_importable() -> None:
    import swatplus_studio.metrics as m

    for name in m.__all__:
        assert hasattr(m, name), f"metrics.__all__ lists {name!r} but it's not exported"


def test_kge_perfect_is_one_not_inf() -> None:
    # Regression: if the zero-variance branch fires on a perfect match,
    # we'd raise instead of returning 1.0. Guard the happy path.
    obs = np.array([1.0, 2.0, 3.0, 4.0])
    assert math.isfinite(kling_gupta(obs, obs))
