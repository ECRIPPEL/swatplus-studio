"""Hydrological signature metrics: runoff coefficient and baseflow index.

Ported from HMSCal (``swatplus-hmscal``, the R framework for hierarchical
multiscale calibration of SWAT+; DOI 10.5281/zenodo.19793606), files
``R/metrics.R``, ``R/bfi_eckhardt.R`` and ``R/baseflow_comparison.R``,
and from the estimator script that produced HMSCal's
``data/bfi_targets.csv`` (``bfi_collischonn_backward.R``, whose helpers
``bfi_collischonn_1990s_validation.R`` copies verbatim; neither ships
with HMSCal). Each function names the R function it mirrors and keeps
its arithmetic in the same order, so results match R to rounding.

HMSCal accepts a parameter set when two signatures match:

* the runoff coefficient ``RC = Q_total / P``
  (:func:`runoff_coefficient`, scored by :func:`obj_rc`);
* the baseflow index at several gauges (scored by :func:`obj_bfi_mdae`).
  The observed side, :func:`observed_bfi`, applies the Eckhardt (2005)
  filter to the observed daily flow, with the recession constant ``a``
  from a Vogel and Kroll (1996) recession analysis and ``BFImax`` from
  the Collischonn and Fan (2013) q90/q50 regression. The simulated side,
  :func:`aquifer_bfi`, is the SWAT+ aquifer-to-channel discharge over
  the aquifers upstream of the gauge divided by the channel discharge.

Conventions follow :mod:`swatplus_studio.metrics`: pure functions over
:class:`numpy.typing.ArrayLike`; NaN marks a missing value; an infinite
value raises ``ValueError``, and so does an undefined result where the R
code returns ``NA``. A negative discharge is treated as missing, as the
HMSCal readers do. Callers select the time window (for example the
calibration decade) and the gauge's upstream aquifers before calling;
these functions read neither dates nor model topology.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
from numpy.typing import ArrayLike

__all__ = [
    "ObservedBFI",
    "aquifer_bfi",
    "bfi_max_from_q90_q50",
    "eckhardt_baseflow",
    "eckhardt_bfi",
    "flow_to_depth_mm",
    "obj_bfi_mdae",
    "obj_rc",
    "observed_bfi",
    "q90_q50_ratio",
    "recession_constant",
    "runoff_coefficient",
]

FloatArray = npt.NDArray[np.float64]

# HMSCal converts discharge to annual volumes with 365-day years
# (R/metrics.R calc_obj_rc, R/baseflow_comparison.R
# compute_baseflow_comparison). 1 mm of water over 1 ha is 10 m³.
_SECONDS_PER_DAY = 86400.0
_DAYS_PER_YEAR = 365.0
_M3_PER_MM_HA = 10.0

# Minimum sample sizes hard-coded in the estimator script
# (bfi_collischonn_backward.R: estimar_a, q90_q50, processa).
_MIN_DAYS_RECESSION = 100
_MIN_RECESSION_POINTS = 10
_MIN_DAYS_QUANTILES = 100
_MIN_DAYS_OBSERVED_BFI = 365

# Collischonn and Fan (2013) regression as coded in bfimax_q9050().
_CF_SLOPE = 0.8344
_CF_INTERCEPT = 0.2146
_CF_CAP = 0.999


def _series(name: str, values: ArrayLike) -> FloatArray:
    """Cast to a 1-D float array (a scalar becomes length 1); reject ±inf."""
    arr = np.atleast_1d(np.asarray(values, dtype=float))
    if arr.ndim != 1:
        raise ValueError(f"{name} must be a 1-D array; got {arr.ndim}-D")
    if np.isinf(arr).any():
        raise ValueError(f"{name} contains infinite values; metrics need finite inputs")
    return arr


def _finite(name: str, value: float) -> float:
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f"{name}={value!r} is not finite")
    return value


def _missing_flow(q: FloatArray) -> npt.NDArray[np.bool_]:
    """NaN or negative discharge: missing, as the HMSCal readers treat it."""
    return np.isnan(q) | (q < 0.0)


def _check_filter_parameters(a: float, bfi_max: float) -> tuple[float, float]:
    a = _finite("a", a)
    bfi_max = _finite("bfi_max", bfi_max)
    if not 0.0 < a < 1.0:
        raise ValueError(f"recession constant a={a!r} must lie in (0, 1)")
    if not 0.0 < bfi_max <= 1.0:
        raise ValueError(f"bfi_max={bfi_max!r} must lie in (0, 1]")
    return a, bfi_max


def _check_min_days(min_days: int) -> None:
    if min_days < 1:
        raise ValueError(f"min_days must be at least 1; got {min_days}")


def _quantile_type7(x: FloatArray, prob: float) -> float:
    """R ``quantile(x, prob)`` (type 7), with R's own interpolation formula."""
    xs = np.sort(x)
    index = 1.0 + (xs.size - 1) * prob
    lo = math.floor(index)
    hi = math.ceil(index)
    q_lo = float(xs[lo - 1])
    q_hi = float(xs[hi - 1])
    if index > lo and q_hi != q_lo:
        h = index - lo
        return (1.0 - h) * q_lo + h * q_hi
    return q_lo


