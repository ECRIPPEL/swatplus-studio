"""Unit tests for swatplus_studio.metrics.signatures (HMSCal port).

Test strategy: hand-computed cases for each function, plus reference
values produced by the HMSCal R code itself (R 4.3.3, 2026-10-29),
committed here as constants:

* ``R/bfi_eckhardt.R`` (``eckhardt_forward``, ``compute_bfi_one``,
  ``compute_bfi_multisite``), ``R/baseflow_comparison.R``
  (``compute_baseflow_comparison``) and ``R/metrics.R``
  (``calc_obj_rc``), sourced as shipped and run on a tiny fake SWAT+
  project;
* the estimator script behind ``data/bfi_targets.csv``
  (``bfi_collischonn_backward.R``: ``estimar_a``, ``q90_q50``,
  ``bfimax_q9050``, ``processa``).

The R drivers fed them :func:`_synthetic_flow`, which uses only ``+`` and
``*`` on doubles, so R and Python build the same bits (checked in hex).
Python and R agree to within 4e-15 relative on every value (the
remaining gap is R's ``lm()`` QR solve and long-double ``sum()``);
``_R_REL`` leaves margin for other platforms while staying far inside
the 1e-9 port tolerance.

The real observed series are not committed. Set ``SWATPLUS_STUDIO_HMSCAL_DIR``
to a local swatplus-hmscal checkout to run the check against its
``data/obs`` files and ``data/bfi_targets.csv``; it skips otherwise.
"""

from __future__ import annotations

import csv
import math
import os
from pathlib import Path

import numpy as np
import pytest

from swatplus_studio.metrics import (
    ObservedBFI,
    aquifer_bfi,
    bfi_max_from_q90_q50,
    eckhardt_baseflow,
    eckhardt_bfi,
    flow_to_depth_mm,
    obj_bfi_mdae,
    obj_rc,
    observed_bfi,
    q90_q50_ratio,
    recession_constant,
    runoff_coefficient,
)

_R_REL = 1e-12


def _synthetic_flow(n: int) -> np.ndarray:
    """Daily flow from two linear reservoirs fed by irregular storms.

    Mirrors ``synthetic_flow()`` in the R validation driver line by line.
    """
    q = []
    quick, slow = 0.0, 2.0
    for t in range(n):
        rain = 0.0
        if t % 29 == 0 or t % 37 == 0:
            rain = 30.0 + (t % 7) * 5.0
        elif t % 13 == 6:
            rain = 2.0
        quick = quick * 0.75 + 0.5 * rain
        slow = slow * 0.96875 + 0.0625 * rain
        q.append(quick + slow + 0.25)
    return np.array(q)


def _gappy(q: np.ndarray) -> np.ndarray:
    out = q.copy()
    out[[100, 101, 102, 103, 104, 400, 649, 650, 651]] = np.nan  # R: 101:105, 401, 650:652
    return out


def _with_zeros(q: np.ndarray) -> np.ndarray:
    out = q.copy()
    out[299:320] = 0.0  # R: 300:320
    return out


# --- Eckhardt filter: hand-computed ------------------------------------------

# a = 0.9, BFImax = 0.5: b[t] = (0.45 · b[t-1] + 0.05 · Q[t]) / 0.55


def test_eckhardt_first_day_is_bfimax_times_q() -> None:
    assert eckhardt_baseflow([10.0], 0.9, 0.5)[0] == pytest.approx(5.0)


def test_eckhardt_recursion_hand_computed() -> None:
    b1 = (0.45 * 5.0 + 0.05 * 8.0) / 0.55
    b2 = (0.45 * b1 + 0.05 * 6.0) / 0.55
    np.testing.assert_allclose(eckhardt_baseflow([10.0, 8.0, 6.0], 0.9, 0.5), [5.0, b1, b2])


def test_eckhardt_baseflow_never_exceeds_flow() -> None:
    # (0.45 · 5 + 0.05 · 1) / 0.55 = 4.18 > Q = 1, so b is clipped to Q.
    assert eckhardt_baseflow([10.0, 1.0], 0.9, 0.5)[1] == 1.0


