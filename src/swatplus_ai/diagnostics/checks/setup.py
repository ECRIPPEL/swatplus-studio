"""Pre-run ``setup.*`` diagnostic checks.

These fourteen checks look only at parsed input files (they never require
simulation output) and together cover the structural problems that
cause SWAT+ to either refuse to start or to start and silently produce
nonsense. The SWAT+ Fortran core performs no pre-run validation (per a
review of existing SWAT+ tools in April 2026), so every finding here is
a gap nothing else in the ecosystem catches before a run wastes wall
time.

Each check is bound to a YAML rule (``src/swatplus_ai/diagnostics/rules/
setup_*.yaml``) via :func:`register_check`. The rule carries severity,
stage, ``requires``, and the ``{...}``-substituted message template; the
check returns ``CheckResult`` instances whose ``evidence`` fills those
placeholders. Keeping the substitution in the rule (instead of the
check) means YAML authors can retune wording without touching Python.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from swatplus_ai.diagnostics.registry import CheckResult, register_check

if TYPE_CHECKING:
    from swatplus_ai.parser.inputs.management_sch import ManagementSchedule, ScheduledOp
    from swatplus_ai.parser.txtinout import TxtInOutProject


@register_check("setup_files_present")
def setup_files_present(project: TxtInOutProject) -> CheckResult | None:
    """Flag a project whose ``object.cnt`` SWAT+ will not find.

    The other control files (``time.sim``, ``print.prt``, ``file.cio``,
    ``codes.bsn``, ``parameters.bsn``) are required by
    :meth:`TxtInOutProject.read`, which raises when one is missing or
    unparseable, so a parsed project always has them. ``object.cnt`` is
    optional for the parser, yet SWAT+ stops at startup without it
    (``basin_read_objs.f90``: "Cannot find object.cnt input file" when
    the file is absent or its ``file.cio`` slot is ``null``).
    """
    if project.object_cnt is not None:
        return None
    # Imported here: the parser package imports this one (drift records).
    from swatplus_ai.parser.inputs.file_cio import CioSlot

    name = project.file_cio.file_for(CioSlot("simulation", 4, "object.cnt"))
    if name is None:
        reason = "file.cio switches it off (slot 4 of the 'simulation' line is null)"
        name = "object.cnt"
    else:
        reason = f"file.cio names {name!r}, which is not in the project folder"
    return CheckResult(location=name, evidence={"file": name, "reason": reason})


@register_check("setup_sim_period_sanity")
def setup_sim_period_sanity(project: TxtInOutProject) -> list[CheckResult]:
    """Catch inverted year ranges, zero-length single-year runs, and short spans.

    Three distinct branches with two severities — inversion and
    zero-length are ``error``, short span is ``warning`` — the latter
    overridden on the :class:`CheckResult` so the rule's declared
    ``error`` severity doesn't incorrectly promote it.
    """
    ts = project.time_sim
    results: list[CheckResult] = []
    location = "time.sim"

    if ts.yrc_end < ts.yrc_start:
        reason = (
            f"Simulation year range is inverted: yrc_start={ts.yrc_start}, yrc_end={ts.yrc_end}"
        )
        results.append(
            CheckResult(
                location=location,
                evidence={
                    "reason": reason,
                    "yrc_start": ts.yrc_start,
                    "yrc_end": ts.yrc_end,
                },
            ),
        )
        return results

    if ts.yrc_end == ts.yrc_start and ts.day_end <= ts.day_start:
        reason = (
            f"Single-year simulation ends at or before start: "
            f"day_start={ts.day_start}, day_end={ts.day_end}"
        )
        results.append(
            CheckResult(
                location=location,
                evidence={
                    "reason": reason,
                    "day_start": ts.day_start,
                    "day_end": ts.day_end,
                },
            ),
        )
        return results

    span = ts.yrc_end - ts.yrc_start + 1
    if span < 2:
        reason = f"Simulation span of {span} year(s) may be too short for meaningful analysis"
        results.append(
            CheckResult(
                location=location,
                evidence={"reason": reason, "span": span},
                severity="warning",
            ),
        )
    return results


@register_check("setup_bsn_day_lag_max_as_float")
def setup_bsn_day_lag_max_as_float(
    project: TxtInOutProject,
) -> CheckResult | None:
    """Warn when ``parameters.bsn`` ``day_lag_max`` was serialized as a float.

    The canonical Fortran type is integer, but SWAT+ Editor < v3.1.0 writes
    it as ``0.00000``. Fortran list-directed I/O silently tolerates this, so
    the bug is only observable at parse time on our side — surfaced here as
    an actionable upgrade hint. Observed via
    :mod:`~swatplus_ai.diagnostics.drift` during parsing. The fixing
    Editor version comes from the drift record, not from the rule text,
    so the hint stays correct (and generic) when it is unknown.
    """
    for drift in project.drifts:
        if drift.file == "parameters.bsn" and drift.column == "day_lag_max":
            fixed = drift.fixed_in_version
            if fixed is not None:
                upgrade_hint = (
                    f"SWAT+ Editor versions before v{fixed} write it this way; "
                    f"upgrade to Editor v{fixed} or newer"
                )
            else:
                upgrade_hint = "This is a SWAT+ Editor writer bug; upgrade the Editor"
            return CheckResult(
                location="parameters.bsn",
                evidence={
                    "observed": drift.observed,
                    "fixed_in_version": fixed,
                    "upgrade_hint": upgrade_hint,
                },
            )
    return None


@register_check("setup_cal_parms_fused_limits")
def setup_cal_parms_fused_limits(project: TxtInOutProject) -> CheckResult | None:
    """Warn about ``cal_parms.cal`` rows whose two limits have no blank between them.

    SWAT+ reads each row list-directed (``read (107,*,iostat=eof)
    cal_parms(i)`` in cal_parm_read.f90), so ``0.0000011000000.00000``
    is one token it cannot read as ``abs_min``; the row's ``abs_min``,
    ``abs_max`` and ``units`` are not taken from the file, and the read
    error is not reported (only ``eof < 0`` is tested). The parser
    splits the pair and records the row as drift; this check reports
    those records.
    """
    rows = [
        d.observed
        for d in project.drifts
        if d.file == "cal_parms.cal" and d.column == "abs_min abs_max"
    ]
    if not rows:
        return None
    return CheckResult(
        location="cal_parms.cal",
        evidence={"count": len(rows), "rows": "; ".join(rows)},
    )


@register_check("setup_sft_plant_layout")
def setup_sft_plant_layout(project: TxtInOutProject) -> CheckResult | None:
    """Warn about plant soft-calibration group layouts SWAT+ reads differently.

    ``pl_read_parms_cal.f90`` and ``pl_read_regions_cal.f90`` read a
    group line (``name plants parms nspu`` and ``name lum_num nspu``)
    and a sub-header only for a group with rows. The parsers read the
    files as written and record as drift a ``plant_gro.sft`` group line
    with targets but only two values, and a sub-header after an empty
    group that another group follows; this check reports those records.
    """
    issues = [
        f"{d.file}, {d.observed} (SWAT+ expects {d.expected_by_fortran})"
        for d in project.drifts
        if d.file in ("plant_parms.sft", "plant_gro.sft") and d.column == "<group layout>"
    ]
    if not issues:
        return None
    files = sorted({i.split(",", 1)[0] for i in issues})
    return CheckResult(
        location=", ".join(files),
        evidence={"count": len(issues), "issues": "; ".join(issues)},
    )


WARMUP_MIN_YEARS = 3  # a modeller's rule of thumb: 3 to 5 warm-up years


@register_check("setup_warmup_length")
def setup_warmup_length(project: TxtInOutProject) -> CheckResult | None:
    """Warn when the warm-up is shorter than 3 years; an error when it covers the whole run.

    The warm-up is ``print.prt`` ``nyskip``: SWAT+ starts the soil water,
    aquifers and plants from the values of the input files and prints,
    and sums into the average annual outputs, only the years after it
    (``time_control.f90``: ``time%yrs > pco%nyskip``), so a ``nyskip``
    of the run's length or more prints no year. Three to five warm-up
    years are a modeller's rule of thumb for those stores to move away
    from their initial values; the SWAT+ documentation gives no number.
    A longer warm-up is not reported: it only costs run time. Skipped
    when ``span <= 0``, which :func:`setup_sim_period_sanity` reports.
    """
    ts = project.time_sim
    nyskip = project.print_prt.nyskip
    span = ts.yrc_end - ts.yrc_start + 1
    if span <= 0:
        return None
    evidence: dict[str, object] = {
        "nyskip": nyskip,
        "span": span,
        "recommended": f"{WARMUP_MIN_YEARS} to 5 years",
    }
    if nyskip >= span:
        reason = (
            f"The warm-up (print.prt nyskip = {nyskip}) covers the whole {span}-year run "
            f"({ts.yrc_start}-{ts.yrc_end}): SWAT+ prints only the years after the warm-up, "
            "so this run prints none. Lengthen the run (time.sim) or shorten the warm-up."
        )
        return CheckResult(
            location="print.prt",
            evidence={"reason": reason, **evidence},
            severity="error",
        )
    if nyskip >= WARMUP_MIN_YEARS:
        return None
    years = (
        "no warm-up" if nyskip == 0 else f"a warm-up of {nyskip} year{'s' if nyskip > 1 else ''}"
    )
    earlier = WARMUP_MIN_YEARS - nyskip
    reason = (
        f"The run has {years} (print.prt nyskip = {nyskip}): the printed years start close to "
        "the initial soil water, aquifer storage and plant cover of the input files. "
        f"3 to 5 warm-up years are recommended; to keep the printed years, start the run "
        f"{earlier} year{'s' if earlier > 1 else ''} earlier (time.sim) and set nyskip to "
        f"{WARMUP_MIN_YEARS}."
    )
    return CheckResult(location="print.prt", evidence={"reason": reason, **evidence})


def _op_is_hu_scheduled(op: ScheduledOp) -> bool:
    return op.hu_sch > 0.0


def _schedule_is_homogeneous(schedule: ManagementSchedule) -> bool:
    if len(schedule.ops) <= 1:
        return True
    first = _op_is_hu_scheduled(schedule.ops[0])
    return all(_op_is_hu_scheduled(op) is first for op in schedule.ops[1:])


@register_check("setup_mgt_date_order")
def setup_mgt_date_order(project: TxtInOutProject) -> list[CheckResult]:
    """Flag management schedules whose operations are not in ascending order.

    Mixed-regime schedules (some ops heat-unit-scheduled, others
    date-scheduled) are skipped: SWAT+ resolves them at runtime in a
    way that makes a purely-textual ordering check ambiguous. A one-op
    or zero-op schedule is vacuously ordered.
    """
    results: list[CheckResult] = []
    for schedule in project.management_sch.schedules:
        if len(schedule.ops) < 2 or not _schedule_is_homogeneous(schedule):
            continue
        hu_mode = _op_is_hu_scheduled(schedule.ops[0])
        prev = schedule.ops[0]
        for idx, op in enumerate(schedule.ops[1:], start=1):
            if hu_mode:
                in_order = op.hu_sch >= prev.hu_sch
                prior_repr = f"hu_sch={prev.hu_sch:.4f} ({prev.op_typ})"
                current_repr = f"hu_sch={op.hu_sch:.4f} ({op.op_typ})"
            else:
                in_order = (op.mon, op.day) >= (prev.mon, prev.day)
                prior_repr = f"{prev.mon:02d}-{prev.day:02d} ({prev.op_typ})"
                current_repr = f"{op.mon:02d}-{op.day:02d} ({op.op_typ})"
            if not in_order:
                results.append(
                    CheckResult(
                        location=f"management.sch:{schedule.name}",
                        evidence={
                            "schedule": schedule.name,
                            "op_index": idx,
                            "prior": prior_repr,
                            "current": current_repr,
                        },
                    ),
                )
            prev = op
    return results


# object.cnt column, project attribute of the .con file, its file name. The
# SWAT-DEG channels of chandeg.con are counted in lcha (``sp_ob%chandeg``,
# the 16th count of ``spatial_objects`` in hydrograph_module.f90); cha counts
# the channels of channel.con, which SWAT+ai does not read.
_OBJECT_CON_PAIRS: tuple[tuple[str, str, str], ...] = (
    ("hru", "hru_con", "hru.con"),
    ("lcha", "chandeg_con", "chandeg.con"),
    ("aqu", "aquifer_con", "aquifer.con"),
    ("res", "reservoir_con", "reservoir.con"),
    ("rtu", "rout_unit_con", "rout_unit.con"),
)


@register_check("setup_object_count_consistency")
def setup_object_count_consistency(project: TxtInOutProject) -> list[CheckResult]:
    """Compare ``object.cnt`` declared counts against ``*.con`` actual rows.

    A mismatch means either ``object.cnt`` was hand-edited to the wrong
    number (common when users delete rows from a ``.con`` without
    regenerating the inventory) or the project is half-migrated between
    watershed delineations. Either is a hard error: SWAT+ sizes arrays
    off ``object.cnt`` and will index out-of-range on a low count or
    leak uninitialised rows on a high one.

    When the corresponding ``.con`` parser came back ``None`` (file
    absent), we skip only that pair — the ``rule.requires`` check
    already gated on ``object_cnt`` itself being present.
    """
    object_cnt = project.object_cnt
    assert object_cnt is not None  # guaranteed by rule.requires gate
    results: list[CheckResult] = []
    for obj, con_attr, con_file in _OBJECT_CON_PAIRS:
        con = getattr(project, con_attr)
        if con is None:
            continue
        declared = getattr(object_cnt, obj)
        actual = len(con.rows)
        if declared != actual:
            results.append(
                CheckResult(
                    location="object.cnt",
                    evidence={
                        "object": obj,
                        "file": con_file,
                        "declared": declared,
                        "actual": actual,
                    },
                ),
            )
    return results


# codes.bsn pet (basin_module.f90, SWAT+ 61.0.2.61).
_PET_METHOD_NAME: dict[int, str] = {
    0: "Priestley-Taylor",
    1: "Penman-Monteith",
    2: "Hargreaves",
    3: "read from files",
}
_PET_FROM_FILES = 3

# The weather each method reads (et_pot.f90): Priestley-Taylor the net
# radiation (solar radiation, humidity for the long-wave term) and the
# temperature, Penman-Monteith those and the wind, Hargreaves the
# temperature only. pet=3 reads each station's pet file instead.
_PET_REQUIRED_VARS: dict[int, tuple[str, ...]] = {
    0: ("tmp", "slr", "hmd"),
    1: ("tmp", "slr", "hmd", "wnd"),
    2: ("tmp",),
}
_WEATHER_VARS = ("pcp", "tmp", "slr", "hmd", "wnd")


def _pet_var_is_simulated(value: str | None) -> bool:
    """Weather-station cell is ``sim`` (WGN-generated), not observed."""
    return value == "sim"


@register_check("setup_pet_method_vs_climate")
def setup_pet_method_vs_climate(project: TxtInOutProject) -> list[CheckResult]:
    """Warn when the weather the PET method reads is generated at every station.

    One finding names every variable of the method (``_PET_REQUIRED_VARS``)
    that all stations take from the weather generator (``sim`` in
    ``weather-sta.cli``), and the variables some station observes.
    ``pet=3`` (read from files) needs a pet file on every station.
    """
    codes = project.codes_bsn
    sta = project.weather_sta
    if sta is None or not sta.rows:
        return []
    pet = codes.pet
    method = _PET_METHOD_NAME.get(pet, f"code={pet}")
    location = "codes.bsn"
    results: list[CheckResult] = []

    if pet == _PET_FROM_FILES:
        missing = [r.name for r in sta.rows if r.pet is None or _pet_var_is_simulated(r.pet)]
        if missing:
            reason = (
                f"codes.bsn pet={pet} ({method}) expects each station to name a pet file, "
                f"but {len(missing)} station(s) do not: {', '.join(missing)}"
            )
            results.append(
                CheckResult(
                    location=location,
                    evidence={
                        "reason": reason,
                        "pet": pet,
                        "method": method,
                        "stations": list(missing),
                    },
                ),
            )
        return results

    needed = _PET_REQUIRED_VARS.get(pet, ())
    generated = [
        var for var in needed if all(_pet_var_is_simulated(getattr(row, var)) for row in sta.rows)
    ]
    if not generated:
        return results
    observed = [
        var
        for var in _WEATHER_VARS
        if any(
            getattr(row, var) is not None and not _pet_var_is_simulated(getattr(row, var))
            for row in sta.rows
        )
    ]
    reason = (
        f"codes.bsn pet={pet} ({method}) uses {', '.join(needed)}; every weather station "
        f"({len(sta.rows)}) generates {', '.join(generated)} (weather-sta.cli 'sim'), so the "
        "potential ET comes from the weather generator"
        + (f"; observed: {', '.join(observed)}" if observed else "; no variable is observed")
    )
    results.append(
        CheckResult(
            location=location,
            evidence={
                "reason": reason,
                "pet": pet,
                "method": method,
                "needs": list(needed),
                "generated": generated,
                "observed": observed,
                "stations": len(sta.rows),
            },
        ),
    )
    return results


__all__ = [
    "setup_bsn_day_lag_max_as_float",
    "setup_files_present",
    "setup_mgt_date_order",
    "setup_object_count_consistency",
    "setup_pet_method_vs_climate",
    "setup_sim_period_sanity",
    "setup_warmup_length",
]


# Rows named in the older-Editor checks below; the rest are counted.
_MAX_ROWS_NAMED = 10


def _named(items: list[str]) -> str:
    hidden = len(items) - _MAX_ROWS_NAMED
    return ", ".join(items[:_MAX_ROWS_NAMED]) + (f" (+{hidden} more)" if hidden > 0 else "")


@register_check("setup_sol_null_values")
def setup_sol_null_values(project: TxtInOutProject) -> CheckResult | None:
    """Warn about the literal ``null`` in numeric ``soils.sol`` values.

    SWAT+ Editor before v3.0.6 wrote ``null`` for missing soil values.
    ``soil_db_read.f90`` reads each row list-directed and tests only for
    the end of the file, so the failed read is silent and that value and
    the ones after it on the line keep the ``soil_data_module.f90``
    defaults. The parser applies those defaults and records each
    ``null`` as drift; this check reports the records.
    """
    nulls = [
        f"{d.observed.removesuffix(': null')} {d.column}"
        for d in project.drifts
        if d.file == "soils.sol" and d.category == "tool_bug"
    ]
    if not nulls:
        return None
    return CheckResult(
        location="soils.sol",
        evidence={"count": len(nulls), "values": _named(nulls)},
    )


@register_check("setup_hru_data_ids")
def setup_hru_data_ids(project: TxtInOutProject) -> CheckResult | None:
    """Warn when ``hru-data.hru`` ids make SWAT+ skip, overwrite or leave out records.

    ``hru_read.f90`` takes the largest id as the record count
    (``imax = Max(imax,i)``), allocates ``hru_db(0:imax)``, reads ``imax``
    records and stores each at the index of its id. So with ids from 0
    the last record is not read, a repeated id overwrites the earlier
    record, and ids above the record count leave indices unfilled. SWAT+
    Editor v3.2.1 and newer write sequential ids from 1.
    """
    rows = project.hru_data.rows
    ids = [r.id for r in rows]
    if ids == list(range(1, len(ids) + 1)):
        return None
    imax = max(ids, default=0)
    read = rows[: max(imax, 0)]
    unread = [r.name for r in rows[len(read) :]]
    seen: dict[int, str] = {}
    overwritten: list[str] = []
    for r in read:
        if r.id in seen:
            overwritten.append(f"{seen[r.id]} by {r.name} (id {r.id})")
        seen[r.id] = r.name
    unfilled = [i for i in range(1, imax + 1) if i not in seen]
    effects = []
    if unread:
        effects.append(f"not read: {_named(unread)}")
    if overwritten:
        effects.append(f"overwritten: {_named(overwritten)}")
    if unfilled:
        effects.append(f"ids with no record: {_named([str(i) for i in unfilled])}")
    if not effects:
        return None  # 1 to n in another order: every record lands at its id
    return CheckResult(
        location="hru-data.hru",
        evidence={
            "count": len(rows),
            "first": ids[0] if ids else 0,
            "largest": imax,
            "effects": "; ".join(effects),
        },
    )


@register_check("setup_cha_min_width_depth")
def setup_cha_min_width_depth(project: TxtInOutProject) -> CheckResult | None:
    """Warn about ``hyd-sed-lte.cha`` widths or depths below 0.001 m.

    SWAT+ Editor v3.1.2 sets 0.001 as the minimum ``wd`` and ``dp`` "due
    to error in values less that 0.001 introduced in 61.0.2" (Editor
    changelog); ``sd_hydsed_read.f90`` applies no minimum, and the
    rating curve and Muskingum set-up divide by terms built from them.
    """
    table = project.hyd_sed_lte_cha
    if table is None:
        return None
    small = [
        f"{r.name} (wd {r.wd:g}, dp {r.dp:g})" for r in table.rows if r.wd < 0.001 or r.dp < 0.001
    ]
    if not small:
        return None
    return CheckResult(
        location="hyd-sed-lte.cha",
        evidence={"count": len(small), "channels": _named(small)},
    )


# HRUs per subbasin below which the basin is flagged (mean over the
# subbasins), and the count at or below which a subbasin is named. The
# SWAT and QSWAT+ documentation gives no figure: QSWAT+'s dominant
# options make one HRU per subbasin and its multiple-HRU thresholds more;
# these are the modeller's rule of thumb (about 20 per subbasin is good,
# 2 is too few).
_FEW_HRUS_PER_SUBBASIN = 10
_SUBBASIN_FEW_HRUS = 2


def _hrus_per_subbasin(project: TxtInOutProject) -> dict[int, int]:
    from collections import Counter

    from swatplus_ai.metrics.balance import hru_subbasins

    try:
        return dict(Counter(hru_subbasins(project).values()))
    except Exception:  # no basin graph for this layout: nothing to count by subbasin
        return {}


def _basin_area_km2(project: TxtInOutProject) -> float:
    if project.hru_con is None:
        return 0.0
    return sum(row.area for row in project.hru_con.rows) / 100.0


@register_check("setup_hru_few_per_subbasin")
def setup_hru_few_per_subbasin(project: TxtInOutProject) -> CheckResult | None:
    """Warn when the subbasins have few HRUs on average.

    Each HRU is one combination of land use, soil and slope band; few of
    them per subbasin means each subbasin's landscape is represented by
    few combinations (QSWAT+'s dominant land use / soil / slope and
    dominant HRU options give one HRU per subbasin). HRUs join the
    subbasin of their routing unit (``rout_unit.def`` / ``.ele`` and the
    basin graph).
    """
    counts = _hrus_per_subbasin(project)
    if not counts:
        return None
    hrus = sum(counts.values())
    mean = hrus / len(counts)
    if mean >= _FEW_HRUS_PER_SUBBASIN:
        return None
    area = _basin_area_km2(project)
    return CheckResult(
        location="hru-data.hru",
        evidence={
            "hrus": hrus,
            "subbasins": len(counts),
            "mean": round(mean, 1),
            "threshold": _FEW_HRUS_PER_SUBBASIN,
            "area_km2": round(area, 1),
            "subbasin_km2": round(area / len(counts), 1),
        },
    )


@register_check("setup_hru_subbasins_with_few_hrus")
def setup_hru_subbasins_with_few_hrus(project: TxtInOutProject) -> CheckResult | None:
    """Warn about subbasins with one or two HRUs (named, with their HRU count)."""
    counts = _hrus_per_subbasin(project)
    few = sorted((n, sub) for sub, n in counts.items() if n <= _SUBBASIN_FEW_HRUS)
    if not few:
        return None
    return CheckResult(
        location="hru-data.hru",
        evidence={
            "count": len(few),
            "subbasins_total": len(counts),
            "threshold": _SUBBASIN_FEW_HRUS,
            "subbasins": _named([f"{sub} ({n} HRU{'s' if n > 1 else ''})" for n, sub in few]),
        },
    )