# --- Runoff coefficient -------------------------------------------------------


def flow_to_depth_mm(
    mean_flow_m3s: float, area_ha: float, *, days: float = _DAYS_PER_YEAR
) -> float:
    """Convert a mean discharge to a water depth over a drainage area.

    ``depth_mm = Q_m3s · 86400 · days / (area_ha · 10)``

    With the default ``days=365`` this is the mm/yr runoff depth HMSCal
    derives from the annual-average outlet discharge before dividing by
    precipitation (R/metrics.R, ``calc_obj_rc``:
    ``flo_out_m3s * 86400 * 365 / (basin_area_ha * 10)``). ``area_ha``
    is the contributing area upstream of the outlet; HMSCal sums the
    areas of the upstream aquifers.
    """
    mean_flow_m3s = _finite("mean_flow_m3s", mean_flow_m3s)
    area_ha = _finite("area_ha", area_ha)
    days = _finite("days", days)
    if area_ha <= 0.0:
        raise ValueError(f"area_ha must be positive; got {area_ha!r}")
    if days <= 0.0:
        raise ValueError(f"days must be positive; got {days!r}")
    return mean_flow_m3s * _SECONDS_PER_DAY * days / (area_ha * _M3_PER_MM_HA)


def runoff_coefficient(q_total: ArrayLike, precip: ArrayLike) -> float:
    """Runoff coefficient ``RC = Σ Q_total / Σ P`` (dimensionless).

    Mirrors R/metrics.R, ``calc_obj_rc`` (``rto_q = Q_TOTAL_sim / P_sim``),
    which divides two annual-average scalars in mm/yr. Here either
    argument may also be a series (for example yearly totals); both must
    then have the same shape, they are summed over the pairs where
    neither is NaN, and the ratio of the sums is returned. ``q_total``
    and ``precip`` must share one depth unit (mm over the same area) and
    one period; use :func:`flow_to_depth_mm` to turn an outlet discharge
    into a depth first.

    Raises ``ValueError`` when ``Σ P <= 0`` (R would return Inf or NaN).
    """
    q_arr = _series("q_total", q_total)
    p_arr = _series("precip", precip)
    if q_arr.shape != p_arr.shape:
        raise ValueError(
            f"q_total and precip must have the same shape; got {q_arr.shape} vs {p_arr.shape}"
        )
    valid = ~(np.isnan(q_arr) | np.isnan(p_arr))
    if not valid.any():
        raise ValueError("no valid q_total/precip pairs after dropping NaNs")
    p_sum = float(np.sum(p_arr[valid]))
    if p_sum <= 0.0:
        raise ValueError(f"total precipitation is {p_sum!r}; RC needs a positive total")
    return float(np.sum(q_arr[valid])) / p_sum