def test_eckhardt_constant_flow_stays_at_bfimax() -> None:
    # b = BFImax · Q is the filter's fixed point for constant Q.
    q = np.full(400, 7.0)
    np.testing.assert_allclose(eckhardt_baseflow(q, 0.95, 0.6), 0.6 * q)
    assert eckhardt_bfi(q, 0.95, 0.6) == pytest.approx(0.6)


def test_eckhardt_gap_is_nan_and_restarts_from_zero() -> None:
    out = eckhardt_baseflow([10.0, math.nan, 10.0], 0.9, 0.5)
    assert out[0] == 5.0
    assert math.isnan(out[1])
    # R sets b = 0 on the missing day, so the next day starts from zero.
    assert out[2] == pytest.approx(0.05 * 10.0 / 0.55)


def test_eckhardt_negative_flow_is_missing() -> None:
    out = eckhardt_baseflow([10.0, -3.0, 10.0], 0.9, 0.5)
    assert math.isnan(out[1])
    assert out[2] == pytest.approx(0.05 * 10.0 / 0.55)


def test_eckhardt_first_day_missing() -> None:
    out = eckhardt_baseflow([math.nan, 10.0], 0.9, 0.5)
    assert math.isnan(out[0])
    assert out[1] == pytest.approx(0.05 * 10.0 / 0.55)


def test_eckhardt_empty_series() -> None:
    assert eckhardt_baseflow([], 0.9, 0.5).size == 0


@pytest.mark.parametrize(
    ("a", "bfi_max", "match"),
    [
        (0.0, 0.5, "must lie in \\(0, 1\\)"),
        (1.0, 0.5, "must lie in \\(0, 1\\)"),
        (0.9, 0.0, "must lie in \\(0, 1\\]"),
        (0.9, 1.2, "must lie in \\(0, 1\\]"),
        (math.nan, 0.5, "not finite"),
    ],
)
def test_eckhardt_rejects_parameters_outside_the_domain(
    a: float, bfi_max: float, match: str
) -> None:
    with pytest.raises(ValueError, match=match):
        eckhardt_baseflow([1.0, 2.0], a, bfi_max)


def test_eckhardt_rejects_infinite_flow() -> None:
    with pytest.raises(ValueError, match="q contains infinite values"):
        eckhardt_baseflow([1.0, math.inf], 0.9, 0.5)


def test_eckhardt_bfi_needs_min_days() -> None:
    with pytest.raises(ValueError, match="min_days=365"):
        eckhardt_bfi(np.ones(364), 0.9, 0.5)
    q = np.ones(10)
    q[3] = math.nan
    with pytest.raises(ValueError, match="only 9 valid days"):
        eckhardt_bfi(q, 0.9, 0.5, min_days=10)


def test_eckhardt_bfi_zero_flow_raises() -> None:
    with pytest.raises(ValueError, match="BFI is undefined"):
        eckhardt_bfi(np.zeros(400), 0.9, 0.5)


def test_eckhardt_bfi_skips_missing_days_in_both_sums() -> None:
    q = np.full(400, 4.0)
    q[200] = math.nan
    bf = eckhardt_baseflow(q, 0.9, 0.5)
    expected = float(np.nansum(bf)) / float(np.nansum(q))
    assert eckhardt_bfi(q, 0.9, 0.5) == pytest.approx(expected)


# --- Eckhardt filter: R reference values ---------------------------------------

# eckhardt_forward(synthetic_flow(30), a = 0.925, BFImax = 0.55)
_R_ECKHARDT_SHORT = [
    10.484375,
    10.159485329198473,
    9.6383414685562894,
    9.0102497810942506,
    8.3361123485611479,
    7.0624532159417868,
    6.5884526373088912,
    6.1011863612189954,
    5.3888590874155966,
    4.7767273634619354,
    4.2966103502498072,
    3.9161611894765436,
    3.6110992118094338,
    3.342191960706868,
    3.0971724975684447,
    2.8751796905492815,
    2.6748344708273906,
    2.4944797882862999,
    2.3323437583628435,
    2.2811134176135583,
    2.2088641698592864,
    2.1246986935457968,
    2.034897661411847,
    1.9437073664616871,
    1.8539179435191373,
    1.767286444292629,
    1.6848451683191947,
    1.6071253049226661,
    1.5343182185506798,
    3.1195398046441642,
]


