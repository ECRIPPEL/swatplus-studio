"""Pair observed and simulated flow over their common window.

Policy, applied the same way to both series:

* **Dates.** The index must hold dates: a :class:`pandas.DatetimeIndex`,
  ``datetime.date`` / ``datetime`` objects, or ISO 8601 strings (other
  string forms are ambiguous and raise), without time zone. Times of
  day are dropped. Monthly dates are moved to the month end,
  the date SWAT+ writes on ``_mon`` rows (Feb 29 in leap years), so a
  series dated on the 1st pairs with one dated on the last day. After
  that, a repeated date raises: two values in one month means the
  series is not monthly, and it is not aggregated here.
* **Window.** From the later of the two first valid (non-NaN) dates to
  the earlier of the two last valid dates. Values outside it are left
  out and not counted.
* **Gaps.** Every step of the window's calendar (each day, or each
  month end) is counted once: paired when both values exist, otherwise
  a gap on the side that lacks a value, whether its row is absent or
  NaN. Pairs with a gap are dropped. Infinite values raise, as in
  :mod:`swatplus_studio.metrics`.

HMSCal (``build_comparativo()`` in ``R/run_filter.R``) does the same
with an inner join on dates and ``drop_na(Flow)``, after flooring
monthly dates to the month start; month start versus month end makes
no difference to the pairs.
"""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict

from swatplus_studio.observed.series import ObservedSeries, Timestep, check_timestep

__all__ = ["AlignedPairs", "align_series"]

_FREQ: dict[Timestep, str] = {"daily": "D", "monthly": "ME"}


class AlignedPairs(BaseModel):
    """Observed and simulated values paired over their common window.

    ``pairs`` has a :class:`pandas.DatetimeIndex` named ``"date"`` (month
    ends for monthly data) and two ``float64`` columns, ``obs`` and
    ``sim``, with no NaN: ready for :mod:`swatplus_studio.metrics`.

    ``n_steps == n_pairs + n_obs_missing + n_sim_missing + n_both_missing``.
    """

    model_config = ConfigDict(frozen=True, extra="forbid", arbitrary_types_allowed=True)

    timestep: Timestep
    pairs: pd.DataFrame
    window: tuple[date, date]
    """First and last step of the common window, inclusive."""
    n_steps: int
    """Calendar steps in the window."""
    n_obs_missing: int
    """Steps with a simulated value but no observed one (row absent or NaN)."""
    n_sim_missing: int
    """Steps with an observed value but no simulated one."""
    n_both_missing: int
    """Steps with neither value."""
    calendar: pd.DataFrame | None = None
    """Every step of the window, with ``obs`` and ``sim`` (NaN where a value is missing).

    What a plot draws: the gaps stay where they are in time. The metrics
    use :attr:`pairs`, the steps with both values.
    """

    @property
    def n_pairs(self) -> int:
        """Steps with both values: the rows of :attr:`pairs`."""
        return len(self.pairs)

    @property
    def n_dropped(self) -> int:
        """Steps of the window left out because a value is missing."""
        return self.n_steps - self.n_pairs


