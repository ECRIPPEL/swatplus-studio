"""What a calibration run prints, and the simulated values read back from each worker.

A batch keeps, per run (tables of its ``runs.sqlite``):

* ``flow``: daily flow (m3/s) at the gauge channels, through
  ``object.prt``, from the first printed year: the channel's outflow, or
  its inflow or the mean of the two for gauges placed at the start or in
  the middle of their channel (``RunOutputs.positions``);
* ``aquifer``: the average annual ``flo_cha`` (mm over the aquifer's area)
  of the floodplain aquifers upstream of the BFI gauges (``aquifer_aa``);
* ``et``: monthly ET (mm, the month's total) of each landscape unit
  (LSU) with observed ET, from ``lsunit_wb_mon``, whose ``gis_id`` is the
  routing unit's ``gis_id`` in ``rout_unit.con`` (the QSWAT+ ``LSUID``);
* the outputs the Run screen's Keep column chose (``RunOutputs.kept``,
  :mod:`swatplus_studio.runner.keep`), one table per file and time step.

:func:`simulated_bfi` turns a run's ``flow`` and ``aquifer`` into the
BFI of each gauge, HMSCal's aquifer-to-channel partition
(:func:`~swatplus_studio.metrics.signatures.aquifer_bfi`). BFI needs
subbasin outlets: a channel inside a subbasin misses the subbasin's own
aquifer, which discharges at the outlet.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pandas as pd

from swatplus_studio.metrics.signatures import aquifer_bfi
from swatplus_studio.parser.basin_graph import BasinGraph
from swatplus_studio.runner.engine import Configure, Extractor
from swatplus_studio.runner.keep import KeptOutput, read_kept
from swatplus_studio.runner.prints import (
    TimeStep,
    read_object_flows,
    trim_print_prt,
    write_object_prt,
)

if TYPE_CHECKING:
    from swatplus_studio.observed.gauges import ChannelPosition


@dataclass(frozen=True)
class RunOutputs:
    """The gauges and landscape units a calibration reads from every run."""

    gauges: tuple[int, ...]  # channels with daily flow: RC, fit and BFI gauges
    bfi_gauges: tuple[int, ...] = ()
    et_lsus: tuple[int, ...] = ()  # LSUIDs (rout_unit.con gis_id)
    keep: Mapping[str, tuple[TimeStep, ...]] = field(default_factory=dict)
    positions: Mapping[int, ChannelPosition] = field(default_factory=dict)  # default outlet
    kept: tuple[KeptOutput, ...] = ()  # the Keep column of the Run screen

    @property
    def inflow_gauges(self) -> tuple[int, ...]:
        """The gauges whose flow needs their channel's inflow (start or middle of the channel)."""
        return tuple(g for g in self.gauges if self.positions.get(g, "outlet") != "outlet")

    def prints(self) -> dict[str, list[TimeStep]]:
        """The ``print.prt`` objects and time steps the runs need."""
        selection: dict[str, list[TimeStep]] = {"basin_wb": ["avann"]}
        if self.bfi_gauges:
            selection["aquifer"] = ["avann"]
        if self.et_lsus:
            selection["lsunit_wb"] = ["monthly"]
        for name, steps in self.keep.items():
            selection[name] = sorted({*selection.get(name, []), *steps})
        for kept in self.kept:
            selection[kept.name] = sorted({*selection.get(kept.name, []), *kept.steps})
        return selection

    def settings(self) -> dict[str, Any]:
        """The batch-definition record of these outputs."""
        settings: dict[str, Any] = {
            "gauges": list(self.gauges),
            "bfi_gauges": list(self.bfi_gauges),
            "et_subbasins": [],  # ET is by LSU now; kept so earlier batches still resume
            "prints": self.prints(),
        }
        if self.et_lsus:
            settings["et_lsus"] = list(self.et_lsus)
        if self.inflow_gauges:  # left out at the outlets, so earlier batches still resume
            settings["positions"] = {str(g): self.positions[g] for g in self.inflow_gauges}
        if self.kept:  # left out when nothing is kept, so earlier batches still resume
            settings["kept"] = [k.model_dump(mode="json") for k in self.kept]
        return settings


def check_outputs(graph: BasinGraph, outputs: RunOutputs) -> None:
    """Refuse gauges and LSUs the graph does not have, and BFI gauges that are not subbasin outlets."""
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
    known = {u.gis_id for u in graph.routing_units.values()}
    absent = [u for u in outputs.et_lsus if u not in known]
    if absent:
        raise ValueError(f"LSUs not in rout_unit.con (by gis_id): {absent[:10]}")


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
    lsus = frozenset(outputs.et_lsus)

    def extract(worker: Path) -> dict[str, pd.DataFrame]:
        tables = {"flow": read_object_flows(worker, outputs.gauges, positions=outputs.positions)}
        if aquifers:
            tables["aquifer"] = _aquifer_flo_cha(Path(worker) / "aquifer_aa.txt", aquifers)
        if lsus:
            tables["et"] = lsu_et(Path(worker) / "lsunit_wb_mon.txt", lsus)
        tables |= read_kept(worker, outputs.kept)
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
    """``channel, date, flow`` rows (:func:`~swatplus_studio.observed.long.read_flow_long`) per channel."""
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
    from swatplus_studio.parser.outputs.aquifer_aa import parse_aquifer_aa

    table = parse_aquifer_aa(path)
    table = table[table["unit"].isin(aquifers)]
    missing = sorted(set(aquifers) - set(table["unit"]))
    if missing:
        raise ValueError(f"{path}: no aquifer rows {missing}")
    return pd.DataFrame(
        {"aquifer": table["unit"].astype(int), "flo_cha": table["flo_cha"].astype(float)}
    )


def lsu_et(path: Path, lsus: Collection[int]) -> pd.DataFrame:
    """Monthly ET of some LSUs (by ``gis_id``) from ``lsunit_wb_mon.txt``: ``lsu, month, et_mm``.

    SWAT+ sums the daily ET over the month (``lsu_output.f90``; the ``//``
    of ``output_landscape_module.f90`` averages only state variables), so
    ``et`` is the month's total in mm. ``month`` is the first day, as text.
    """
    table = pd.read_csv(path, sep=r"\s+", skiprows=[0, 2], usecols=["mon", "yr", "gis_id", "et"])
    table = table[table["gis_id"].isin(lsus)]
    missing = sorted(set(lsus) - set(table["gis_id"]))
    if missing:
        raise ValueError(f"{path}: no rows for LSUs (gis_id) {missing[:5]}")
    month = pd.to_datetime(pd.DataFrame({"year": table["yr"], "month": table["mon"], "day": 1}))
    return pd.DataFrame(
        {
            "lsu": table["gis_id"].astype(int).to_numpy(),
            "month": month.dt.strftime("%Y-%m-%d").to_numpy(),
            "et_mm": table["et"].astype(float).to_numpy(),
        }
    )


__all__ = [
    "RunOutputs",
    "check_outputs",
    "configure_worker",
    "flows_by_channel",
    "lsu_et",
    "make_extractor",
    "observed_flows",
    "simulated_bfi",
]