def test_eckhardt_series_matches_r() -> None:
    out = eckhardt_baseflow(_synthetic_flow(30), 0.925, 0.55)
    np.testing.assert_allclose(out, _R_ECKHARDT_SHORT, rtol=_R_REL, atol=0.0)


@pytest.mark.parametrize(
    ("variant", "min_days", "expected"),
    [
        # compute_bfi_one(dates, Q, 0.925, 0.55, first, last, min_days)
        ("base", 365, 0.55217701851601553),
        ("gaps", 365, 0.54232776744085642),
        ("zeros", 365, 0.54636449991412928),
        ("short", 10, 0.7408196134515268),
    ],
)
def test_eckhardt_bfi_matches_r(variant: str, min_days: int, expected: float) -> None:
    q = _synthetic_flow(30 if variant == "short" else 800)
    if variant == "gaps":
        q = _gappy(q)
    elif variant == "zeros":
        q = _with_zeros(q)
    assert eckhardt_bfi(q, 0.925, 0.55, min_days=min_days) == pytest.approx(expected, rel=_R_REL)


# --- Recession constant ------------------------------------------------------


def _recession_cycles(n_cycles: int, quick_ratio: float, slow_ratio: float) -> np.ndarray:
    """Peak of 100, four fast-falling days, eleven slow-falling days."""
    cycle = [100.0]
    for k in range(15):
        cycle.append(cycle[-1] * (quick_ratio if k < 4 else slow_ratio))
    return np.array(cycle * n_cycles)


def test_recession_constant_skips_the_quickflow_tail() -> None:
    # Runs are 15 falling days, 16 with the peak: floor(16 · 0.3) = 4
    # leading pairs are dropped, exactly the fast (ratio 0.6) ones.
    q = _recession_cycles(10, quick_ratio=0.6, slow_ratio=0.9)
    assert recession_constant(q) == pytest.approx(0.9, rel=1e-12)


def test_recession_constant_ignores_short_runs() -> None:
    long_runs = _recession_cycles(10, quick_ratio=0.9, slow_ratio=0.9)
    short = np.array([50.0 * 0.6**k for k in range(6)] * 5)  # 5-day runs at ratio 0.6
    q = np.concatenate([long_runs, short])
    assert recession_constant(q) == pytest.approx(0.9, rel=1e-12)
    assert recession_constant(q, min_length=5) < 0.9


def test_recession_constant_joins_days_across_gaps() -> None:
    # As in R, missing days are dropped first; the series closes up.
    q = _recession_cycles(10, quick_ratio=0.6, slow_ratio=0.9)
    gappy = np.insert(q, [20, 50], math.nan)
    assert recession_constant(gappy) == recession_constant(q)


def test_recession_constant_needs_100_days() -> None:
    with pytest.raises(ValueError, match="at least 100"):
        recession_constant(np.linspace(100.0, 1.0, 99))


def test_recession_constant_needs_a_long_run() -> None:
    zigzag = np.tile([1.0, 2.0], 100)
    with pytest.raises(ValueError, match="no recession"):
        recession_constant(zigzag)


def test_recession_constant_needs_10_pairs() -> None:
    # One 99-day run at ratio 0.4: every pair fails ratio_min = 0.5.
    q = np.array([1e6 * 0.4**k for k in range(100)])
    with pytest.raises(ValueError, match="only 0 recession pairs"):
        recession_constant(q)


@pytest.mark.parametrize(
    ("variant", "expected"),
    [
        # estimar_a(...)$a_reg, bfi_collischonn_backward.R
        ("base", 0.89260984232115426),
        ("gaps", 0.89196831564177226),
        ("zeros", 0.89273529075539093),
    ],
)
def test_recession_constant_matches_r(variant: str, expected: float) -> None:
    q = _synthetic_flow(800)
    q = _gappy(q) if variant == "gaps" else _with_zeros(q) if variant == "zeros" else q
    assert recession_constant(q) == pytest.approx(expected, rel=_R_REL)


