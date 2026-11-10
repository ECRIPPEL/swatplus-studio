"""What a calibration run prints, and the simulated values read back from each worker.

A batch keeps, per run (tables of its ``runs.sqlite``):

* ``flow``: daily flow (m3/s) at the gauge channels, through
  ``object.prt``, from the first printed year: the channel's outflow, or
  its inflow or the mean of the two for gauges placed at the start or in
  the middle of their channel (``RunOutputs.positions``);
* ``aquifer``: the average annual ``flo_cha`` (mm over the aquifer's area)
  of the floodplain aquifers upstream of the BFI gauges (``aquifer_aa``);
* ``et``: monthly ET (mm) of each subbasin with observed ET, the
  area-weighted mean of its routing units (``lsunit_wb_mon``, whose
  ``name`` is the routing unit's).

:func:`simulated_bfi` turns a run's ``flow`` and ``aquifer`` into the
BFI of each gauge, HMSCal's aquifer-to-channel partition
(:func:`~swatplus_ai.metrics.signatures.aquifer_bfi`). BFI and ET need
subbasin outlets: a channel inside a subbasin misses the subbasin's own
aquifer, which discharges at the outlet.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pandas as pd

from swatplus_ai.metrics.signatures import aquifer_bfi
from swatplus_ai.parser.basin_graph import BasinGraph
from swatplus_ai.runner.engine import Configure, Extractor
from swatplus_ai.runner.prints import TimeStep, read_object_flows, trim_print_prt, write_object_prt

if TYPE_CHECKING:
    from swatplus_ai.observed.gauges import ChannelPosition


@dataclass(frozen=True)
class RunOutputs:
    """The gauges and subbasins a calibration reads from every run."""

    gauges: tuple[int, ...]  # channels with daily flow: RC, fit and BFI gauges
    bfi_gauges: tuple[int, ...] = ()
    et_subbasins: tuple[int, ...] = ()
    keep: Mapping[str, tuple[TimeStep, ...]] = field(default_factory=dict)
    positions: Mapping[int, ChannelPosition] = field(default_factory=dict)  # default outlet

    @property
    def inflow_gauges(self) -> tuple[int, ...]:
        """The gauges whose flow needs their channel's inflow (start or middle of the channel)."""
        return tuple(g for g in self.gauges if self.positions.get(g, "outlet") != "outlet")

    def prints(self) -> dict[str, list[TimeStep]]:
        """The ``print.prt`` objects and time steps the runs need."""
        selection: dict[str, list[TimeStep]] = {"basin_wb": ["avann"]}
        if self.bfi_gauges:
            selection["aquifer"] = ["avann"]
        if self.et_subbasins:
            selection["lsunit_wb"] = ["monthly"]
        for name, steps in self.keep.items():
            selection[name] = sorted({*selection.get(name, []), *steps})
        return selection

    def settings(self) -> dict[str, Any]:
        """The batch-definition record of these outputs."""
        settings: dict[str, Any] = {
            "gauges": list(self.gauges),
            "bfi_gauges": list(self.bfi_gauges),
            "et_subbasins": list(self.et_subbasins),
            "prints": self.prints(),
        }
        if self.inflow_gauges:  # left out at the outlets, so earlier batches still resume
            settings["positions"] = {str(g): self.positions[g] for g in self.inflow_gauges}
        return settings


def check_outputs(graph: BasinGraph, outputs: RunOutputs) -> None:
    """Refuse gauges the graph does not have, and BFI gauges that are not subbasin outlets."""
    unknown = [g for g in outputs.gauges if g not in graph.channels]
    if unknown:
        raise ValueError(f"channels not in chandeg.con: {unknown}")
    placed = sorted(set(outputs.positions) - set(outputs.gauges))
    if placed:
        raise ValueError(f"positions of channels that are not gauges: {placed}")
    missing = [g for g in outputs.bfi_gauges if g not in outputs.gauges]
    if missing:
        raise ValueError(f"BFI gauges must also be flow gauges: {missing}")
    for gauge in outputs.bfi_gauges:
        if not graph.is_subbasin_outlet(gauge):
            own = graph.channels[gauge].subbasin
            outlet = graph.subbasins[own].outlet if own in graph.subbasins else None
            raise ValueError(
                f"channel {gauge} is not a subbasin outlet (subbasin {own} drains at channel "
                f"{outlet}); its BFI would miss that subbasin's aquifer"
            )
    absent = [s for s in outputs.et_subbasins if s not in graph.subbasins]
    if absent:
        raise ValueError(f"subbasins not in the basin graph: {absent}")


