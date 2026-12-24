"""Goodness-of-fit metrics for hydrologic model evaluation.

Public surface is a handful of pure functions over ``(obs, sim)`` arrays
plus a ``classify()`` entry point that maps a metric value to the
Moriasi et al. 2015 performance rating. Hydrological signatures ported
from HMSCal (runoff coefficient, Eckhardt baseflow filter, baseflow
index and the HMSCal objective terms) live in
:mod:`swatplus_studio.metrics.signatures` and are re-exported here.

All metric functions accept any :class:`numpy.typing.ArrayLike` (lists,
tuples, :class:`numpy.ndarray`, :class:`pandas.Series`). Inputs are cast
to ``float`` and aligned pairwise — a NaN at index ``i`` in either
series drops the pair (NaN marks a missing value). An infinite value is
not a missing value but a broken series, so it raises ``ValueError``,
as does a non-finite value passed to :func:`classify`. Callers are
responsible for temporal alignment before calling; this module does not
interpret indices.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

import numpy as np
from numpy.typing import ArrayLike

from swatplus_studio.metrics.signatures import (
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

__all__ = [
    "BandFactors",
    "Classification",
    "Constituent",
    "MetricName",
    "ObservedBFI",
    "TimeStep",
    "aquifer_bfi",
    "band_factors",
    "bfi_max_from_q90_q50",
    "classify",
    "eckhardt_baseflow",
    "eckhardt_bfi",
    "flow_to_depth_mm",
    "kling_gupta",
    "nash_sutcliffe",
    "obj_bfi_mdae",
    "obj_rc",
    "observed_bfi",
    "p_factor",
    "pbias",
    "q90_q50_ratio",
    "r_factor",
    "r_squared",
    "recession_constant",
    "runoff_coefficient",
]

MetricName = Literal["NSE", "KGE", "PBIAS", "R2"]
Constituent = Literal["streamflow", "sediment", "nitrogen", "phosphorus"]
Classification = Literal["unsatisfactory", "satisfactory", "good", "very_good"]
TimeStep = Literal["daily", "monthly", "annual"]


def _reject_infinite(**arrays: np.ndarray) -> None:
    """Raise ``ValueError`` if any array holds +inf or -inf (NaN is allowed)."""
    for name, arr in arrays.items():
        if np.isinf(arr).any():
            raise ValueError(f"{name} contains infinite values; metrics need finite inputs")


def _align(obs: ArrayLike, sim: ArrayLike) -> tuple[np.ndarray, np.ndarray]:
    obs_arr = np.asarray(obs, dtype=float)
    sim_arr = np.asarray(sim, dtype=float)
    if obs_arr.shape != sim_arr.shape:
        raise ValueError(
            f"obs and sim must have the same shape; got {obs_arr.shape} vs {sim_arr.shape}"
        )
    if obs_arr.ndim != 1:
        raise ValueError(f"obs and sim must be 1-D arrays; got {obs_arr.ndim}-D")
    _reject_infinite(obs=obs_arr, sim=sim_arr)
    valid = ~(np.isnan(obs_arr) | np.isnan(sim_arr))
    obs_clean = obs_arr[valid]
    sim_clean = sim_arr[valid]
    if obs_clean.size == 0:
        raise ValueError("no valid obs/sim pairs after dropping NaNs")
    return obs_clean, sim_clean


def _align3(
    obs: ArrayLike, lower: ArrayLike, upper: ArrayLike
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    obs_arr = np.asarray(obs, dtype=float)
    lo_arr = np.asarray(lower, dtype=float)
    up_arr = np.asarray(upper, dtype=float)
    if not (obs_arr.shape == lo_arr.shape == up_arr.shape):
        raise ValueError(
            "obs, sim_lower, sim_upper must share the same shape; "
            f"got {obs_arr.shape}, {lo_arr.shape}, {up_arr.shape}"
        )
    if obs_arr.ndim != 1:
        raise ValueError(f"inputs must be 1-D arrays; got {obs_arr.ndim}-D")
    _reject_infinite(obs=obs_arr, sim_lower=lo_arr, sim_upper=up_arr)
    valid = ~(np.isnan(obs_arr) | np.isnan(lo_arr) | np.isnan(up_arr))
    obs_clean = obs_arr[valid]
    lo_clean = lo_arr[valid]
    up_clean = up_arr[valid]
    if obs_clean.size == 0:
        raise ValueError("no valid obs/lower/upper triples after dropping NaNs")
    return obs_clean, lo_clean, up_clean


def nash_sutcliffe(obs: ArrayLike, sim: ArrayLike) -> float:
    """Nash-Sutcliffe efficiency.

    ``NSE = 1 - Σ(obs - sim)² / Σ(obs - mean(obs))²``

    Range: ``(-∞, 1]``. 1 = perfect fit; 0 = model as good as predicting
    the mean of observations; negative = worse than the mean.
    """
    obs_a, sim_a = _align(obs, sim)
    denom = float(np.sum((obs_a - obs_a.mean()) ** 2))
    if denom == 0.0:
        raise ValueError("obs has zero variance; NSE is undefined")
    num = float(np.sum((obs_a - sim_a) ** 2))
    return 1.0 - num / denom


def kling_gupta(
    obs: ArrayLike,
    sim: ArrayLike,
    *,
    variant: Literal["2009", "2012"] = "2009",
) -> float:
    """Kling-Gupta efficiency.

    ``variant="2009"`` — Gupta et al. 2009:
        ``KGE = 1 - √((r-1)² + (α-1)² + (β-1)²)``
        where ``α = σ(sim)/σ(obs)`` and ``β = μ(sim)/μ(obs)``.

    ``variant="2012"`` — Kling et al. 2012, a.k.a. KGE':
        ``γ = CV(sim)/CV(obs)`` replaces ``α`` (CV = σ/μ), which
        decouples variability bias from mean bias.

    Range: ``(-∞, 1]``. 1 = perfect.
    """
    obs_a, sim_a = _align(obs, sim)
    obs_mean = float(obs_a.mean())
    sim_mean = float(sim_a.mean())
    obs_std = float(obs_a.std(ddof=0))
    sim_std = float(sim_a.std(ddof=0))
    if obs_std == 0.0:
        raise ValueError("obs has zero variance; KGE is undefined")
    if obs_mean == 0.0:
        raise ValueError("obs has zero mean; KGE is undefined")
    # Pearson correlation
    obs_c = obs_a - obs_mean
    sim_c = sim_a - sim_mean
    denom_r = float(np.sqrt(np.sum(obs_c**2) * np.sum(sim_c**2)))
    if denom_r == 0.0:
        raise ValueError("sim has zero variance; KGE correlation is undefined")
    r = float(np.sum(obs_c * sim_c) / denom_r)
    beta = sim_mean / obs_mean
    if variant == "2009":
        alpha = sim_std / obs_std
        term = (r - 1.0) ** 2 + (alpha - 1.0) ** 2 + (beta - 1.0) ** 2
    else:
        if sim_mean == 0.0:
            raise ValueError("sim has zero mean; KGE' (2012) gamma is undefined")
        cv_obs = obs_std / obs_mean
        cv_sim = sim_std / sim_mean
        gamma = cv_sim / cv_obs
        term = (r - 1.0) ** 2 + (gamma - 1.0) ** 2 + (beta - 1.0) ** 2
    return 1.0 - float(np.sqrt(term))


def pbias(obs: ArrayLike, sim: ArrayLike) -> float:
    """Percent bias.

    ``PBIAS = 100 · Σ(obs - sim) / Σ(obs)``  (percent, signed)

    0 = no bias. Positive = model underestimates. Negative = model
    overestimates. Moriasi 2015 classifies by absolute value.
    """
    obs_a, sim_a = _align(obs, sim)
    denom = float(np.sum(obs_a))
    if denom == 0.0:
        raise ValueError("Σ(obs) is zero; PBIAS is undefined")
    return 100.0 * float(np.sum(obs_a - sim_a)) / denom


def r_squared(obs: ArrayLike, sim: ArrayLike) -> float:
    """Coefficient of determination (squared Pearson correlation).

    Range: ``[0, 1]``. 1 = obs and sim are perfectly linearly related
    (including affine transforms). R² = 1 does not imply unbiased sim —
    pair with NSE or PBIAS for completeness.
    """
    obs_a, sim_a = _align(obs, sim)
    obs_c = obs_a - obs_a.mean()
    sim_c = sim_a - sim_a.mean()
    denom = float(np.sqrt(np.sum(obs_c**2) * np.sum(sim_c**2)))
    if denom == 0.0:
        raise ValueError("obs or sim has zero variance; R² is undefined")
    r = float(np.sum(obs_c * sim_c) / denom)
    return r * r


def p_factor(obs: ArrayLike, sim_lower: ArrayLike, sim_upper: ArrayLike) -> float:
    """Fraction of observations bracketed by an uncertainty band.

    ``P-factor = #{obs_i ∈ [lower_i, upper_i]} / N``

    Range: ``[0, 1]``. SWAT-CUP convention targets ``≥ 0.7`` for flow,
    ``≥ 0.6`` for sediment/nutrients. Pair with :func:`r_factor` — a
    high P-factor with a wide band is not evidence of skill.
    """
    obs_a, lo_a, up_a = _align3(obs, sim_lower, sim_upper)
    inside = (obs_a >= lo_a) & (obs_a <= up_a)
    return float(inside.sum()) / float(obs_a.size)


def r_factor(obs: ArrayLike, sim_lower: ArrayLike, sim_upper: ArrayLike) -> float:
    """Average uncertainty band width normalized by σ(obs).

    ``R-factor = mean(upper - lower) / σ(obs)``

    Range: ``[0, ∞)``. SWAT-CUP convention targets ``≤ 1.5``. Lower =
    tighter bands. Diverges when obs has zero variance.
    """
    obs_a, lo_a, up_a = _align3(obs, sim_lower, sim_upper)
    obs_std = float(obs_a.std(ddof=0))
    if obs_std == 0.0:
        raise ValueError("obs has zero variance; R-factor is undefined")
    return float(np.mean(up_a - lo_a)) / obs_std


@dataclass(frozen=True)
class BandFactors:
    """The p-factor and r-factor of an uncertainty band, as the Evaluation shows them.

    ``n`` counts the dates used: those with the observed value and both
    limits. A factor is ``None`` when it is undefined there, and ``note``
    says why in words a screen can show.
    """

    p_factor: float | None
    r_factor: float | None
    n: int
    note: str | None


def band_factors(obs: ArrayLike, lower: ArrayLike, upper: ArrayLike) -> BandFactors:
    """:func:`p_factor` and :func:`r_factor` over the dates where both are defined.

    Unlike the two functions, it never raises on the data: a date missing
    the observed value or a limit is left out, and a factor that cannot be
    computed comes back as ``None`` with the reason. The r-factor divides
    the band's mean width by the population standard deviation of the
    observed (divisor ``n``, as :func:`r_factor`); with an observed flow
    that does not vary the p-factor is still given. Fewer than 2 dates,
    a lower limit above the upper one, or an infinite value leave both
    undefined.
    """
    obs_a = np.asarray(obs, dtype=float).ravel()
    lo_a = np.asarray(lower, dtype=float).ravel()
    up_a = np.asarray(upper, dtype=float).ravel()
    if not (obs_a.shape == lo_a.shape == up_a.shape):
        raise ValueError(
            "obs, lower and upper must share the same shape; "
            f"got {obs_a.shape}, {lo_a.shape}, {up_a.shape}"
        )
    if np.isinf(obs_a).any() or np.isinf(lo_a).any() or np.isinf(up_a).any():
        return BandFactors(None, None, 0, "a flow or a band limit is not finite")
    valid = ~(np.isnan(obs_a) | np.isnan(lo_a) | np.isnan(up_a))
    obs_v, lo_v, up_v = obs_a[valid], lo_a[valid], up_a[valid]
    n = int(obs_v.size)
    if n < 2:
        note = "fewer than 2 dates with the observed flow and both band limits"
        return BandFactors(None, None, n, note)
    inverted = int((lo_v > up_v).sum())
    if inverted:
        dates = "date" if inverted == 1 else "dates"
        note = f"the band's lower limit is above its upper limit on {inverted} {dates}"
        return BandFactors(None, None, n, note)
    p = p_factor(obs_v, lo_v, up_v)
    if float(obs_v.std(ddof=0)) == 0.0:
        return BandFactors(p, None, n, "the observed flow does not vary: no r-factor")
    return BandFactors(p, r_factor(obs_v, lo_v, up_v), n, None)


# --- Moriasi 2015 classification ---------------------------------------------
#
# Thresholds per Moriasi, Gitau, Pai and Daggupati (2015), "Hydrologic and
# water quality models: performance measures and evaluation criteria",
# Transactions of the ASABE 58(6): 1763-1785, Table 9 ("Final performance
# evaluation criteria for recommended statistical performance measures for
# watershed- and field-scale models"), watershed-scale rows, p. 1777.
# Checked on 2026-10-28 against the authors' copy of the paper:
# https://web.ics.purdue.edu/~mgitau/pdf/Moriasi%20et%20al%202015.pdf
# (the abstract states the same satisfactory bounds).
#
# Each entry is a (very_good, good, satisfactory) triple of bounds. For
# NSE and R2 the table writes "Very Good: x > vg; Good: g < x <= vg;
# Satisfactory: s < x <= g; Not Satisfactory: x <= s". For PBIAS it writes
# "Very Good: |x| < vg; Good: vg <= |x| < g; Satisfactory: g <= |x| < s;
# Not Satisfactory: |x| >= s" (the abstract has "PBIAS <= +-15%" for
# flow; the table, used here, puts 15 in Not Satisfactory).
#
# Temporal scale (Table 9 column "Temporal Scale"): flow rows hold for
# daily, monthly and annual (D-M-A) series; the sediment NSE and R2 rows
# are monthly (M) only; the sediment PBIAS row is D-M-A. classify()
# enforces this when the caller passes ``time_step`` and skips the check
# when it is left at None. Table 9 footnote [b]: "flow" covers stream
# flow, surface runoff, base flow and tile flow.
#
# Only streamflow and sediment are shipped. Nitrogen, phosphorus, and
# the KGE metric are intentionally deferred: their thresholds vary by
# constituent and by publication, and adding them should happen
# alongside the diagnostic rule that consumes them, not here.

_THRESHOLDS_MORIASI_2015: dict[tuple[MetricName, Constituent], tuple[float, float, float]] = {
    # streamflow, D-M-A for every metric
    ("NSE", "streamflow"): (0.80, 0.70, 0.50),
    ("R2", "streamflow"): (0.85, 0.75, 0.60),
    ("PBIAS", "streamflow"): (5.0, 10.0, 15.0),
    # sediment: NSE and R2 monthly, PBIAS D-M-A
    ("NSE", "sediment"): (0.80, 0.70, 0.45),
    ("R2", "sediment"): (0.80, 0.65, 0.40),
    ("PBIAS", "sediment"): (10.0, 15.0, 20.0),
}

_ALL_TIME_STEPS: frozenset[TimeStep] = frozenset({"daily", "monthly", "annual"})

# Table 9 "Temporal Scale" column per row: D-M-A, or M only.
_TIME_STEPS_MORIASI_2015: dict[tuple[MetricName, Constituent], frozenset[TimeStep]] = {
    ("NSE", "streamflow"): _ALL_TIME_STEPS,
    ("R2", "streamflow"): _ALL_TIME_STEPS,
    ("PBIAS", "streamflow"): _ALL_TIME_STEPS,
    ("NSE", "sediment"): frozenset({"monthly"}),
    ("R2", "sediment"): frozenset({"monthly"}),
    ("PBIAS", "sediment"): _ALL_TIME_STEPS,
}


def classify(
    metric: MetricName,
    value: float,
    *,
    constituent: Constituent = "streamflow",
    time_step: TimeStep | None = None,
    version: Literal["2015"] = "2015",
) -> Classification:
    """Map a metric value to a Moriasi performance rating.

    Parameters
    ----------
    metric
        One of ``"NSE"``, ``"KGE"``, ``"PBIAS"``, ``"R2"``.
    value
        The computed metric value. For PBIAS, the sign is ignored
        (classification is on absolute value). Must be finite.
    constituent
        ``"streamflow"`` (default) or ``"sediment"``. Nitrogen and
        phosphorus are not yet implemented; add them alongside the
        diagnostic rule that cites them.
    time_step
        ``"daily"``, ``"monthly"`` or ``"annual"``: the time step of the
        series the metric was computed on. Moriasi et al. (2015) Table 9
        rates streamflow at all three steps and sediment PBIAS too, but
        sediment NSE and R2 at the monthly step only, so a daily or
        annual sediment NSE or R2 raises ``ValueError``. ``None`` (the
        default) skips the check and rates against the row as given.
    version
        Only ``"2015"`` is supported in this release.

    Raises
    ------
    NotImplementedError
        For KGE (no canonical threshold table) or for nitrogen /
        phosphorus constituents.
    ValueError
        For unknown metric / constituent / time step / version labels,
        for a time step the Table 9 row does not cover, or for a NaN or
        infinite ``value`` (an undefined metric has no rating).
    """
    if version != "2015":
        raise ValueError(f"unsupported Moriasi version: {version!r} (expected '2015')")
    if metric == "KGE":
        raise NotImplementedError(
            "Moriasi 2015 does not tabulate KGE thresholds; classify KGE against "
            "a source-cited rule in the calling code rather than here"
        )
    if constituent in ("nitrogen", "phosphorus"):
        raise NotImplementedError(
            f"constituent={constituent!r} thresholds are not supported yet; they "
            "will be added once verified against Moriasi 2015 Table 9"
        )
    key = (metric, constituent)
    if key not in _THRESHOLDS_MORIASI_2015:
        raise ValueError(
            f"no Moriasi 2015 threshold for metric={metric!r}, constituent={constituent!r}"
        )
    if time_step is not None:
        if time_step not in _ALL_TIME_STEPS:
            raise ValueError(
                f"unknown time_step: {time_step!r} (expected 'daily', 'monthly' or 'annual')"
            )
        allowed = _TIME_STEPS_MORIASI_2015[key]
        if time_step not in allowed:
            steps = ", ".join(sorted(allowed))
            raise ValueError(
                f"Moriasi 2015 Table 9 rates {constituent} {metric} at the {steps} time step "
                f"only; got time_step={time_step!r}"
            )
    if not math.isfinite(value):
        raise ValueError(f"{metric} value {value!r} is not finite; it has no Moriasi rating")
    vg_min, good_min, sat_min = _THRESHOLDS_MORIASI_2015[key]
    compare = abs(value) if metric == "PBIAS" else value
    if metric == "PBIAS":
        # PBIAS: smaller |value| is better; boundaries are upper exclusive.
        if compare < vg_min:
            return "very_good"
        if compare < good_min:
            return "good"
        if compare < sat_min:
            return "satisfactory"
        return "unsatisfactory"
    # NSE, R²: larger value is better; boundaries are lower exclusive.
    if compare > vg_min:
        return "very_good"
    if compare > good_min:
        return "good"
    if compare > sat_min:
        return "satisfactory"
    return "unsatisfactory"
