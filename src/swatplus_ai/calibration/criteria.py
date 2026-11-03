"""The criteria of one calibration run: relative errors, fit terms, aggregate error, acceptance.

The user's HMSCal method with the changes decided for SWAT+ai:

* ``e_RC = |Q_sim - Q_obs| / Q_obs`` of the mean flow at an RC gauge (the
  outfall, usually), over the days both series have: the error of the
  long-term runoff coefficient, since precipitation is the same on both
  sides. With several RC gauges, their median.
* ``e_BFI``: the median over gauges of ``|BFI_sim - BFI_obs| / BFI_obs``.
* ``e_ET``: the median over subbasins of the same relative error of the
  mean monthly ET, over the months both series have.
* ``e_NSE = max(0, 1 - min(NSE, 1))`` and ``e_KGE`` likewise, at the fit
  gauges (their median), on monthly means or daily values.
* ``E_agg = e_RC + e_BFI + e_ET``, plus ``e_NSE + e_KGE`` at a monthly or
  daily step, with unit weights; a term without observed data is left
  out. Morris ranks the parameters on it.
* A run is accepted when each relative error is within its tolerance
  (20 % by default) and, at a monthly or daily step, NSE and KGE reach
  the minimum the iteration sets.

PBIAS is not a criterion: with relative errors, ``e_RC`` at the outfall
is the long-term PBIAS. Series are date-indexed pandas Series (daily
flow in m3/s) and frames ``subbasin, month, et_mm`` (monthly ET in mm).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field

from swatplus_ai.metrics import kling_gupta, nash_sutcliffe

Step = Literal["annual", "monthly", "daily"]


class Criteria(BaseModel):
    """The acceptance settings of one iteration."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    step: Step = "annual"
    rc_tolerance_pct: float = Field(default=20.0, gt=0)
    bfi_tolerance_pct: float = Field(default=20.0, gt=0)
    et_tolerance_pct: float = Field(default=20.0, gt=0)
    nse_min: float | None = None
    kge_min: float | None = None


@dataclass(frozen=True)
class RunScore:
    e_rc: float | None
    e_bfi: float | None
    e_et: float | None
    nse: float | None
    kge: float | None
    e_agg: float
    accepted: bool
    failed: tuple[str, ...]  # the criteria the run missed

    def as_row(self) -> dict[str, Any]:
        return {
            "e_rc": self.e_rc,
            "e_bfi": self.e_bfi,
            "e_et": self.e_et,
            "nse": self.nse,
            "kge": self.kge,
            "e_agg": self.e_agg,
            "accepted": self.accepted,
            "failed": " ".join(self.failed),
        }


def relative_error(sim: float, obs: float) -> float:
    """``|sim - obs| / obs``; the observed value must be positive."""
    if not obs > 0:
        raise ValueError(f"the observed value must be positive for a relative error, got {obs:g}")
    return abs(sim - obs) / obs


def fit_error(value: float) -> float:
    """``max(0, 1 - min(value, 1))``: the error term of an efficiency (NSE, KGE)."""
    return max(0.0, 1.0 - min(value, 1.0))


def paired(obs: pd.Series, sim: pd.Series) -> pd.DataFrame:
    """The dates both series have a value, as columns ``obs`` and ``sim``."""
    frame = pd.concat({"obs": obs, "sim": sim}, axis=1, join="inner").dropna()
    if frame.empty:
        raise ValueError("the observed and simulated series share no date")
    return frame


def flow_volume_error(obs: pd.Series, sim: pd.Series) -> float:
    """Relative error of the mean flow over the days both series have (``e_RC`` at one gauge)."""
    pairs = paired(obs, sim)
    return relative_error(float(pairs["sim"].mean()), float(pairs["obs"].mean()))


def efficiencies(obs: pd.Series, sim: pd.Series, step: Step) -> tuple[float, float]:
    """NSE and KGE of daily flows, or of their monthly means on the paired days."""
    pairs = paired(obs, sim)
    if step == "monthly":
        index = pd.DatetimeIndex(pairs.index)
        pairs = pairs.groupby(index.to_period("M")).mean()
    return nash_sutcliffe(pairs["obs"], pairs["sim"]), kling_gupta(pairs["obs"], pairs["sim"])


def et_error(obs: pd.DataFrame, sim: pd.DataFrame) -> float:
    """Median over subbasins of the relative error of the mean monthly ET (paired months)."""
    obs = obs.assign(month=pd.to_datetime(obs["month"]))
    sim = sim.assign(month=pd.to_datetime(sim["month"]))
    merged = obs.merge(sim, on=["subbasin", "month"], suffixes=("_obs", "_sim")).dropna()
    if merged.empty:
        raise ValueError("observed and simulated ET share no subbasin and month")
    means = merged.groupby("subbasin")[["et_mm_obs", "et_mm_sim"]].mean()
    errors = [relative_error(r.et_mm_sim, r.et_mm_obs) for r in means.itertuples()]
    return float(np.median(errors))


def score_run(
    criteria: Criteria,
    *,
    flow_obs: Mapping[int, pd.Series],
    flow_sim: Mapping[int, pd.Series],
    rc_gauges: Sequence[int],
    fit_gauges: Sequence[int] = (),
    bfi_obs: Mapping[int, float] | None = None,
    bfi_sim: Mapping[int, float] | None = None,
    et_obs: pd.DataFrame | None = None,
    et_sim: pd.DataFrame | None = None,
) -> RunScore:
    """Score one run against the observed data (``flow_*`` keyed by channel id)."""
    e_rc = _median([flow_volume_error(flow_obs[g], flow_sim[g]) for g in rc_gauges])
    e_bfi = None
    if bfi_obs:
        if bfi_sim is None or set(bfi_sim) != set(bfi_obs):
            raise ValueError("bfi_sim must hold every gauge of bfi_obs")
        e_bfi = _median([relative_error(bfi_sim[g], bfi_obs[g]) for g in bfi_obs])
    e_et = None
    if et_obs is not None:
        if et_sim is None:
            raise ValueError("et_sim is needed with et_obs")
        e_et = et_error(et_obs, et_sim)
    nse = kge = None
    if criteria.step != "annual" and fit_gauges:
        pairs = [efficiencies(flow_obs[g], flow_sim[g], criteria.step) for g in fit_gauges]
        nse = _median([p[0] for p in pairs])
        kge = _median([p[1] for p in pairs])

    terms = [e for e in (e_rc, e_bfi, e_et) if e is not None]
    if nse is not None and kge is not None:
        terms += [fit_error(nse), fit_error(kge)]
    failed = []
    for name, error, tolerance in (
        ("rc", e_rc, criteria.rc_tolerance_pct),
        ("bfi", e_bfi, criteria.bfi_tolerance_pct),
        ("et", e_et, criteria.et_tolerance_pct),
    ):
        if error is not None and error > tolerance / 100.0:
            failed.append(name)
    for name, value, minimum in (("nse", nse, criteria.nse_min), ("kge", kge, criteria.kge_min)):
        if minimum is not None and (value is None or value < minimum):
            failed.append(name)
    return RunScore(
        e_rc=e_rc,
        e_bfi=e_bfi,
        e_et=e_et,
        nse=nse,
        kge=kge,
        e_agg=float(sum(terms)),
        accepted=not failed,
        failed=tuple(failed),
    )


def _median(values: Sequence[float]) -> float | None:
    return float(np.median(values)) if values else None


__all__ = [
    "Criteria",
    "RunScore",
    "Step",
    "efficiencies",
    "et_error",
    "fit_error",
    "flow_volume_error",
    "paired",
    "relative_error",
    "score_run",
]