def configure_worker(outputs: RunOutputs) -> Configure:
    """The worker hook: trimmed prints and ``object.prt`` for the gauges."""

    def configure(worker: Path) -> None:
        trim_print_prt(worker, outputs.prints())
        write_object_prt(worker, outputs.gauges, inflow=outputs.inflow_gauges)

    return configure


def make_extractor(graph: BasinGraph, outputs: RunOutputs) -> Extractor:
    """The per-run reader of ``flow``, ``aquifer`` and ``et`` (see the module docstring)."""
    check_outputs(graph, outputs)
    aquifers = sorted(
        {a for g in outputs.bfi_gauges for a in graph.catchment(g).floodplain_aquifers}
    )
    units = {
        graph.routing_units[u].name: (s, graph.routing_units[u].area_ha)
        for s in outputs.et_subbasins
        for u in graph.subbasins[s].routing_units
    }

    def extract(worker: Path) -> dict[str, pd.DataFrame]:
        tables = {"flow": read_object_flows(worker, outputs.gauges, positions=outputs.positions)}
        if aquifers:
            tables["aquifer"] = _aquifer_flo_cha(Path(worker) / "aquifer_aa.txt", aquifers)
        if units:
            tables["et"] = _subbasin_et(Path(worker) / "lsunit_wb_mon.txt", units)
        return tables

    return extract


def flows_by_channel(flow: pd.DataFrame) -> dict[int, pd.Series]:
    """Wide ``date, cha<NNN>...`` flow (a run's ``flow`` table) as one date-indexed series per channel."""
    index = pd.DatetimeIndex(pd.to_datetime(flow["date"]))
    return {
        int(column[3:]): pd.Series(flow[column].to_numpy(dtype=float), index=index)
        for column in flow.columns
        if column.startswith("cha")
    }


def observed_flows(long: pd.DataFrame) -> dict[int, pd.Series]:
    """``channel, date, flow`` rows (:func:`~swatplus_ai.observed.long.read_flow_long`) per channel."""
    return {
        int(channel): pd.Series(
            group["flow"].to_numpy(dtype=float), index=pd.DatetimeIndex(group["date"])
        )
        for channel, group in long.groupby("channel")
    }


def simulated_bfi(
    graph: BasinGraph, outputs: RunOutputs, flow: pd.DataFrame, aquifer: pd.DataFrame
) -> dict[int, float]:
    """BFI_sim per BFI gauge from one run's ``flow`` and ``aquifer`` tables."""
    flo_cha = dict(
        zip(aquifer["aquifer"].astype(int), aquifer["flo_cha"].astype(float), strict=True)
    )
    series = flows_by_channel(flow)
    result = {}
    for gauge in outputs.bfi_gauges:
        upstream = graph.catchment(gauge).floodplain_aquifers
        result[gauge] = aquifer_bfi(
            [flo_cha[a] for a in upstream],
            [graph.aquifers[a].area_ha for a in upstream],
            series[gauge].to_numpy(),
        )
    return result


def _aquifer_flo_cha(path: Path, aquifers: list[int]) -> pd.DataFrame:
    from swatplus_ai.parser.outputs.aquifer_aa import parse_aquifer_aa

    table = parse_aquifer_aa(path)
    table = table[table["unit"].isin(aquifers)]
    missing = sorted(set(aquifers) - set(table["unit"]))
    if missing:
        raise ValueError(f"{path}: no aquifer rows {missing}")
    return pd.DataFrame(
        {"aquifer": table["unit"].astype(int), "flo_cha": table["flo_cha"].astype(float)}
    )


def _subbasin_et(path: Path, units: Mapping[str, tuple[int, float]]) -> pd.DataFrame:
    table = pd.read_csv(path, sep=r"\s+", skiprows=[0, 2], usecols=["mon", "yr", "name", "et"])
    table = table[table["name"].isin(units)]
    missing = sorted(set(units) - set(table["name"]))
    if missing:
        raise ValueError(f"{path}: no rows for routing units {missing[:5]}")
    table = table.assign(
        subbasin=table["name"].map(lambda n: units[n][0]),
        area=table["name"].map(lambda n: units[n][1]),
        month=pd.to_datetime(pd.DataFrame({"year": table["yr"], "month": table["mon"], "day": 1})),
    )
    table = table.assign(weighted=table["et"] * table["area"])
    grouped = table.groupby(["subbasin", "month"])[["weighted", "area"]].sum()
    et = (grouped["weighted"] / grouped["area"]).rename("et_mm").reset_index()
    et["month"] = et["month"].dt.strftime("%Y-%m-%d")
    return et


__all__ = [
    "RunOutputs",
    "check_outputs",
    "configure_worker",
    "flows_by_channel",
    "make_extractor",
    "observed_flows",
    "simulated_bfi",
]
