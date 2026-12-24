"""Goodness of fit of simulated streamflow at the gauges of a :class:`GaugeIndex`.

For each gauge with an observed file at the chosen time step, the
simulated flow (m³/s) of its channel is paired with the observed flow
over their common window (:func:`~swatplus_studio.observed.align_series`)
and scored with NSE, KGE, PBIAS and R² (:mod:`swatplus_studio.metrics`).
NSE, PBIAS and R² get the Moriasi et al. (2015) Table 9 streamflow
rating, which holds at the daily, monthly and annual steps alike; Table 9
has no KGE row, so KGE is unrated.

The simulated flow follows the gauge's position along its channel
(``channel_position``): ``flo_in`` at its start (``inlet``), the mean of
``flo_in`` and ``flo_out`` in its middle, ``flo_out`` at its end
(``outlet``, the default).

Simulated flow comes from ``channel_sdmorph_day`` or, for the monthly
step, ``channel_sdmorph_mon``: the files HMSCal reads. Without a monthly
file, monthly values are the means of the daily ones, kept only for
months with every day present. SWAT+ writes the monthly ``flo_out`` as
the month's mean daily flow (``sd_chanmorph_output.f90``), and HMSCal's
observed monthly files follow the same rule.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import date
from typing import TYPE_CHECKING, Final

import numpy as np
import pandas as pd
from numpy.typing import ArrayLike
from pydantic import BaseModel, ConfigDict

from swatplus_studio.metrics import (
    Classification,
    MetricName,
    classify,
    kling_gupta,
    nash_sutcliffe,
    pbias,
    r_squared,
)
from swatplus_studio.observed.align import AlignedPairs, align_series
from swatplus_studio.observed.gauges import (
    ChannelCheck,
    ChannelPosition,
    ChannelProblem,
    Gauge,
    GaugeIndex,
    check_channels,
)
from swatplus_studio.observed.series import Timestep
from swatplus_studio.parser.outputs.series import pivot_objects

if TYPE_CHECKING:
    from swatplus_studio.parser.outputs.series import SeriesAccessor
    from swatplus_studio.parser.txtinout import TxtInOutProject

# The channel output columns each position reads.
_POSITION_VARIABLES: Final[dict[ChannelPosition, tuple[str, ...]]] = {
    "inlet": ("flo_in",),
    "middle": ("flo_in", "flo_out"),
    "outlet": ("flo_out",),
}

_METRICS: Final[dict[MetricName, Callable[[ArrayLike, ArrayLike], float]]] = {
    "NSE": nash_sutcliffe,
    "KGE": kling_gupta,
    "PBIAS": pbias,
    "R2": r_squared,
}


class MetricValue(BaseModel):
    """One metric at one gauge."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    metric: MetricName
    value: float | None
    """``None`` when the metric is undefined for these pairs (e.g. constant observed flow)."""
    rating: Classification | None
    """Moriasi 2015 streamflow rating; ``None`` for KGE and for undefined values."""


class GaugeFit(BaseModel):
    """Observed vs simulated flow at one gauge."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    code: str
    channel: str | None
    """Channel name from ``chandeg.con``; ``None`` when it could not be resolved."""
    timestep: Timestep
    window: tuple[date, date] | None
    """Common window of the two series, inclusive; ``None`` when skipped."""
    n_pairs: int
    n_dropped: int
    """Steps of the window without both values."""
    metrics: tuple[MetricValue, ...]
    note: str | None
    """Why the gauge has no metrics; ``None`` when it was scored."""

    def metric(self, name: MetricName) -> MetricValue | None:
        return next((m for m in self.metrics if m.metric == name), None)


class GaugeFitReport(BaseModel):
    """Fits of every gauge at one time step."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    timestep: Timestep
    simulated_source: str | None
    """Output file the simulated flow came from; ``None`` when there was none."""
    gauges: tuple[GaugeFit, ...]
    problems: tuple[ChannelProblem, ...]
    """Gauges whose channel id does not resolve in ``chandeg.con``."""