# --- Q90/Q50 and BFImax --------------------------------------------------------


def test_q90_q50_ratio_hand_computed() -> None:
    # R type 7 on 1..200: Q10 at index 1 + 199 · 0.1 = 20.9, median at 100.5.
    q = np.arange(1.0, 201.0)
    assert q90_q50_ratio(q) == pytest.approx(20.9 / 100.5, rel=1e-15)


def test_q90_q50_ratio_ignores_zero_and_missing_days() -> None:
    q = np.arange(1.0, 201.0)
    padded = np.concatenate([q, np.zeros(50), np.full(10, math.nan)])
    assert q90_q50_ratio(padded) == q90_q50_ratio(q)


def test_q90_q50_ratio_matches_numpy_linear_quantile() -> None:
    q = _synthetic_flow(800)
    expected = np.quantile(q, 0.10) / np.quantile(q, 0.50)
    assert q90_q50_ratio(q) == pytest.approx(expected, rel=1e-14)


def test_q90_q50_ratio_needs_100_positive_days() -> None:
    with pytest.raises(ValueError, match="only 99 positive days"):
        q90_q50_ratio(np.concatenate([np.arange(1.0, 100.0), np.zeros(300)]))


def test_bfi_max_regression_and_cap() -> None:
    assert bfi_max_from_q90_q50(0.5) == pytest.approx(0.8344 * 0.5 + 0.2146)
    assert bfi_max_from_q90_q50(1.0) == 0.999  # 1.049 capped


@pytest.mark.parametrize("bad", [0.0, -0.1, 1.5, math.nan])
def test_bfi_max_rejects_impossible_ratio(bad: float) -> None:
    with pytest.raises(ValueError, match="q90_q50"):
        bfi_max_from_q90_q50(bad)


@pytest.mark.parametrize(
    ("variant", "ratio", "bfi_max"),
    [
        # q90_q50(Q), bfimax_q9050(r), bfi_collischonn_backward.R
        ("base", 0.56184660971264666, 0.68340481114423235),
        ("gaps", 0.55303213989536271, 0.67605001752869065),
        ("zeros", 0.55819947292306094, 0.68036164020700207),
    ],
)
def test_q90_q50_and_bfi_max_match_r(variant: str, ratio: float, bfi_max: float) -> None:
    q = _synthetic_flow(800)
    q = _gappy(q) if variant == "gaps" else _with_zeros(q) if variant == "zeros" else q
    assert q90_q50_ratio(q) == pytest.approx(ratio, rel=_R_REL)
    assert bfi_max_from_q90_q50(ratio) == pytest.approx(bfi_max, rel=_R_REL)


# --- Observed BFI -------------------------------------------------------------


@pytest.mark.parametrize(
    ("variant", "expected_bfi", "n_days"),
    [
        # processa(...)$bfi_q9050, bfi_collischonn_backward.R
        ("base", 0.685261773909845, 800),
        ("gaps", 0.67775547725476903, 791),
        ("zeros", 0.67816430831185481, 800),
    ],
)
def test_observed_bfi_matches_r(variant: str, expected_bfi: float, n_days: int) -> None:
    q = _synthetic_flow(800)
    q = _gappy(q) if variant == "gaps" else _with_zeros(q) if variant == "zeros" else q
    result = observed_bfi(q)
    assert isinstance(result, ObservedBFI)
    assert result.bfi == pytest.approx(expected_bfi, rel=_R_REL)
    assert result.a == recession_constant(q)
    assert result.q90_q50 == q90_q50_ratio(q)
    assert result.bfi_max == bfi_max_from_q90_q50(result.q90_q50)
    assert result.n_days == n_days


def test_observed_bfi_drops_gaps_where_eckhardt_bfi_keeps_them() -> None:
    q = _gappy(_synthetic_flow(800))
    result = observed_bfi(q)
    closed_up = eckhardt_bfi(q[~np.isnan(q)], result.a, result.bfi_max)
    with_gaps = eckhardt_bfi(q, result.a, result.bfi_max)
    assert result.bfi == pytest.approx(closed_up, rel=1e-15)
    assert result.bfi != pytest.approx(with_gaps, rel=1e-9)


