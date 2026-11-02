"""Evaluation-stage checks on the management log (``mgt_out.txt``).

Both checks read one summary of the file, built in a single streaming
pass and cached by path, modification time and size, so the log (tens of
MB on a basin-scale run) is read once per evaluation.
"""

from __future__ import annotations

import functools
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from swatplus_ai.diagnostics.registry import CheckResult, register_check

if TYPE_CHECKING:
    from swatplus_ai.parser.txtinout import TxtInOutProject

MGT_OUT = "mgt_out.txt"


@dataclass
class _PlantTally:
    events: int = 0
    no_biomass: int = 0
    with_biomass: int = 0
    hrus: set[int] = field(default_factory=set)
    years: set[int] = field(default_factory=set)


@dataclass
class _MgtSummary:
    harvests: dict[str, _PlantTally] = field(default_factory=dict)
    """Per plant: every harvest; ``no_biomass`` / ``with_biomass`` count the zero-yield ones."""
    already_growing: dict[str, _PlantTally] = field(default_factory=dict)


def _summary(path: Path) -> _MgtSummary:
    stat = path.stat()
    return _cached_summary(str(path), stat.st_mtime_ns, stat.st_size)


@functools.lru_cache(maxsize=4)
def _cached_summary(path: str, mtime_ns: int, size: int) -> _MgtSummary:
    del mtime_ns, size  # cache key only
    # Deferred: the parser imports diagnostics, which loads this module.
    from swatplus_ai.parser.outputs.mgt_out import HARVEST_OPERATIONS, iter_mgt_out

    summary = _MgtSummary()
    for event in iter_mgt_out(Path(path)):
        if event.operation in HARVEST_OPERATIONS:
            tally = summary.harvests.setdefault(event.name, _PlantTally())
            tally.events += 1
            if event.yield_kg_ha == 0:
                if event.biomass == 0:
                    tally.no_biomass += 1
                else:
                    tally.with_biomass += 1
                tally.hrus.add(event.hru)
                tally.years.add(event.year)
        elif event.operation == "PLANT_ALREADY_GROWING":
            tally = summary.already_growing.setdefault(event.name, _PlantTally())
            tally.events += 1
            tally.hrus.add(event.hru)
            tally.years.add(event.year)
    return summary


def _log(project: TxtInOutProject) -> tuple[_MgtSummary, str] | None:
    """The summary of the output folder's ``mgt_out.txt`` and a staleness note, or ``None``."""
    from swatplus_ai.parser.outputs.series import _read_files_out

    path = project.outputs.folder / MGT_OUT
    if not path.is_file():
        return None
    listed = _read_files_out(project.outputs.folder / "files_out.out")
    note = (
        f" {MGT_OUT} is not listed in files_out.out, so it may come from an earlier run."
        if listed is not None and MGT_OUT not in listed
        else ""
    )
    return _summary(path), note


def _harvest_ops(project: TxtInOutProject, plant: str) -> list[str]:
    """``harv.ops`` names that harvest ``plant``: schedule ``harv`` / ``hvkl`` ops and
    ``lum.dtl`` ``harvest`` / ``harvest_kill`` actions (their ``fp``,
    ``dtbl_lum_read.f90`` L112-124)."""
    names: set[str] = set()
    if project.management_sch is not None:
        for schedule in project.management_sch.schedules:
            for op in schedule.ops:
                if op.op_typ in ("harv", "hvkl") and op.op_data1 == plant and op.op_data2:
                    names.add(op.op_data2)
    if project.lum_dtl is not None:
        for table in project.lum_dtl.tables:
            for action in table.actions:
                harvests = action.act_typ in ("harvest", "harvest_kill")
                if harvests and action.option == plant and action.fp:
                    names.add(action.fp)
    return sorted(names)