def gauge_fits(
    gauges: GaugeIndex | Iterable[Gauge],
    channels: ChannelCheck,
    simulated: pd.DataFrame,
    *,
    timestep: Timestep,
    simulated_source: str | None = None,
) -> GaugeFitReport:
    """Score ``simulated`` against each gauge's observed flow at ``timestep``.

    ``simulated`` has a date index (month ends for monthly data) and one
    column per channel name: the simulated flow at the gauge's position.
    ``channels`` maps gauge codes to those names
    (:func:`~swatplus_studio.observed.check_channels`). A gauge without an
    observed file at ``timestep``, a resolved channel, a simulated column
    or a common window gets a ``note`` instead of metrics. A malformed
    observed file raises :class:`~swatplus_studio.observed.ObservedDataError`.
    """
    items = gauges.gauges if isinstance(gauges, GaugeIndex) else tuple(gauges)
    fits = tuple(
        _fit_one(gauge, channels.names.get(gauge.code), simulated, timestep) for gauge in items
    )
    return GaugeFitReport(
        timestep=timestep,
        simulated_source=simulated_source,
        gauges=fits,
        problems=channels.problems,
    )


def project_gauge_fits(
    project: TxtInOutProject,
    gauges: GaugeIndex | Iterable[Gauge],
    *,
    timestep: Timestep,
    series: SeriesAccessor | None = None,
) -> GaugeFitReport:
    """:func:`gauge_fits` with the simulated flow read from ``project``'s outputs.

    ``series`` defaults to ``project.series``, whose parquet cache lives
    in the project; pass a :class:`~swatplus_studio.parser.outputs.series.SeriesAccessor`
    with another ``cache_dir`` to leave the project folder untouched.
    """
    items = gauges.gauges if isinstance(gauges, GaugeIndex) else tuple(gauges)
    channels = check_channels(items, project)
    accessor = project.series if series is None else series
    wanted = {channels.names[g.code]: g.position for g in items if g.code in channels.names}
    simulated, source = _simulated_flow(accessor, wanted, timestep)
    return gauge_fits(items, channels, simulated, timestep=timestep, simulated_source=source)


def project_gauge_pairs(
    project: TxtInOutProject,
    gauge: Gauge,
    *,
    timestep: Timestep,
    series: SeriesAccessor | None = None,
) -> AlignedPairs | None:
    """Observed and simulated flow of one gauge, paired as :func:`project_gauge_fits` scores it.

    ``None`` when the gauge has no observed file at ``timestep``, its
    channel does not resolve, there is no simulated flow for it, or the
    two series share no window.
    """
    if (gauge.daily_file if timestep == "daily" else gauge.monthly_file) is None:
        return None
    channel = check_channels([gauge], project).names.get(gauge.code)
    if channel is None:
        return None
    accessor = project.series if series is None else series
    simulated, _ = _simulated_flow(accessor, {channel: gauge.position}, timestep)
    if channel not in simulated.columns:
        return None
    try:
        return align_series(gauge.read_series(timestep), simulated[channel], timestep=timestep)
    except ValueError:
        return None


def project_gauge_simulated(
    project: TxtInOutProject,
    gauge: Gauge,
    *,
    timestep: Timestep,
    series: SeriesAccessor | None = None,
) -> pd.Series | None:
    """The simulated flow at a gauge's channel alone, indexed by date.

    For a gauge with no observed value in the run's period (or no observed
    file at ``timestep``): the flow it would be compared with, at the same
    position. ``None`` when the channel does not resolve or the run has no
    flow for it.
    """
    channel = check_channels([gauge], project).names.get(gauge.code)
    if channel is None:
        return None
    accessor = project.series if series is None else series
    simulated, _ = _simulated_flow(accessor, {channel: gauge.position}, timestep)
    if channel not in simulated.columns:
        return None
    flow = simulated[channel].dropna()
    return flow if not flow.empty else None