def test_observed_bfi_needs_365_days() -> None:
    with pytest.raises(ValueError, match="at least 365"):
        observed_bfi(_synthetic_flow(364))


# --- Aquifer BFI, objectives, runoff coefficient --------------------------------


def test_aquifer_bfi_hand_computed() -> None:
    # (100 · 1000 + 50 · 2000) · 10 m³/yr over 0.1 · 86400 · 365 m³/yr
    expected = 2_000_000.0 / 3_153_600.0
    assert aquifer_bfi([100.0, 50.0], [1000.0, 2000.0], 0.1) == pytest.approx(expected)
    assert aquifer_bfi([100.0, 50.0], [1000.0, 2000.0], [0.05, 0.15, math.nan]) == pytest.approx(
        expected
    )


@pytest.mark.parametrize(
    ("flo", "area", "q", "match"),
    [
        ([1.0, 2.0], [1.0], [1.0], "same shape"),
        ([], [], [1.0], "no upstream aquifers"),
        ([1.0, math.nan], [1.0, 1.0], [1.0], "must not contain NaN"),
        ([1.0], [1.0], [math.nan, -1.0], "no valid values"),
        ([1.0], [1.0], [0.0, 0.0], "mean channel discharge is zero"),
    ],
)
def test_aquifer_bfi_undefined_cases_raise(
    flo: list[float], area: list[float], q: list[float], match: str
) -> None:
    with pytest.raises(ValueError, match=match):
        aquifer_bfi(flo, area, q)


# Fake project behind the R reference values below: floodplain aquifers
# 1, 3, 5 drain to channels 1 -> 2 -> 3; gauges on channels 2 and 3.
_AREA_HA = {1: 250100.0, 3: 196150.0, 5: 306025.0}
_FLO_CHA = {
    "run_001": {1: 110.5, 3: 95.25, 5: 130.75},
    "run_002": {1: 60.125, 3: 40.5, 5: 75.25},
}
_UPSTREAM = {2: [1, 3], 3: [1, 3, 5]}
_BFI_OBS = {2: 0.52, 3: 0.47}
_FILTER = {2: (0.91, 0.55), 3: (0.88, 0.6)}


def _fake_gauge_flow(run: str, channel: int) -> np.ndarray:
    base = _synthetic_flow(400)
    q = base * 3.0 if channel == 2 else base * 5.0 + 1.0
    if run == "run_002":
        q = q * (0.8 if channel == 2 else 1.1)
        if channel == 3:
            q[[49, 50, 199]] = np.nan
    return q


@pytest.mark.parametrize(
    ("run", "bfi_ch2", "bfi_ch3", "mdae"),
    [
        # compute_bfi_multisite(sim_source = "swat_internal_bf")
        ("run_001", 0.42477058662837724, 0.46692210397484019, 0.04915365469839128),
        ("run_002", 0.26343738755384088, 0.22532935209504926, 0.25061663017555491),
    ],
)
def test_aquifer_bfi_and_mdae_match_r(
    run: str, bfi_ch2: float, bfi_ch3: float, mdae: float
) -> None:
    sims = []
    for channel in (2, 3):
        ids = _UPSTREAM[channel]
        sims.append(
            aquifer_bfi(
                [_FLO_CHA[run][i] for i in ids],
                [_AREA_HA[i] for i in ids],
                _fake_gauge_flow(run, channel),
            )
        )
    assert sims[0] == pytest.approx(bfi_ch2, rel=_R_REL)
    assert sims[1] == pytest.approx(bfi_ch3, rel=_R_REL)
    assert obj_bfi_mdae([_BFI_OBS[2], _BFI_OBS[3]], sims) == pytest.approx(mdae, rel=_R_REL)