def obj_rc(rc_obs: float, rc_sim: float) -> float:
    """HMSCal runoff-coefficient objective ``obj_rc = |RC_sim - RC_obs|``.

    Mirrors R/metrics.R, ``calc_obj_rc`` (``obj_rc = abs(rto_q -
    rc_target)``), computed inline there rather than as a separate R
    function. HMSCal accepts a run when ``obj_rc`` is at most the
    iteration's ``threshold_obj_rc``.
    """
    return abs(_finite("rc_sim", rc_sim) - _finite("rc_obs", rc_obs))


# --- Eckhardt (2005) filter -------------------------------------------------


def eckhardt_baseflow(q: ArrayLike, a: float, bfi_max: float) -> FloatArray:
    """Baseflow series from the Eckhardt (2005) recursive digital filter.

    ``b[t] = ((1 - BFImax) · a · b[t-1] + (1 - a) · BFImax · Q[t]) / (1 - a · BFImax)``

    then clipped to ``0 <= b[t] <= Q[t]``. Mirrors R/bfi_eckhardt.R,
    ``eckhardt_forward``:

    * no warm-up: the filter starts on the first day with
      ``b[0] = BFImax · Q[0]`` (clipped the same way);
    * a missing day (NaN) sets the filter state to 0, so the recursion
      restarts from zero after a gap.

    Two deviations from the R function, both outside its normal use: a
    missing day yields NaN in the returned series where R writes 0 (the
    recursion is the same, and :func:`eckhardt_bfi` excludes those days
    either way), and a negative discharge is treated as missing where R
    would clip the baseflow to that negative value and carry it into the
    next day. A length-1 series returns ``[BFImax · Q[0]]``; R's
    ``for (t in 2:n)`` loop fails on it.

    ``a`` must lie in ``(0, 1)`` and ``bfi_max`` in ``(0, 1]``, the
    filter's parameter domain (R only checks ``1 - a · BFImax > 0``).
    Units follow ``q``.
    """
    q_arr = _series("q", q)
    a, bfi_max = _check_filter_parameters(a, bfi_max)
    out = np.full(q_arr.shape, np.nan)
    missing = _missing_flow(q_arr)
    c_prev = (1.0 - bfi_max) * a
    c_flow = (1.0 - a) * bfi_max
    denom = 1.0 - a * bfi_max
    prev = 0.0
    for t, (q_t, gap) in enumerate(zip(q_arr.tolist(), missing.tolist(), strict=True)):
        if gap:
            prev = 0.0
            continue
        b = q_t * bfi_max if t == 0 else (c_prev * prev + c_flow * q_t) / denom
        b = min(max(b, 0.0), q_t)
        out[t] = b
        prev = b
    return out


def eckhardt_bfi(q: ArrayLike, a: float, bfi_max: float, *, min_days: int = 365) -> float:
    """Baseflow index ``Σ b / Σ Q`` from the Eckhardt filter.

    Mirrors R/bfi_eckhardt.R, ``compute_bfi_one``, without its date
    window (pass the window's daily discharge). The filter runs over the
    whole series, gaps included (see :func:`eckhardt_baseflow`), and both
    sums skip missing days. HMSCal uses this on simulated discharge as a
    diagnostic (``sim_source: "eckhardt"``); its acceptance criterion
    uses :func:`aquifer_bfi` instead.

    Raises ``ValueError`` where R returns ``NA``: fewer than ``min_days``
    valid days (R default 365), or a non-positive discharge total.
    """
    _check_min_days(min_days)
    q_arr = _series("q", q)
    valid = ~_missing_flow(q_arr)
    n_valid = int(valid.sum())
    if n_valid < min_days:
        raise ValueError(f"only {n_valid} valid days; BFI needs at least min_days={min_days}")
    baseflow = eckhardt_baseflow(q_arr, a, bfi_max)
    q_sum = float(np.sum(q_arr[valid]))
    if q_sum <= 0.0:
        raise ValueError("total discharge over the valid days is zero; BFI is undefined")
    return float(np.sum(baseflow[valid])) / q_sum


# --- Filter parameters from observed flow -----------------------------------