def monthly_means(daily: pd.DataFrame) -> pd.DataFrame:
    """Month-end means of a date-indexed frame, NaN for months with a missing day."""
    grouped = daily.resample("ME")
    means = grouped.mean()
    complete = pd.Series(means.index.days_in_month, index=means.index)
    return means.where(grouped.count().eq(complete, axis=0))


def _simulated_flow(
    accessor: SeriesAccessor, wanted: dict[str, ChannelPosition], timestep: Timestep
) -> tuple[pd.DataFrame, str | None]:
    """One column per channel of ``wanted``: its flow at the gauge's position."""
    empty = pd.DataFrame(index=pd.DatetimeIndex([], name="date"))
    monthly = accessor.get("channel_sdmorph_mon") if timestep == "monthly" else None
    source = monthly if monthly is not None else accessor.get("channel_sdmorph_day")
    if source is None:
        return empty, None
    present = set(source.objects_present())
    objects = sorted(name for name in wanted if name in present)
    if not objects:
        return empty, source.path.name
    variables = sorted({v for name in objects for v in _POSITION_VARIABLES[wanted[name]]})
    frame = source.query(variables=variables, objects=objects)
    flows = {variable: pivot_objects(frame, variable) for variable in variables}
    columns: dict[str, pd.Series] = {}
    for name in objects:
        position = wanted[name]
        if position == "middle":
            columns[name] = (flows["flo_in"][name] + flows["flo_out"][name]) / 2
        else:
            columns[name] = flows[_POSITION_VARIABLES[position][0]][name]
    wide = pd.DataFrame(columns)
    wide.index.name = "date"
    if timestep == "monthly" and monthly is None:
        return monthly_means(wide), f"{source.path.name} (means of complete months)"
    return wide, source.path.name


def _fit_one(
    gauge: Gauge, channel: str | None, simulated: pd.DataFrame, timestep: Timestep
) -> GaugeFit:
    def skipped(note: str) -> GaugeFit:
        return GaugeFit(
            code=gauge.code,
            channel=channel,
            timestep=timestep,
            window=None,
            n_pairs=0,
            n_dropped=0,
            metrics=(),
            note=note,
        )

    if channel is None:
        return skipped("channel id does not resolve in chandeg.con (see problems)")
    if (gauge.daily_file if timestep == "daily" else gauge.monthly_file) is None:
        return skipped(f"no {timestep} observed file")
    if channel not in simulated.columns:
        variables = " and ".join(_POSITION_VARIABLES[gauge.position])
        return skipped(f"{channel} has no simulated {variables}")
    observed = gauge.read_series(timestep)
    try:
        aligned = align_series(observed, simulated[channel], timestep=timestep)
    except ValueError as exc:
        return skipped(str(exc))
    if aligned.n_pairs == 0:
        return skipped("no step has both an observed and a simulated value")
    obs = aligned.pairs["obs"].to_numpy()
    sim = aligned.pairs["sim"].to_numpy()
    return GaugeFit(
        code=gauge.code,
        channel=channel,
        timestep=timestep,
        window=aligned.window,
        n_pairs=aligned.n_pairs,
        n_dropped=aligned.n_dropped,
        metrics=tuple(_score(name, obs, sim) for name in _METRICS),
        note=None,
    )


def _score(name: MetricName, obs: ArrayLike, sim: ArrayLike) -> MetricValue:
    try:
        value = _METRICS[name](obs, sim)
    except ValueError:
        return MetricValue(metric=name, value=None, rating=None)
    if not np.isfinite(value):
        return MetricValue(metric=name, value=None, rating=None)
    rating = None if name == "KGE" else classify(name, value, constituent="streamflow")
    return MetricValue(metric=name, value=value, rating=rating)


__all__ = [
    "GaugeFit",
    "GaugeFitReport",
    "MetricValue",
    "gauge_fits",
    "monthly_means",
    "project_gauge_fits",
    "project_gauge_pairs",
    "project_gauge_simulated",
]