@pytest.mark.parametrize(
    ("run", "bfi_ch2", "bfi_ch3", "mdae"),
    [
        # compute_bfi_multisite(sim_source = "eckhardt", min_days = 365)
        ("run_001", 0.55577215459422402, 0.60460634703778593, 0.08518925081600498),
        ("run_002", 0.55577215459422402, 0.59825304341805918, 0.082012599006141607),
    ],
)
def test_eckhardt_multisite_matches_r(
    run: str, bfi_ch2: float, bfi_ch3: float, mdae: float
) -> None:
    sims = [eckhardt_bfi(_fake_gauge_flow(run, ch), *_FILTER[ch]) for ch in (2, 3)]
    assert sims[0] == pytest.approx(bfi_ch2, rel=_R_REL)
    assert sims[1] == pytest.approx(bfi_ch3, rel=_R_REL)
    assert obj_bfi_mdae([_BFI_OBS[2], _BFI_OBS[3]], sims) == pytest.approx(mdae, rel=_R_REL)


def test_obj_bfi_mdae_hand_computed() -> None:
    assert obj_bfi_mdae([0.5, 0.4, 0.6], [0.55, 0.3, 0.6]) == pytest.approx(0.05)
    assert obj_bfi_mdae([0.5, 0.4], [0.55, 0.3]) == pytest.approx(0.075)  # even count


def test_obj_bfi_mdae_skips_gauges_with_nan() -> None:
    assert obj_bfi_mdae([0.5, math.nan, 0.6], [0.55, 0.3, math.nan]) == pytest.approx(0.05)
    with pytest.raises(ValueError, match="no gauge has both"):
        obj_bfi_mdae([math.nan, 0.4], [0.5, math.nan])


def test_obj_bfi_mdae_shape_mismatch_raises() -> None:
    with pytest.raises(ValueError, match="same shape"):
        obj_bfi_mdae([0.5, 0.4], [0.5])


def test_flow_to_depth_mm_hand_computed() -> None:
    # 1 m³/s for a 365-day year over 100 km² (10 000 ha): 315.36 mm
    assert flow_to_depth_mm(1.0, 10_000.0) == pytest.approx(315.36)
    assert flow_to_depth_mm(1.0, 10_000.0, days=366.0) == pytest.approx(316.224)


@pytest.mark.parametrize("area", [0.0, -5.0])
def test_flow_to_depth_mm_needs_positive_area(area: float) -> None:
    with pytest.raises(ValueError, match="area_ha must be positive"):
        flow_to_depth_mm(1.0, area)


def test_runoff_coefficient_scalars_and_series() -> None:
    assert runoff_coefficient(300.0, 1500.0) == pytest.approx(0.2)
    assert runoff_coefficient([300.0, 500.0], [1500.0, 1700.0]) == pytest.approx(800.0 / 3200.0)
    # A NaN on either side drops that pair.
    assert runoff_coefficient([300.0, math.nan], [1500.0, 1700.0]) == pytest.approx(0.2)


def test_runoff_coefficient_undefined_cases_raise() -> None:
    with pytest.raises(ValueError, match="positive total"):
        runoff_coefficient(10.0, 0.0)
    with pytest.raises(ValueError, match="same shape"):
        runoff_coefficient([1.0, 2.0], [3.0])
    with pytest.raises(ValueError, match="no valid"):
        runoff_coefficient(math.nan, 100.0)


def test_obj_rc_is_absolute_difference() -> None:
    assert obj_rc(0.30, 0.25) == pytest.approx(0.05)
    assert obj_rc(0.25, 0.30) == obj_rc(0.30, 0.25)
    with pytest.raises(ValueError, match="not finite"):
        obj_rc(math.nan, 0.3)


@pytest.mark.parametrize(
    ("flo_out_m3s", "precip_mm", "q_mm", "rc", "objective"),
    [
        # calc_obj_rc(outlet_channel = 3, rc_target = 0.43); area of
        # aquifers 1-5 upstream of the outlet = 1 874 325 ha
        (187.5, 1650.5, 315.47357048537475, 0.19113818266305649, 0.2388618173369435),
        (212.5, 1712.25, 357.53671321675802, 0.20881104582669471, 0.22118895417330528),
    ],
)
def test_runoff_coefficient_chain_matches_r(
    flo_out_m3s: float, precip_mm: float, q_mm: float, rc: float, objective: float
) -> None:
    depth = flow_to_depth_mm(flo_out_m3s, 1_874_325.0)
    assert depth == pytest.approx(q_mm, rel=_R_REL)
    assert runoff_coefficient(depth, precip_mm) == pytest.approx(rc, rel=_R_REL)
    assert obj_rc(0.43, runoff_coefficient(depth, precip_mm)) == pytest.approx(
        objective, rel=_R_REL
    )