def _harvest_context(project: TxtInOutProject, plant: str) -> str:
    """The inputs behind a harvest that found biomass but no yield, as one sentence."""
    parts: list[str] = []
    row = project.plants_plt.by_name(plant) if project.plants_plt is not None else None
    if row is not None:
        parts.append(
            f"plants.plt has {plant} as plnt_typ {row.plnt_typ}, days_mat {row.days_mat:g},"
            f" harv_idx {row.harv_idx:g}"
        )
    ops = []
    grain = False
    for name in _harvest_ops(project, plant):
        op = project.harv_ops.by_name(name) if project.harv_ops is not None else None
        if op is None:
            ops.append(name)
            continue
        ops.append(f"{name} ({op.harv_typ}, harv_eff {op.harv_eff:g})")
        if op.harv_typ in ("grain", "picker"):
            grain = op.harv_eff > 0 or grain
    if ops:
        parts.append(f"it is harvested with {', '.join(ops)}")
    if not parts:
        return ""
    text = f" Inputs: {'; '.join(parts)}."
    if grain:
        # mgt_harvgrain.f90 L47: yield = harv_eff x seed mass; pl_seed_gro.f90
        # L35: the harvest index (seed fraction) only grows once phuacc > 0.5.
        text += (
            " A grain harvest takes harv_eff times the seed mass, and SWAT+ only forms seed"
            " once the plant has accumulated more than half of its heat units to maturity,"
            " so the plant most likely had not reached that point when it was harvested."
        )
    return text


def _span(years: set[int]) -> str:
    low, high = min(years), max(years)
    return str(low) if low == high else f"{low}-{high}"


@register_check("mgt_harvest_zero_yield")
def mgt_harvest_zero_yield(project: TxtInOutProject) -> list[CheckResult]:
    """One result per plant with harvests that removed nothing, split by cause.

    A harvest line carries the plant biomass taken before the harvest:
    zero biomass means the plant had not grown; biomass without yield
    points to the harvest itself (harvest index, harvest type or timing).
    """
    log = _log(project)
    if log is None:
        return []
    summary, note = log
    results: list[CheckResult] = []
    for plant, tally in summary.harvests.items():
        zero = tally.no_biomass + tally.with_biomass
        if zero == 0:
            continue
        causes = []
        if tally.with_biomass:
            causes.append(
                f"{tally.with_biomass} with biomass but no yield, which points to the harvest"
                " itself (harvest index, harvest type or timing)"
            )
        if tally.no_biomass:
            causes.append(
                f"{tally.no_biomass} with no plant biomass, so the plant had not grown"
                " before the harvest"
            )
        results.append(
            CheckResult(
                location=f"{MGT_OUT}:{plant}",
                evidence={
                    "plant": plant,
                    "zero": zero,
                    "harvests": tally.events,
                    "no_biomass": tally.no_biomass,
                    "with_biomass": tally.with_biomass,
                    "hrus": len(tally.hrus),
                    "span": _span(tally.years),
                    "causes": "; ".join(causes),
                    "context": _harvest_context(project, plant) if tally.with_biomass else "",
                    "stale_note": note,
                },
            )
        )
    return results


@register_check("mgt_plant_already_growing")
def mgt_plant_already_growing(project: TxtInOutProject) -> list[CheckResult]:
    """One result per plant whose scheduled planting SWAT+ skipped.

    SWAT+ does not plant a crop that is still growing in the HRU
    (``PLANT_ALREADY_GROWING``): the previous planting was never ended by
    a harvest-kill or kill, so the schedule's planting had no effect.
    """
    log = _log(project)
    if log is None:
        return []
    summary, note = log
    return [
        CheckResult(
            location=f"{MGT_OUT}:{plant}",
            evidence={
                "plant": plant,
                "events": tally.events,
                "hrus": len(tally.hrus),
                "span": _span(tally.years),
                "stale_note": note,
            },
        )
        for plant, tally in summary.already_growing.items()
    ]


__all__ = ["mgt_harvest_zero_yield", "mgt_plant_already_growing"]