def recession_constant(
    q: ArrayLike,
    *,
    min_length: int = 10,
    skip_fraction: float = 0.30,
    ratio_min: float = 0.50,
    ratio_max: float = 1.00,
) -> float:
    """Recession constant ``a`` from a Vogel and Kroll (1996) analysis.

    Mirrors ``estimar_a`` in the estimator script behind HMSCal's
    ``bfi_targets.csv`` (``bfi_collischonn_backward.R``), returning its
    ``a_reg``, the value HMSCal uses as ``a``:

    1. drop missing days, keeping the remaining days in order;
    2. find runs of strictly decreasing flow at least ``min_length`` days
       long (days counted after the peak);
    3. in each run, counting the peak day, skip the first
       ``floor(skip_fraction · (run length + 1))`` days (the quickflow
       tail), then pair each kept day with the next one;
    4. keep pairs with both flows positive and
       ``ratio_min <= Q[t+1] / Q[t] <= ratio_max``;
    5. fit ``Q[t+1] = a · Q[t]`` by least squares through the origin.

    The defaults are the script's (it cites Eckhardt 2008 for
    ``min_length=10`` and ``skip_fraction=0.3``). As in R, step 1 joins
    the days on either side of a gap, so a run can span one.

    Raises ``ValueError`` where R returns ``NA``: fewer than 100 valid
    days, or fewer than 10 recession pairs after step 4.
    """
    if min_length < 1:
        raise ValueError(f"min_length must be at least 1; got {min_length}")
    if not 0.0 <= skip_fraction < 1.0:
        raise ValueError(f"skip_fraction must lie in [0, 1); got {skip_fraction!r}")
    if not 0.0 < ratio_min <= ratio_max:
        raise ValueError(
            f"need 0 < ratio_min <= ratio_max; got ratio_min={ratio_min!r}, ratio_max={ratio_max!r}"
        )
    q_arr = _series("q", q)
    flow = q_arr[~_missing_flow(q_arr)]
    if flow.size < _MIN_DAYS_RECESSION:
        raise ValueError(
            f"only {flow.size} valid days; the recession analysis needs at least "
            f"{_MIN_DAYS_RECESSION}"
        )
    falling = np.zeros(flow.size, dtype=bool)
    falling[1:] = flow[1:] < flow[:-1]
    edges = np.diff(falling.astype(np.int8), prepend=np.int8(0), append=np.int8(0))
    starts = np.flatnonzero(edges == 1)
    ends = np.flatnonzero(edges == -1) - 1
    q_t_parts: list[FloatArray] = []
    q_next_parts: list[FloatArray] = []
    for start, end in zip(starts.tolist(), ends.tolist(), strict=True):
        if end - start + 1 < min_length:
            continue
        peak = start - 1
        first = peak + math.floor((end - peak + 1) * skip_fraction)
        if first < end:
            q_t_parts.append(flow[first:end])
            q_next_parts.append(flow[first + 1 : end + 1])
    if not q_t_parts:
        raise ValueError(f"no recession of at least min_length={min_length} days; a is undefined")
    q_t = np.concatenate(q_t_parts)
    q_next = np.concatenate(q_next_parts)
    positive = (q_t > 0.0) & (q_next > 0.0)
    q_t = q_t[positive]
    q_next = q_next[positive]
    ratio = q_next / q_t
    kept = (ratio >= ratio_min) & (ratio <= ratio_max)
    q_t = q_t[kept]
    q_next = q_next[kept]
    if q_t.size < _MIN_RECESSION_POINTS:
        raise ValueError(
            f"only {q_t.size} recession pairs after filtering; a needs at least "
            f"{_MIN_RECESSION_POINTS}"
        )
    return float(np.dot(q_t, q_next)) / float(np.dot(q_t, q_t))


