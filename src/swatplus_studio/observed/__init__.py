"""Observed streamflow at gauges, in the HMSCal multisite format.

HMSCal (the author's R calibration framework, ``swatplus-hmscal``) keeps
observed data as plain CSV files, which this package reads:

* one file per gauge and time step, ``cha<NNN>_obs_daily_<code>.csv``
  and ``cha<NNN>_obs_mon_<code>.csv``, with columns ``Date,Flow``
  (ISO dates, m³/s, ``NA`` or an empty field for missing values);
  monthly rows are dated at the month end in HMSCal's example data;
* ``obs_index.csv``: one row per gauge (gauge code, SWAT+ channel id,
  file names, quality, coordinates, period summary);
* ``bfi_targets.csv``: the observed baseflow index per gauge channel.

Typical use::

    index = read_gauge_index(Path("data/obs"))
    check = check_channels(index, project)        # names from chandeg.con
    gauge = index.by_code("73350000")
    obs = gauge.read_series("daily")
    pairs = align_series(obs, simulated_flow)     # date-indexed pandas Series
    nash_sutcliffe(pairs.pairs["obs"], pairs.pairs["sim"])

or, for every gauge at once with the project's ``channel_sdmorph`` outputs::

    report = project_gauge_fits(project, index, timestep="monthly")

Format details and the policy for each malformed case are documented in
:mod:`~swatplus_studio.observed.series`, :mod:`~swatplus_studio.observed.gauges`
and :mod:`~swatplus_studio.observed.align`. File errors raise
:class:`ObservedDataError` with the path and line.
"""

from __future__ import annotations

from swatplus_studio.observed._csv import ObservedDataError
from swatplus_studio.observed.align import AlignedPairs, align_series
from swatplus_studio.observed.evaluate import (
    GaugeFit,
    GaugeFitReport,
    MetricValue,
    gauge_fits,
    project_gauge_fits,
    project_gauge_pairs,
    project_gauge_simulated,
)
from swatplus_studio.observed.gauges import (
    BfiTarget,
    ChannelCheck,
    ChannelProblem,
    Gauge,
    GaugeIndex,
    channel_name,
    check_channels,
    read_bfi_targets,
    read_gauge_index,
)
from swatplus_studio.observed.series import (
    MonthConvention,
    ObservedSeries,
    Timestep,
    read_observed_series,
)

__all__ = [
    "AlignedPairs",
    "BfiTarget",
    "ChannelCheck",
    "ChannelProblem",
    "Gauge",
    "GaugeFit",
    "GaugeFitReport",
    "GaugeIndex",
    "MetricValue",
    "MonthConvention",
    "ObservedDataError",
    "ObservedSeries",
    "Timestep",
    "align_series",
    "channel_name",
    "check_channels",
    "gauge_fits",
    "project_gauge_fits",
    "project_gauge_pairs",
    "project_gauge_simulated",
    "read_bfi_targets",
    "read_gauge_index",
    "read_observed_series",
]