# --- Real observed series (opt-in) ---------------------------------------------

# Per gauge: daily file in swatplus-hmscal data/obs, then R values (a,
# q90_q50, BFImax, BFI) from processa() for 1980-1989 and 1990-1999, the
# shipped 4-decimal data/bfi_targets.csv row (1980-1989; None where the
# gauge has no row), and compute_bfi_one() over 1980-2024 (gaps kept).
_REAL_GAUGES = {
    "71498000": (
        "cha073_obs_daily_71498000.csv",
        (0.88243450694897807, 0.4154270616889818, 0.56123234027328639, 0.56017217442066281),
        (0.89292078512906459, 0.39629748175069457, 0.5452706187727796, 0.54424692519851425),
        (0.5602, 0.8824, 0.5612),
        0.53857616562506394,
    ),
    "70200000": (
        "cha194_obs_daily_70200000.csv",
        (0.83557199076183775, 0.36854965172677873, 0.52211782940082418, 0.50546780695501103),
        (0.86928374700483702, 0.29615873028752726, 0.46171484455191281, 0.45493714306671712),
        (0.5055, 0.8356, 0.5221),
        0.48981261120265895,
    ),
    "73350000": (
        "cha079_obs_daily_73350000.csv",
        (0.85954032101876854, 0.38027564519105034, 0.53190199834741247, 0.52027118577262432),
        (0.85183767183155179, 0.36034501885955184, 0.51527188373641009, 0.51222374879724231),
        (0.5203, 0.8595, 0.5319),
        0.44971061164575904,
    ),
    "74100000": (
        "cha033_obs_daily_74100000.csv",
        (0.87388104106433873, 0.39553894586399391, 0.54463769642891657, 0.54365027088947004),
        (0.87576769516002551, 0.31358315473165571, 0.47625378430809356, 0.47557272676006856),
        None,
        0.5088174964594443,
    ),
}


def _hmscal_dir() -> Path:
    raw = os.environ.get("SWATPLUS_STUDIO_HMSCAL_DIR")
    if not raw or not (Path(raw) / "data" / "obs").is_dir():
        pytest.skip("SWATPLUS_STUDIO_HMSCAL_DIR not set to a swatplus-hmscal checkout (optional)")
    return Path(raw)


def _read_daily(path: Path, start: str, end: str) -> np.ndarray:
    with path.open(newline="") as fh:
        rows = [r for r in csv.DictReader(fh) if start <= r["Date"] <= end]
    return np.array([math.nan if r["Flow"] in ("", "NA") else float(r["Flow"]) for r in rows])


@pytest.mark.parametrize("gauge", sorted(_REAL_GAUGES))
def test_real_observed_series_match_r_and_bfi_targets(gauge: str) -> None:
    hms = _hmscal_dir()
    filename, r80, r90, target, gappy = _REAL_GAUGES[gauge]
    obs = hms / "data" / "obs" / filename
    for (start, end), (a, ratio, bfi_max, bfi) in [
        (("1980-01-01", "1989-12-31"), r80),
        (("1990-01-01", "1999-12-31"), r90),
    ]:
        result = observed_bfi(_read_daily(obs, start, end))
        assert result.a == pytest.approx(a, rel=_R_REL)
        assert result.q90_q50 == pytest.approx(ratio, rel=_R_REL)
        assert result.bfi_max == pytest.approx(bfi_max, rel=_R_REL)
        assert result.bfi == pytest.approx(bfi, rel=_R_REL)
    if target is not None:
        decade = observed_bfi(_read_daily(obs, "1980-01-01", "1989-12-31"))
        assert (round(decade.bfi, 4), round(decade.a, 4), round(decade.bfi_max, 4)) == target
    full = _read_daily(obs, "1980-01-01", "2024-12-31")
    params = observed_bfi(full)
    assert eckhardt_bfi(full, params.a, params.bfi_max) == pytest.approx(gappy, rel=_R_REL)