def q90_q50_ratio(q: ArrayLike) -> float:
    """Low-flow ratio ``Q90 / Q50`` of a daily flow series.

    ``Q90`` is the flow exceeded 90 % of the time (the 10th percentile)
    and ``Q50`` the median, both over the positive, non-missing days with
    R's default (type 7) quantile. Mirrors ``q90_q50`` in the estimator
    script behind HMSCal's ``bfi_targets.csv``
    (``bfi_collischonn_backward.R``).

    Raises ``ValueError`` where R returns ``NA``: fewer than 100 positive
    days.
    """
    q_arr = _series("q", q)
    positive = q_arr[~np.isnan(q_arr) & (q_arr > 0.0)]
    if positive.size < _MIN_DAYS_QUANTILES:
        raise ValueError(
            f"only {positive.size} positive days; Q90/Q50 needs at least {_MIN_DAYS_QUANTILES}"
        )
    return _quantile_type7(positive, 0.10) / _quantile_type7(positive, 0.50)


def bfi_max_from_q90_q50(q90_q50: float) -> float:
    """Eckhardt ``BFImax`` from the Collischonn and Fan (2013) regression.

    ``BFImax = min(0.8344 · (Q90/Q50) + 0.2146, 0.999)``

    Mirrors ``bfimax_q9050`` in the estimator script behind HMSCal's
    ``bfi_targets.csv`` (``bfi_collischonn_backward.R``), which cites
    Collischonn and Fan (2013), Eq. 12. ``q90_q50`` must lie in ``(0, 1]``
    (see :func:`q90_q50_ratio`).
    """
    ratio = _finite("q90_q50", q90_q50)
    if not 0.0 < ratio <= 1.0:
        raise ValueError(f"q90_q50={ratio!r} must lie in (0, 1]")
    return min(_CF_SLOPE * ratio + _CF_INTERCEPT, _CF_CAP)


@dataclass(frozen=True, slots=True)
class ObservedBFI:
    """Result of :func:`observed_bfi`: the BFI target and its parameters."""

    bfi: float
    a: float
    bfi_max: float
    q90_q50: float
    n_days: int


def observed_bfi(q: ArrayLike) -> ObservedBFI:
    """Observed baseflow index as HMSCal's ``bfi_targets.csv`` defines it.

    Mirrors ``processa`` in the estimator script
    (``bfi_collischonn_backward.R``, the ``bfi_q9050`` branch; the same
    steps as ``bfi_collischonn_1990s_validation.R``):

    1. drop missing days and keep the rest in order (unlike
       :func:`eckhardt_bfi`, which keeps gaps in the series);
    2. ``a`` from :func:`recession_constant` (defaults);
    3. ``BFImax`` from :func:`bfi_max_from_q90_q50` of
       :func:`q90_q50_ratio`;
    4. ``BFI = Σ b / Σ Q`` with ``b`` from :func:`eckhardt_baseflow`
       over the series of step 1, with no warm-up.

    Pass the daily discharge of the target window (HMSCal used
    1980-1989 for calibration and 1990-1999 for validation). The result
    holds the CSV's ``bfi``, ``a`` and ``bfimax_q9050`` columns at full
    precision (the shipped CSV rounds them to four decimals).

    Raises ``ValueError`` where R returns ``NA``: fewer than 365 valid
    days, or any failure of steps 2 and 3.
    """
    q_arr = _series("q", q)
    flow = q_arr[~_missing_flow(q_arr)]
    if flow.size < _MIN_DAYS_OBSERVED_BFI:
        raise ValueError(
            f"only {flow.size} valid days; the observed BFI needs at least {_MIN_DAYS_OBSERVED_BFI}"
        )
    a = recession_constant(flow)
    ratio = q90_q50_ratio(flow)
    bfi_max = bfi_max_from_q90_q50(ratio)
    q_sum = float(np.sum(flow))
    if q_sum <= 0.0:
        raise ValueError("total discharge is zero; BFI is undefined")
    bfi = float(np.sum(eckhardt_baseflow(flow, a, bfi_max))) / q_sum
    return ObservedBFI(bfi=bfi, a=a, bfi_max=bfi_max, q90_q50=ratio, n_days=int(flow.size))


# --- Simulated BFI from SWAT+ fluxes ----------------------------------------


