"""Pure adapters between domain objects and :mod:`swatplus_studio.api.models`.

These functions take a parsed :class:`~swatplus_studio.parser.txtinout.TxtInOutProject`
or a :class:`~swatplus_studio.diagnostics.finding.Finding` and produce the
corresponding view-model. They never call the network, the parser, or the
rule engine themselves; that wiring lives in the FastAPI layer
(:mod:`swatplus_studio.api.server`). Keeping the mapping logic in pure
functions means tests can assert the shape and values with a single parsed fixture, no server.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Iterable
from datetime import date, timedelta
from urllib.parse import urlparse

import pandas as pd

from swatplus_studio.api.models import (
    Citation,
    FindingVM,
    GaugeFitVM,
    HydrographPointVM,
    LanduseSlice,
    ProjectMeta,
)
from swatplus_studio.diagnostics.finding import Finding
from swatplus_studio.observed import AlignedPairs, GaugeFitReport
from swatplus_studio.parser.inputs.hru_data import HruDataRow
from swatplus_studio.parser.inputs.object_cnt import ObjectCnt
from swatplus_studio.parser.txtinout import TxtInOutProject

_UNKNOWN = ""


def _julian_to_iso(year: int, day_of_year: int) -> str:
    """Convert a (calendar year, Julian day) pair into an ISO date string.

    SWAT+ ``time.sim`` and ``print.prt`` both record simulation bounds as
    (day_of_year, year). Clamp the day into ``[1, 366]`` defensively —
    the parser already validates the range, but an out-of-band value
    would surface as a crash here, which is worse than a slightly-off
    date label.
    """
    day = max(1, min(366, day_of_year))
    return (date(year, 1, 1) + timedelta(days=day - 1)).isoformat()


def _sum_hru_area_km2(project: TxtInOutProject) -> float:
    """Sum ``hru.con`` area across every HRU.

    ``hru.con`` stores area in hectares (SWAT+ convention); we report
    the basin area in km² to match the UI label. Returns ``0.0`` when
    the project ships without ``hru.con`` — a trimmed-down sketch
    legitimately has no HRU graph.
    """
    if project.hru_con is None:
        return 0.0
    hectares = sum(row.area for row in project.hru_con.rows)
    return round(hectares / 100.0, 2)


def _subbasin_count(project: TxtInOutProject, obj: ObjectCnt | None) -> int:
    """Subbasins of the basin graph (QSWAT+ numbering), else the routing units.

    ``object.cnt`` counts routing units (``rtu``), which QSWAT+ splits in
    two per subbasin (floodplain and upland); the basin graph derives the
    subbasins from the aquifers.
    """
    try:
        count = len(project.topology.graph().subbasins)
    except Exception:  # no aquifer.con or an unusual layout: fall back
        count = 0
    if count:
        return count
    return obj.rtu if obj is not None else 0


def _outfall_lat_lon(project: TxtInOutProject, outfall_name: str) -> tuple[float, float]:
    """Return ``(lat, lon)`` of the outfall channel, or ``(0.0, 0.0)`` if absent."""
    if project.chandeg_con is None or not outfall_name:
        return (0.0, 0.0)
    row = project.chandeg_con.by_name(outfall_name)
    if row is None:
        return (0.0, 0.0)
    return (row.lat, row.lon)


def to_project_meta(
    project: TxtInOutProject,
    *,
    ready_to_run: bool,
    name: str | None = None,
    named: bool = False,
) -> ProjectMeta:
    """Build a :class:`ProjectMeta` from a parsed project.

    ``ready_to_run`` is caller-supplied rather than computed here because
    it depends on diagnostic findings — callers that have already run the
    engine pass the real flag; tests that just want a metadata snapshot
    can pass ``False`` without re-running rules.

    Fields the parser doesn't currently populate (``climate``, ``biome``)
    land as empty strings rather than ``None`` so the TypeScript surface
    stays free of null checks; ``model_version`` is the SWAT+ revision
    file.cio names, empty when it names none.
    """
    folder = project.folder
    time_sim = project.time_sim
    print_prt = project.print_prt
    obj = project.object_cnt
    outfalls = project.topology.outfall_channels()
    outfall_name = outfalls[0] if outfalls else _UNKNOWN
    lat, lon = _outfall_lat_lon(project, outfall_name)

    return ProjectMeta(
        name=name or folder.name,
        named=named,
        path=str(folder),
        simulation_start=_julian_to_iso(time_sim.yrc_start, time_sim.day_start),
        simulation_end=_julian_to_iso(time_sim.yrc_end, time_sim.day_end),
        warmup_years=print_prt.nyskip,
        subbasins=_subbasin_count(project, obj),
        hrus=obj.hru if obj is not None else 0,
        channels=obj.cha + obj.lcha if obj is not None else 0,
        weather_stations=len(project.weather_sta.rows) if project.weather_sta else 0,
        model_version=(
            f"SWAT+ {project.file_cio.swatplus_version}"
            if project.file_cio.swatplus_version
            else _UNKNOWN
        ),
        outfall_channel=outfall_name,
        climate=_UNKNOWN,
        area_km2=_sum_hru_area_km2(project),
        ready_to_run=ready_to_run,
        outlet_lat=lat,
        outlet_lon=lon,
        biome=_UNKNOWN,
    )


def _format_evidence(evidence: dict[str, object]) -> str:
    """Render the evidence dict as a stable, human-readable string.

    The UI renders this inside a ``<pre>`` block, so a JSON dump with a
    2-space indent reads better than Python's ``repr``. Sort keys so
    snapshot tests don't break when Python dict ordering shifts.
    """
    return json.dumps(evidence, indent=2, sort_keys=True, default=str)


def _references_to_citations(refs: Iterable[str]) -> tuple[Citation, ...]:
    """Wrap reference keys in placeholder :class:`Citation` records.

    Rules today emit reference *keys* (``"plunge_2024"``, ``"moriasi_2007"``)
    without an accompanying label/source triple. Until the citation
    registry lands, each ref becomes a :class:`Citation` whose three
    fields all hold the same key — the UI still renders clickable
    superscripts and the drift will be obvious when a proper registry
    arrives.
    """
    return tuple(Citation(id=ref, label=ref, source=ref) for ref in refs)


def _sources_to_citations(urls: Iterable[str]) -> tuple[Citation, ...]:
    """Wrap upstream source URLs in :class:`Citation` records.

    The label is the last path segment (e.g. ``basin_module.f90``), or the
    host when the path is empty, so the UI shows something readable while
    ``source`` keeps the full URL.
    """
    citations: list[Citation] = []
    for url in urls:
        parsed = urlparse(url)
        label = parsed.path.rstrip("/").rsplit("/", 1)[-1] or parsed.netloc or url
        citations.append(Citation(id=url, label=label, source=url))
    return tuple(citations)


def to_finding_vm(finding: Finding) -> FindingVM:
    """Convert a domain :class:`Finding` into a UI :class:`FindingVM`.

    Three asymmetries worth knowing:

    * ``id`` is the per-finding id (``<rule id>#<n>``), unique within a
      run, so the UI can key list items on it; ``rule_id`` carries
      ``rule_ref``, which every finding of one rule shares.
    * The domain ``message`` is rendered as the UI ``title`` — rules
      today produce a single-line summary that maps cleanly to the
      4-panel UI's top row. ``explanation`` and ``suggestion`` stay
      empty because the current rule YAML doesn't carry those fields.
    * ``references`` (tuple of opaque keys) becomes ``citations``
      (list of placeholder :class:`Citation` records); see
      :func:`_references_to_citations` for the temporary shape.
      ``sources`` (upstream URLs) are appended after them.
    """
    return FindingVM(
        id=finding.id,
        rule_id=finding.rule_ref,
        severity=finding.severity,
        title=finding.message,
        location=finding.location or _UNKNOWN,
        evidence=_format_evidence(finding.evidence),
        explanation=_UNKNOWN,
        suggestion=_UNKNOWN,
        citations=(
            _references_to_citations(finding.references) + _sources_to_citations(finding.sources)
        ),
    )


# Classes a donut shows; the smaller ones are one "other" slice.
_DONUT_CLASSES = 10


def to_landuse_slices(project: TxtInOutProject) -> tuple[LanduseSlice, ...]:
    """Aggregate HRU areas by land-use class for the Home donut chart.

    Joins :class:`hru_data` rows to :class:`hru_con` (for area) via the
    shared HRU ``name``, then groups by the ``lu_mgt`` reference (the
    land-use class name, e.g. ``agrl_lum``, ``frst_lum``). Returns an
    empty tuple when either file is missing; the UI can render a
    "no landuse" placeholder instead of crashing.

    Order is deterministic: slices are sorted by descending ``pct`` so
    the donut always opens on the dominant class; past the tenth
    class the rest are one ``other`` slice (large basins have dozens).
    """
    return _area_slices(project, lambda row: row.lu_mgt, noun="land uses")


def to_soil_slices(project: TxtInOutProject) -> tuple[LanduseSlice, ...]:
    """Aggregate HRU areas by soil (the ``hru-data.hru`` ``soil`` name), as the land uses."""
    return _area_slices(project, lambda row: row.soil, noun="soils")


def _area_slices(
    project: TxtInOutProject,
    key: Callable[[HruDataRow], str | None],
    *,
    noun: str,
) -> tuple[LanduseSlice, ...]:
    if project.hru_con is None:
        return ()
    # One pass over hru.con: a by_name lookup per HRU is quadratic, and
    # basins have tens of thousands of HRUs.
    area_by_hru = {row.name: row.area for row in project.hru_con.rows}
    areas: dict[str, float] = {}
    for row in project.hru_data.rows:
        name = key(row)
        area = area_by_hru.get(row.name)
        if name is None or area is None:
            continue
        areas[name] = areas.get(name, 0.0) + area
    total_ha = sum(areas.values())
    if total_ha <= 0.0:
        return ()
    ranked = sorted(areas.items(), key=lambda item: item[1], reverse=True)
    head, rest = ranked[:_DONUT_CLASSES], ranked[_DONUT_CLASSES:]
    if len(rest) == 1:  # an "other" of one class says less than the class
        head, rest = ranked, []
    rows = [(name, name, area) for name, area in head]
    if rest:
        rows.append(("other", f"{len(rest)} other {noun}", sum(area for _, area in rest)))
    return tuple(
        LanduseSlice(
            class_name=class_name,
            name=label,
            pct=round(area / total_ha * 100.0, 2),
            area_km2=round(area / 100.0, 2),
        )
        for class_name, label, area in rows
    )


def to_gauge_fit_vms(reports: Iterable[GaugeFitReport]) -> list[GaugeFitVM]:
    """One row per gauge and time step, in report order (daily, then monthly)."""
    vms: list[GaugeFitVM] = []
    for report in reports:
        for fit in report.gauges:
            values = {m.metric: m.value for m in fit.metrics}
            vms.append(
                GaugeFitVM(
                    code=fit.code,
                    channel=fit.channel,
                    timestep=fit.timestep,
                    window_start=None if fit.window is None else fit.window[0].isoformat(),
                    window_end=None if fit.window is None else fit.window[1].isoformat(),
                    n_pairs=fit.n_pairs,
                    nse=values.get("NSE"),
                    kge=values.get("KGE"),
                    pbias=values.get("PBIAS"),
                    r2=values.get("R2"),
                    note=fit.note,
                )
            )
    return vms


def _finite(value: float | None) -> float | None:
    """``value`` as a float, or ``None`` when it is missing or not finite (JSON has no NaN)."""
    if value is None:
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def to_hydrograph_points(
    pairs: AlignedPairs,
    *,
    low: pd.Series | None = None,
    high: pd.Series | None = None,
) -> list[dict[str, object]]:
    """``HydrographPointVM`` rows over every step of the common window, in date order.

    A step without the observed (or the simulated) value keeps its date
    with ``None``, so the plot breaks its line there instead of joining
    the values on each side. ``low`` and ``high`` (a calibrated model's
    band, indexed by date) add the two limits, ``None`` where the band
    has no value. The metrics are not computed from these points: they
    use :attr:`AlignedPairs.pairs`.
    """
    frame = pairs.calendar if pairs.calendar is not None else pairs.pairs
    points: list[dict[str, object]] = []
    for when, obs, sim in zip(frame.index, frame["obs"], frame["sim"], strict=True):
        values: dict[str, float | None] = {"observed": _finite(obs), "simulated": _finite(sim)}
        if low is not None and high is not None:
            values["low"] = _finite(low.get(when))
            values["high"] = _finite(high.get(when))
        point = HydrographPointVM(date=when.date().isoformat(), **values)
        points.append(point.model_dump(by_alias=True, exclude_unset=True))
    return points


def to_simulated_points(flow: pd.Series) -> list[dict[str, object]]:
    """``HydrographPointVM`` rows of a simulated flow alone: ``observed`` is ``None`` throughout.

    For a gauge without an observed value in the run's period, so the plot
    still shows the flow it would be compared with.
    """
    return [
        HydrographPointVM(
            date=when.date().isoformat(), observed=None, simulated=_finite(sim)
        ).model_dump(by_alias=True, exclude_unset=True)
        for when, sim in flow.sort_index().items()
    ]


__all__ = [
    "to_finding_vm",
    "to_gauge_fit_vms",
    "to_hydrograph_points",
    "to_landuse_slices",
    "to_project_meta",
    "to_simulated_points",
]
