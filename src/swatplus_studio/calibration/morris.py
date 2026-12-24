"""Morris screening by LH-OAT, and the Morris-stratified range narrowing.

Ports of the user's HMSCal R code (``R/lhoat_engine.R``,
``R/morris_classify.R``, ``R/param_inherit.R``):

* :func:`lhoat_trajectories` (``generate_lhoat_trajectories``): ``r``
  trajectories of ``p + 1`` points in the unit hypercube. Each starts at
  a random point (``randomLHS(1, p)`` draws one uniform point) and moves
  one parameter at a time, in the parameters' order, by ``+delta`` when
  the coordinate stays at most ``1 - delta`` before the move, else by
  ``-delta``. ``r (p + 1)`` runs in all.
* :func:`elementary_effects` (``calc_ee``): per step, the change of each
  metric over the change of the one normalized coordinate that moved; a
  step that moved no coordinate or several, or a failed run, gives no
  effect.
* :func:`morris_indices` (``compute_sensitivity``): ``mu_star`` (the mean
  absolute effect) and ``sigma`` (their sample standard deviation, as
  R's ``sd``) per parameter and metric.
* :func:`classify` (``classify_morris``): "High importance +
  interaction" when ``mu_star`` and ``sigma`` are above their means over
  the parameters (HMSCal's ``mu_med`` and ``sigma_med`` are means),
  "High importance" when only ``mu_star`` is, else "Low importance".
* :func:`narrow_ranges` (``calc_new_ranges``): quantiles of the accepted
  runs' values by class, Q5-Q95, Q10-Q90 and Q25-Q75 ("Not screened"
  Q5-Q95), with R's type-8 quantile (numpy ``median_unbiased``), rounded
  to three decimals.
* :func:`auto_drop` (``compute_auto_drop``): parameters whose
  ``mu_star`` is at or below a threshold, except protected ones.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from itertools import pairwise
from typing import Final

import numpy as np
import pandas as pd

from swatplus_studio.runner.sampling import ParameterRange

HIGH_INTERACTION: Final = "High importance + interaction"
HIGH: Final = "High importance"
LOW: Final = "Low importance"
NOT_SCREENED: Final = "Not screened"
GROUPS: Final = (HIGH_INTERACTION, HIGH, LOW, NOT_SCREENED)
QUANTILES: Final = {
    HIGH_INTERACTION: (0.05, 0.95),
    HIGH: (0.10, 0.90),
    LOW: (0.25, 0.75),
    NOT_SCREENED: (0.05, 0.95),
}
TRAJECTORY: Final = "trajectory"
STEP: Final = "step"


def lhoat_trajectories(
    keys: Sequence[str], r: int, *, delta: float = 0.2, rng: np.random.Generator
) -> pd.DataFrame:
    """The unit-space design: one row per run, columns ``keys`` + ``trajectory`` + ``step``."""
    if r < 1 or not keys:
        raise ValueError("need at least one trajectory and one parameter")
    if not 0 < delta < 1:
        raise ValueError(f"delta must be between 0 and 1, got {delta:g}")
    p = len(keys)
    rows = []
    for trajectory in range(1, r + 1):
        point = rng.random(p)
        rows.append([*point, trajectory, 0])
        for j in range(p):
            point = point.copy()
            point[j] = point[j] + delta if point[j] <= 1 - delta else point[j] - delta
            rows.append([*point, trajectory, j + 1])
    design = pd.DataFrame(rows, columns=[*keys, TRAJECTORY, STEP])
    return design.astype({TRAJECTORY: int, STEP: int})


def scale(design: pd.DataFrame, ranges: Sequence[ParameterRange]) -> list[dict[str, float]]:
    """The parameter sets of a unit-space design, one per row, keyed by parameter key."""
    sets = []
    for row in design.itertuples(index=False):
        values = row._asdict()
        sets.append({r.key: r.min + float(values[r.key]) * (r.max - r.min) for r in ranges})
    return sets


def elementary_effects(
    design: pd.DataFrame, metrics: pd.DataFrame, keys: Sequence[str]
) -> pd.DataFrame:
    """Effects per trajectory step: ``trajectory, step, parameter, metric, delta_x, delta_y, ee``.

    ``metrics`` has one row per design row, in the same order, and one
    column per metric (NaN for a failed run).
    """
    if len(metrics) != len(design):
        raise ValueError(f"{len(metrics)} metric rows for {len(design)} design rows")
    values = design[list(keys)].to_numpy(dtype=float)
    scores = metrics.to_numpy(dtype=float)
    rows: list[tuple[object, ...]] = []
    for _, group in design.groupby(TRAJECTORY, sort=True):
        order = group.sort_values(STEP).index.to_numpy()
        for prev, curr in pairwise(order):
            moved = ~np.isclose(values[curr], values[prev], rtol=0, atol=1.5e-8)
            single = int(moved.sum()) == 1
            j = int(np.flatnonzero(moved)[0]) if single else -1
            for m, metric in enumerate(metrics.columns):
                if not single:
                    rows.append(
                        (
                            design.at[curr, TRAJECTORY],
                            design.at[curr, STEP],
                            None,
                            metric,
                            np.nan,
                            np.nan,
                            np.nan,
                        )
                    )
                    continue
                dx = values[curr, j] - values[prev, j]
                dy = scores[curr, m] - scores[prev, m]
                ee = dy / dx if dx != 0 and not np.isnan(dy) else np.nan
                rows.append(
                    (
                        design.at[curr, TRAJECTORY],
                        design.at[curr, STEP],
                        keys[j],
                        metric,
                        dx,
                        dy,
                        ee,
                    )
                )
    return pd.DataFrame(
        rows, columns=[TRAJECTORY, STEP, "parameter", "metric", "delta_x", "delta_y", "ee"]
    )


def morris_indices(effects: pd.DataFrame) -> pd.DataFrame:
    """``parameter, metric, mu_star, sigma, n_ee``, by metric and decreasing ``mu_star``."""
    valid = effects.dropna(subset=["parameter"])
    grouped = valid.groupby(["parameter", "metric"])["ee"]
    table = pd.DataFrame(
        {
            "mu_star": grouped.apply(
                lambda e: float(np.nanmean(np.abs(e))) if e.notna().any() else np.nan
            ),
            "sigma": grouped.std(ddof=1),
            "n_ee": grouped.count(),
        }
    ).reset_index()
    return table.sort_values(["metric", "mu_star"], ascending=[True, False], ignore_index=True)


def classify(ranking: pd.DataFrame) -> pd.DataFrame:
    """Add the Morris ``group`` to one metric's ``parameter, mu_star, sigma`` rows.

    A parameter whose ``sigma`` is missing (fewer than two effects) is
    "Low importance", as R's ``case_when`` treats the missing comparison.
    """
    mu_cut = ranking["mu_star"].mean(skipna=True)
    sigma_cut = ranking["sigma"].mean(skipna=True)
    high = ranking["mu_star"] > mu_cut
    interacting = ranking["sigma"] > sigma_cut
    calm = ranking["sigma"] <= sigma_cut
    group = np.where(high & interacting, HIGH_INTERACTION, np.where(high & calm, HIGH, LOW))
    return ranking.assign(group=group)


def narrow_ranges(
    accepted: pd.DataFrame,
    groups: Mapping[str, str],
    keys: Sequence[str],
    *,
    quantiles: Mapping[str, tuple[float, float]] | None = None,
) -> pd.DataFrame:
    """New ranges from the accepted runs' values (one column per key), by Morris group.

    Columns ``parameter, group, n_runs, post_min, post_max, q_low,
    q_high, new_min, new_max, median``, ordered by group and then by
    decreasing new width, as HMSCal's ``inherited_ranges`` files.
    ``quantiles`` replaces the interval of some groups (fractions, 0 to 1);
    the others keep :data:`QUANTILES`.
    """
    intervals = {**QUANTILES, **(quantiles or {})}
    if accepted.empty:
        raise ValueError("no accepted runs to narrow the ranges from")
    rows = []
    for key in keys:
        values = accepted[key].dropna().to_numpy(dtype=float)
        group = groups.get(key, NOT_SCREENED)
        q_low, q_high = intervals[group]
        low, high = np.quantile(values, [q_low, q_high], method="median_unbiased")
        rows.append(
            {
                "parameter": key,
                "group": group,
                "n_runs": int(values.size),
                "post_min": round(float(values.min()), 3),
                "post_max": round(float(values.max()), 3),
                "q_low": q_low,
                "q_high": q_high,
                "new_min": round(float(low), 3),
                "new_max": round(float(high), 3),
                "median": round(float(np.median(values)), 3),
            }
        )
    table = pd.DataFrame(rows)
    table["_order"] = table["group"].map({g: i for i, g in enumerate(GROUPS)})
    table["_width"] = table["new_max"] - table["new_min"]
    table = table.sort_values(["_order", "_width"], ascending=[True, False], kind="stable")
    return table.drop(columns=["_order", "_width"]).reset_index(drop=True)


def narrowed(ranges: Sequence[ParameterRange], table: pd.DataFrame) -> list[ParameterRange]:
    """``ranges`` with the ``new_min`` / ``new_max`` of :func:`narrow_ranges` (same keys)."""
    new = table.set_index("parameter")
    result = []
    for r in ranges:
        low, high = float(new.at[r.key, "new_min"]), float(new.at[r.key, "new_max"])
        if not low < high:
            raise ValueError(f"{r.key}: the accepted runs leave no range ({low:g} to {high:g})")
        result.append(r.model_copy(update={"min": low, "max": high}))
    return result


def auto_drop(
    ranking: pd.DataFrame, threshold: float | None, protect: Collection[str] = ()
) -> list[str]:
    """Parameters of one metric's ranking with ``mu_star <= threshold``, protected ones kept."""
    if threshold is None:
        return []
    chosen = ranking[(ranking["mu_star"] <= threshold) & ~ranking["parameter"].isin(list(protect))]
    return list(chosen["parameter"])


__all__ = [
    "GROUPS",
    "HIGH",
    "HIGH_INTERACTION",
    "LOW",
    "NOT_SCREENED",
    "QUANTILES",
    "auto_drop",
    "classify",
    "elementary_effects",
    "lhoat_trajectories",
    "morris_indices",
    "narrow_ranges",
    "narrowed",
    "scale",
]