def aquifer_bfi(aqu_flo_cha: ArrayLike, aqu_area_ha: ArrayLike, channel_flow: ArrayLike) -> float:
    """Simulated BFI from the SWAT+ aquifer-to-channel partition.

    ``BFI_sim = Σ_i (flo_cha_i · area_i · 10) / (mean(Q) · 86400 · 365)``

    Mirrors R/baseflow_comparison.R, ``compute_baseflow_comparison``
    (column ``bfi_swat_internal_ch<id>``), the simulated side of HMSCal's
    BFI criterion (``sim_source: "swat_internal_bf"``). Numerator: the
    annual volume (m³/yr) the upstream aquifers discharge to channels;
    denominator: the annual volume (m³/yr) through the gauge channel.

    Parameters
    ----------
    aqu_flo_cha
        Annual-average aquifer-to-channel flow per aquifer, in mm/yr over
        the aquifer's own area (SWAT+ ``aquifer_aa`` column ``flo_cha``),
        one value per aquifer upstream of the gauge. HMSCal passes the
        floodplain aquifers that drain to the gauge channel or to any
        channel upstream of it; choosing them is the caller's job.
    aqu_area_ha
        Area of each of those aquifers, in ha, same shape.
    channel_flow
        Daily discharge at the gauge channel, in m³/s (SWAT+
        ``channel_sdmorph_day`` or ``channel_sd_day`` column
        ``flo_out``), or its mean as a scalar. Missing days are skipped.

    Raises ``ValueError`` where R returns ``NA`` or warns: no aquifers,
    a missing aquifer value, no valid discharge, or a non-positive mean
    discharge. Negative discharge is dropped as missing; R averages it.
    """
    flo = _series("aqu_flo_cha", aqu_flo_cha)
    area = _series("aqu_area_ha", aqu_area_ha)
    if flo.shape != area.shape:
        raise ValueError(
            f"aqu_flo_cha and aqu_area_ha must have the same shape; got {flo.shape} vs {area.shape}"
        )
    if flo.size == 0:
        raise ValueError("no upstream aquifers; the aquifer BFI is undefined")
    if np.isnan(flo).any() or np.isnan(area).any():
        raise ValueError("aqu_flo_cha and aqu_area_ha must not contain NaN")
    q_arr = _series("channel_flow", channel_flow)
    q_valid = q_arr[~_missing_flow(q_arr)]
    if q_valid.size == 0:
        raise ValueError("channel_flow has no valid values")
    aquifer_m3yr = float(np.dot(flo, area)) * _M3_PER_MM_HA
    channel_m3yr = float(np.mean(q_valid)) * _SECONDS_PER_DAY * _DAYS_PER_YEAR
    if channel_m3yr <= 0.0:
        raise ValueError("mean channel discharge is zero; the aquifer BFI is undefined")
    return aquifer_m3yr / channel_m3yr


def obj_bfi_mdae(bfi_obs: ArrayLike, bfi_sim: ArrayLike) -> float:
    """HMSCal multisite BFI objective: ``median_i |BFI_sim_i - BFI_obs_i|``.

    One value per gauge, in matching order. A gauge with NaN on either
    side is skipped, like R's ``median(r, na.rm = TRUE)``. Mirrors
    R/bfi_eckhardt.R, ``compute_bfi_multisite`` (column
    ``obj_bfi_mdae``), computed inline there rather than as a separate R
    function. HMSCal accepts a run when it is at most the iteration's
    ``threshold_obj_bfi``.

    Raises ``ValueError`` when no gauge has both values (R returns
    ``NA``).
    """
    obs = _series("bfi_obs", bfi_obs)
    sim = _series("bfi_sim", bfi_sim)
    if obs.shape != sim.shape:
        raise ValueError(
            f"bfi_obs and bfi_sim must have the same shape; got {obs.shape} vs {sim.shape}"
        )
    valid = ~(np.isnan(obs) | np.isnan(sim))
    if not valid.any():
        raise ValueError("no gauge has both BFI_obs and BFI_sim")
    return float(np.median(np.abs(sim[valid] - obs[valid])))