def _prepare(series: pd.Series, *, timestep: Timestep, label: str) -> pd.Series:
    if not isinstance(series, pd.Series):
        raise TypeError(f"{label} must be a pandas Series, got {type(series).__name__}")
    if pd.api.types.is_numeric_dtype(series.index.dtype):
        # ``to_datetime`` would read integers as nanoseconds since 1970.
        raise ValueError(f"{label} series index holds numbers, not dates")
    try:
        # ISO 8601 only: "01/02/2020" is ambiguous and is not guessed.
        index = pd.DatetimeIndex(pd.to_datetime(series.index, format="ISO8601"))
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"{label} series index does not hold dates (timestamps, dates or ISO strings)"
        ) from exc
    if index.tz is not None:
        raise ValueError(f"{label} series index has a time zone ({index.tz}); pass plain dates")
    if index.hasnans:
        raise ValueError(f"{label} series index has missing dates (NaT)")
    index = index.normalize()
    if timestep == "monthly":
        index = index + pd.offsets.MonthEnd(0)
    try:
        values = series.to_numpy(dtype="float64", na_value=np.nan)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} series values are not numeric: {exc}") from exc
    if np.isinf(values).any():
        raise ValueError(f"{label} series contains infinite values; metrics need finite inputs")
    out = pd.Series(values, index=index.rename("date"), name=label).sort_index()
    duplicated = out.index[out.index.duplicated()]
    if len(duplicated):
        first = duplicated[0]
        if timestep == "monthly":
            count = int((out.index == first).sum())
            raise ValueError(
                f"{label} series has {count} values in {first:%Y-%m}; monthly alignment "
                "needs one value per month (aggregate daily values first)"
            )
        raise ValueError(f"{label} series has more than one value on {first:%Y-%m-%d}")
    return out


def _valid_span(series: pd.Series, label: str) -> tuple[pd.Timestamp, pd.Timestamp]:
    valid = series.dropna()
    if valid.empty:
        raise ValueError(f"{label} series has no valid values")
    return valid.index[0], valid.index[-1]


def align_series(
    observed: ObservedSeries | pd.Series,
    simulated: pd.Series,
    *,
    timestep: Timestep | None = None,
) -> AlignedPairs:
    """Pair ``observed`` with ``simulated`` at ``timestep`` over their common window.

    ``observed`` is an :class:`~swatplus_studio.observed.ObservedSeries` or a
    plain date-indexed :class:`pandas.Series`; ``simulated`` is a plain
    date-indexed series from any source (one column of a SWAT+ output,
    another model). ``timestep`` defaults to the observed series' own
    and is required for a plain series; a different value raises.

    Raises ``ValueError`` when an index does not hold unique dates at
    that time step, when a value is infinite, or when the two series
    have no valid values in common window. See the module docstring for
    the date, window and gap policy.
    """
    if isinstance(observed, ObservedSeries):
        if timestep is not None and check_timestep(timestep) != observed.timestep:
            raise ValueError(
                f"timestep {timestep!r} differs from the observed series' {observed.timestep!r}"
            )
        step: Timestep = observed.timestep
        obs_raw = observed.flow
    else:
        if timestep is None:
            raise ValueError("timestep is required when observed is a plain pandas Series")
        step = check_timestep(timestep)
        obs_raw = observed

    obs = _prepare(obs_raw, timestep=step, label="obs")
    sim = _prepare(simulated, timestep=step, label="sim")
    obs_start, obs_end = _valid_span(obs, "obs")
    sim_start, sim_end = _valid_span(sim, "sim")
    start = max(obs_start, sim_start)
    end = min(obs_end, sim_end)
    if start > end:
        raise ValueError(
            f"observed ({obs_start:%Y-%m-%d} to {obs_end:%Y-%m-%d}) and simulated "
            f"({sim_start:%Y-%m-%d} to {sim_end:%Y-%m-%d}) values do not overlap"
        )

    calendar = pd.date_range(start, end, freq=_FREQ[step], name="date")
    obs_w = obs.reindex(calendar)
    sim_w = sim.reindex(calendar)
    has_obs = obs_w.notna().to_numpy()
    has_sim = sim_w.notna().to_numpy()
    both = has_obs & has_sim
    pairs = pd.DataFrame({"obs": obs_w[both], "sim": sim_w[both]})
    return AlignedPairs(
        timestep=step,
        pairs=pairs,
        window=(start.date(), end.date()),
        n_steps=len(calendar),
        n_obs_missing=int((~has_obs & has_sim).sum()),
        n_sim_missing=int((has_obs & ~has_sim).sum()),
        n_both_missing=int((~has_obs & ~has_sim).sum()),
        calendar=pd.DataFrame({"obs": obs_w, "sim": sim_w}),
    )
