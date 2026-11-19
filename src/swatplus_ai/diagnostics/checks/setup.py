"""Pre-run ``setup.*`` diagnostic checks.

These checks look only at parsed input files (they never require
simulation output) and cover the structural problems that cause SWAT+
to either refuse to start or to start and silently produce nonsense:
SWAT+ notes some of them in ``diagnostics.out`` and passes over others
without a word.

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
    from swatplus_ai.parser.inputs.management_sch import ScheduledOp
    from swatplus_ai.parser.txtinout import TxtInOutProject


# What happens without each required input (SWAT+ 61.0.2.61 reads an empty
# table, or keeps its defaults for a control file: parser/defaults.py).
# Error when the model cannot run; warning when it runs without something
# complementary. A file file.cio names that is not in the folder is always
# an error.
_MISSING_ERRORS: dict[str, str] = {
    "time.sim": "SWAT+ falls back to its default period, year 0, and simulates no real year",
    "print.prt": "SWAT+ prints no output (no object is printed by default)",
    "hru-data.hru": "the HRUs have no land use, soil, hydrology or topography",
    "soils.sol": "the HRUs have no soil",
    "landuse.lum": "the HRUs have no land use (no plants, management or curve numbers)",
    "plant.ini": "the HRUs start with no plants",
    "hydrology.hyd": "the HRUs have no hydrology parameters (all zero)",
    "topography.hyd": "the HRUs have no slope or slope length",
    "weather-sta.cli": (
        "there is no weather station: no precipitation or temperature reaches the model"
    ),
}
_MISSING_WARNINGS: dict[str, str] = {
    "codes.bsn": "SWAT+ uses its default model options",
    "parameters.bsn": "SWAT+ uses its default basin parameters",
    "management.sch": "the HRUs run with no management schedule",
}
_IMPORT_WGN = "import your weather generator data in the SWAT+ Editor"
# Folders, not files.
_PATH_SECTIONS = frozenset({"pcp_path", "tmp_path", "slr_path", "hmd_path", "wnd_path", "out_path"})
# Objects object.cnt counts and the file.cio slots (section, index) of the
# files they need: their .con file and their data files.
_OBJECT_FILES: tuple[tuple[str, str, tuple[tuple[str, int], ...]], ...] = (
    ("hru", "HRUs", (("connect", 1),)),
    (
        "rtu",
        "routing units",
        (("connect", 3), ("routing_unit", 1), ("routing_unit", 2), ("routing_unit", 3)),
    ),
    ("aqu", "aquifers", (("connect", 5), ("aquifer", 1), ("aquifer", 2))),
    (
        "res",
        "reservoirs",
        (
            ("connect", 8),
            ("reservoir", 1),
            ("reservoir", 2),
            ("reservoir", 3),
            ("reservoir", 4),
            ("reservoir", 5),
        ),
    ),
    (
        "lcha",
        "SWAT-DEG channels",
        (("connect", 13), ("channel", 1), ("channel", 5), ("channel", 6), ("channel", 7)),
    ),
)


def missing_defaults(project: TxtInOutProject) -> frozenset[str]:
    """Default names of the required inputs that are missing (read as SWAT+'s stand-ins)."""
    return frozenset(m.default for m in project.missing_inputs)


def _slot_default(section: str, index: int) -> str:
    from swatplus_ai.parser.defaults import CIO_SLOT_DEFAULTS

    names = CIO_SLOT_DEFAULTS.get(section, ())
    return names[index - 1] if 0 < index <= len(names) else f"{section} slot {index}"


# The .con file of each object type object.cnt counts.
_CON_COUNTS: dict[str, str] = {
    "hru.con": "hru",
    "hru-lte.con": "lhru",
    "rout_unit.con": "rtu",
    "gwflow.con": "gwfl",
    "aquifer.con": "aqu",
    "aquifer2d.con": "aqu2d",
    "channel.con": "cha",
    "reservoir.con": "res",
    "recall.con": "rec",
    "exco.con": "exco",
    "delratio.con": "dlr",
    "outlet.con": "out",
    "chandeg.con": "lcha",
}
# Data files of counted objects: the object.cnt counts that use each one.
_DATA_COUNTS: dict[str, tuple[str, ...]] = {
    "initial.cha": ("cha", "lcha"),
    "nutrients.cha": ("cha", "lcha"),
    "temperature.cha": ("cha", "lcha"),
    "channel.cha": ("cha",),
    "hydrology.cha": ("cha",),
    "sediment.cha": ("cha",),
    "channel-lte.cha": ("lcha",),
    "hyd-sed-lte.cha": ("lcha",),
    "initial.res": ("res",),
    "reservoir.res": ("res",),
    "hydrology.res": ("res",),
    "sediment.res": ("res",),
    "nutrients.res": ("res",),
    "weir.res": ("res",),
    "res_rel.dtl": ("res",),
    "rout_unit.def": ("rtu",),
    "rout_unit.ele": ("rtu",),
    "rout_unit.rtu": ("rtu",),
    "rout_unit.dr": ("rtu",),
    "hru-lte.hru": ("lhru",),
    "soils_lte.sol": ("lhru",),
    "initial.aqu": ("aqu",),
    "aquifer.aqu": ("aqu",),
    "exco.exc": ("exco",),
    "exco_om.exc": ("exco",),
    "recall.rec": ("rec",),
    "delratio.del": ("dlr",),
    "dr_om.del": ("dlr",),
    "animal.hrd": ("hrd",),
    "herd.hrd": ("hrd",),
    "ranch.hrd": ("hrd",),
}
# Files only the optional constituents (pesticides, pathogens, metals, salts) read.
_CONSTITUENT_FILES = frozenset(
    {
        "constituents.cs",
        "exco_pest.exc",
        "exco_path.exc",
        "exco_hmet.exc",
        "exco_salt.exc",
        "dr_pest.del",
        "dr_path.del",
        "dr_hmet.del",
        "dr_salt.del",
        "pathogens.pth",
        "metals.mtl",
        "salt.slt",
        "pest_hru.ini",
        "pest_water.ini",
        "path_hru.ini",
        "path_water.ini",
        "hmet_hru.ini",
        "hmet_water.ini",
        "salt_hru.ini",
        "salt_water.ini",
    }
)
# landuse.lum column -> the structural or database file its names point to.
_LANDUSE_FILES: dict[str, str] = {
    "tiledrain.str": "tile",
    "septic.str": "sep",
    "filterstrip.str": "vfs",
    "grassedww.str": "grww",
    "bmpuser.str": "bmp",
    "urban.urb": "urban",
}


def _used_land_uses(project: TxtInOutProject) -> list[object]:
    used = {r.lu_mgt for r in project.hru_data.rows}
    return [r for r in project.landuse_lum.rows if r.name in used]


def _why_not_needed(project: TxtInOutProject, section: str, default: str) -> str | None:
    """Why nothing switched on uses a file (a missing one is then a warning), else None.

    SWAT+ opens every file file.cio names and reads a missing one as
    empty; that stops the run as set up only when something switched on
    uses the file: objects object.cnt counts, codes.bsn options, weather
    stations, land uses or HRUs that name its rows.
    """
    cnt = project.object_cnt

    def counted(*fields: str) -> bool:
        return cnt is not None and any(getattr(cnt, f, 0) > 0 for f in fields)

    sta = project.weather_sta.rows if project.weather_sta is not None else ()
    if section == "chg":
        return "it is read only for calibration"
    if section == "regions":
        return "it only groups the outputs"
    if default in _CONSTITUENT_FILES:
        return "it is read only for pesticides, pathogens, metals or salts"
    if default == "pet.cli" and project.codes_bsn.pet != 3:
        return f"it is read only with codes.bsn pet = 3 (pet = {project.codes_bsn.pet})"
    if default == "atmodep.cli" and not any(r.atmo_dep for r in sta):
        return "no weather station names a deposition station"
    if section == "climate" and default[:3] in ("pcp", "tmp", "slr", "hmd", "wnd"):
        var = default[:3]
        if not any(getattr(r, var) not in (None, "sim") for r in sta):
            return f"every weather station generates {var}"
    if default in _CON_COUNTS and not counted(_CON_COUNTS[default]):
        return f"object.cnt counts no {_CON_COUNTS[default]} objects"
    if default in _DATA_COUNTS and not counted(*_DATA_COUNTS[default]):
        return f"object.cnt counts no {' or '.join(_DATA_COUNTS[default])} objects"
    lums = _used_land_uses(project)
    if default == "management.sch" and not any(getattr(r, "mgt", None) for r in lums):
        return "no land use names a management schedule"
    if default in _LANDUSE_FILES and not any(
        getattr(r, _LANDUSE_FILES[default], None) for r in lums
    ):
        return f"no land use names one ({_LANDUSE_FILES[default]})"
    hrus = project.hru_data.rows
    if default in ("wetland.wet", "hydrology.wet") and not any(r.surf_stor for r in hrus):
        return "no HRU names a wetland (surf_stor)"
    if default == "snow.sno" and not any(r.snow for r in hrus):
        return "no HRU names a snow parameter set"
    if default == "field.fld" and not any(r.field for r in hrus):
        return "no HRU names a field"
    if default == "soil_plant.ini" and not any(r.soil_plant_init for r in hrus):
        return "no HRU names one (soil_plant_init)"
    if default == "lum.dtl":
        mgts = {getattr(r, "mgt", None) for r in lums}
        if not any(s.autos for s in project.management_sch.schedules if s.name in mgts):
            return "no schedule names a decision table"
    return None


def _named_but_absent(project: TxtInOutProject) -> tuple[list[str], list[str]]:
    """Case 2: files file.cio names that are not in the project folder.

    An error when something switched on uses the file; a warning, saying
    why, when nothing does (SWAT+ then runs as set up).
    """
    from swatplus_ai.parser.defaults import CIO_SLOT_DEFAULTS

    items: list[str] = []
    unneeded: list[str] = []
    for section in CIO_SLOT_DEFAULTS:
        line = project.file_cio.section(section)
        if line is None:
            continue
        for index, name in enumerate(line.files, start=1):
            if name is None or (project.folder / name).is_file():
                continue
            if section == "climate" and index == 1 and name.lower().endswith(".ncw"):
                continue  # netCDF station table: not a text file SWAT+ai reads
            default = _slot_default(section, index)
            why = None if default in _MISSING_ERRORS else _why_not_needed(project, section, default)
            if why is not None:
                unneeded.append(
                    f"{name} (named in file.cio, not in the project folder): not needed as the "
                    f"project is set up, {why}"
                )
                continue
            effect = (
                _MISSING_ERRORS.get(default)
                or _MISSING_WARNINGS.get(default)
                or ("no weather generator data" if default == "weather-wgn.cli" else None)
                or "SWAT+ finds no file and reads it as empty"
            )
            items.append(f"{name} (named in file.cio, not in the project folder): {effect}")
    return items, unneeded


def _null_required(project: TxtInOutProject) -> tuple[list[str], list[str]]:
    """Required inputs file.cio has null (or no line) for: errors and warnings."""
    errors: list[str] = []
    warnings: list[str] = []
    for missing in project.missing_inputs:
        if missing.reason == "not in the project folder":
            continue  # case 2 lists it
        if missing.default in _MISSING_ERRORS:
            errors.append(f"{missing.file} ({missing.reason}): {_MISSING_ERRORS[missing.default]}")
        else:
            effect = _MISSING_WARNINGS.get(missing.default, "SWAT+ reads none")
            warnings.append(f"{missing.file} ({missing.reason}): {effect}")
    return errors, warnings


def _codes_need_files(project: TxtInOutProject) -> list[str]:
    """Case 1: a codes.bsn option on whose file file.cio does not list (errors).

    In 61.0.2.61 the PET read from files (``pet = 3``) is the one codes.bsn
    option that reads a file named in file.cio (``pet.cli``, climate slot 3).
    """
    if project.codes_bsn.pet != 3:
        return []
    line = project.file_cio.section("climate")
    name = line.files[2] if line is not None and len(line.files) > 2 else None
    if name is not None:
        return []  # named: case 2 checks that it exists
    return [
        "pet.cli (null in file.cio, climate line, slot 3): codes.bsn pet = 3 reads the potential "
        "ET from files, but file.cio lists none"
    ]


def _counted_objects(project: TxtInOutProject) -> list[str]:
    """Case 4: objects object.cnt counts whose files file.cio has null (warnings)."""
    cnt = project.object_cnt
    if cnt is None:
        return []
    gwflow = getattr(project.codes_bsn, "gwflow", 0) == 1
    items: list[str] = []
    for count, label, slots in _OBJECT_FILES:
        objects = getattr(cnt, count)
        if objects == 0 or (count == "aqu" and gwflow):
            continue
        nulls = []
        for section, index in slots:
            line = project.file_cio.section(section)
            name = line.files[index - 1] if line is not None and len(line.files) >= index else None
            if name is None:
                nulls.append(_slot_default(section, index))
        if nulls:
            items.append(
                f"{label}: object.cnt counts {objects}, but file.cio has null for "
                f"{', '.join(nulls)}"
            )
    return items


def _weather_items(project: TxtInOutProject) -> list[str]:
    """Missing weather generator data and observed precipitation (warnings)."""
    sta = project.weather_sta
    if sta is None or not sta.rows:
        return []
    items: list[str] = []
    wgn = project.weather_wgn
    line = project.file_cio.section("climate")
    wgn_name = line.files[1] if line is not None and len(line.files) > 1 else None
    if wgn_name is None:
        items.append(
            f"weather-wgn.cli (null in file.cio): no weather generator data; {_IMPORT_WGN}"
        )
    elif wgn is not None and not wgn.stations:
        items.append(f"{wgn_name} (no station in it): no weather generator data; {_IMPORT_WGN}")
    elif wgn is not None:
        no_wgn = [r.name for r in sta.rows if r.wgn is None]
        if no_wgn:
            items.append(
                f"weather generator: {len(no_wgn)} weather station(s) name none "
                f"({_named(no_wgn)}); {_IMPORT_WGN}"
            )
    if all(r.pcp is None or r.pcp == "sim" for r in sta.rows):
        items.append(
            f"observed precipitation: none, every weather station ({len(sta.rows)}) "
            "generates it (weather-sta.cli pcp = sim)"
        )
    return items


def _missing_items(project: TxtInOutProject) -> list[tuple[str, str]]:
    """``(severity, text)`` of every missing input file or data, errors first."""
    # Imported here: the parser package imports this one (drift records).
    from swatplus_ai.parser.inputs.file_cio import CioSlot

    errors: list[str] = []
    if project.object_cnt is None:
        name = project.file_cio.file_for(CioSlot("simulation", 4, "object.cnt"))
        if name is None:
            errors.append("object.cnt (null in file.cio): SWAT+ stops at startup")
    absent, unneeded = _named_but_absent(project)
    errors.extend(absent)
    null_errors, warnings = _null_required(project)
    errors.extend(null_errors)
    warnings.extend(unneeded)
    errors.extend(_codes_need_files(project))
    warnings.extend(_counted_objects(project))
    warnings.extend(_weather_items(project))
    return [("error", e) for e in errors] + [("warning", w) for w in warnings]


@register_check("setup_files_present")
def setup_files_present(project: TxtInOutProject) -> CheckResult | None:
    """List the input files and data the project is missing, in one finding.

    Errors (the model cannot run as set up): a file ``file.cio`` names
    that is not in the folder and that something switched on uses (a
    warning when nothing does); ``object.cnt`` switched off; a required
    file the model cannot simulate without (period, output, HRUs, soils,
    land use, plants, hydrology, topography, weather stations) switched
    off; a ``codes.bsn`` option whose file ``file.cio`` does not list
    (``pet = 3`` without ``pet.cli``). Warnings: complementary files
    switched off (model codes, basin parameters, management schedules),
    objects ``object.cnt`` counts whose files are switched off, missing
    weather generator data and no observed precipitation. The finding is
    an error when any item is.
    """
    items = _missing_items(project)
    if not items:
        return None
    errors = [text for severity, text in items if severity == "error"]
    warnings = [text for severity, text in items if severity == "warning"]
    parts = []
    if errors:
        parts.append("Errors: " + "; ".join(errors) + ".")
    if warnings:
        parts.append(("Warnings: " if errors else "") + "; ".join(warnings) + ".")
    return CheckResult(
        location="file.cio",
        evidence={
            "count": len(items),
            "details": " ".join(parts),
            "items": [{"severity": sev, "text": text} for sev, text in items],
        },
        severity="error" if errors else "warning",
    )


def _days_in_year(year: int) -> int:
    leap = year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)
    return 366 if leap else 365


def run_days(project: TxtInOutProject) -> tuple[int, int]:
    """First day of the first year and last day of the last year that SWAT+ runs.

    ``time.sim`` day 0 means the first day of the start year
    (``time_read.f90``: ``if (time%day_start <= 0) time%day_start = 1``)
    and the last day of the end year (``time_control.f90`` takes the
    year's last day unless ``day_end > 0``).
    """
    ts = project.time_sim
    start = ts.day_start if ts.day_start > 0 else 1
    end = ts.day_end if ts.day_end > 0 else _days_in_year(ts.yrc_end)
    return start, min(end, _days_in_year(ts.yrc_end))


@register_check("setup_sim_period_sanity")
def setup_sim_period_sanity(project: TxtInOutProject) -> CheckResult | None:
    """Catch an inverted year range, or a one-year run that ends before it starts.

    Day 0 counts as the first day of the start year and the last day of
    the end year, as SWAT+ reads it, so ``0 2010 0 2010`` runs all of
    2010. A short run is not reported here: the warm-up rule covers it.
    """
    ts = project.time_sim
    location = "time.sim"
    if ts.yrc_end < ts.yrc_start:
        reason = (
            f"time.sim ends in {ts.yrc_end}, before it starts in {ts.yrc_start}: "
            "SWAT+ runs no day. Swap yrc_start and yrc_end."
        )
        return CheckResult(
            location=location,
            evidence={"reason": reason, "yrc_start": ts.yrc_start, "yrc_end": ts.yrc_end},
        )
    start, end = run_days(project)
    if ts.yrc_end == ts.yrc_start and end < start:
        reason = (
            f"time.sim runs one year ({ts.yrc_start}) but ends on day {end}, before it "
            f"starts on day {start}: SWAT+ runs no day. Set day_end after day_start, "
            "or 0 for the last day of the year."
        )
        return CheckResult(
            location=location,
            evidence={"reason": reason, "day_start": ts.day_start, "day_end": ts.day_end},
        )
    return None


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


WARMUP_MIN_YEARS = 1  # SWAT+ I/O docs, sw_init: "a warm-up period of at least 1 year"
WARMUP_RECOMMENDED_YEARS = 3  # modelling practice: 3 or more


@register_check("setup_warmup_length")
def setup_warmup_length(project: TxtInOutProject) -> CheckResult | None:
    """Warn when the warm-up is under 3 years; an error when it covers the whole run.

    The warm-up is ``print.prt`` ``nyskip``: SWAT+ starts the soil water,
    aquifers and plants from the values of the input files and prints,
    and sums into the average annual outputs, only the years after it
    (``time_control.f90``: ``time%yrs > pco%nyskip``), so a ``nyskip``
    of the run's length or more prints no year. The SWAT+ I/O
    documentation recommends at least 1 year (``sw_init``); 3 or more
    are modelling practice. ``print.prt`` ``yrc_start`` delays the daily
    outputs only, so it is named but does not replace the warm-up. A
    longer warm-up is not reported: it only costs run time. Skipped when
    the years are inverted, which ``setup.sim_period_sanity`` reports.
    """
    ts = project.time_sim
    prt = project.print_prt
    nyskip = prt.nyskip
    span = ts.yrc_end - ts.yrc_start + 1
    if span <= 0 or missing_defaults(project) & {"time.sim", "print.prt"}:
        return None  # inverted years, or SWAT+'s default period: other rules report them
    evidence: dict[str, object] = {
        "nyskip": nyskip,
        "span": span,
        "minimum": WARMUP_MIN_YEARS,
        "recommended": WARMUP_RECOMMENDED_YEARS,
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
    if nyskip >= WARMUP_RECOMMENDED_YEARS:
        return None
    first_printed = ts.yrc_start + nyskip
    if nyskip == 0:
        opening = (
            "The run has no warm-up (print.prt nyskip = 0): the printed years start from the "
            "initial soil water, aquifer storage and plant cover of the input files. The SWAT+ "
            f"documentation recommends a warm-up of at least {WARMUP_MIN_YEARS} year, and "
            f"{WARMUP_RECOMMENDED_YEARS} or more are modelling practice."
        )
    else:
        years = f"{nyskip} year{'s' if nyskip > 1 else ''}"
        opening = (
            f"The run has a warm-up of {years} (print.prt nyskip = {nyskip}), the minimum the "
            f"SWAT+ documentation recommends, but {WARMUP_RECOMMENDED_YEARS} or more are "
            "modelling practice for the soil water, aquifers and plants to move away from "
            "their initial values."
        )
    earlier = WARMUP_RECOMMENDED_YEARS - nyskip
    advice = (
        f" To keep the printed years, start the run {earlier} year{'s' if earlier > 1 else ''} "
        f"earlier (time.sim) and set nyskip to {WARMUP_RECOMMENDED_YEARS}."
    )
    daily = ""
    if prt.yrc_start > first_printed:
        daily = (
            f" print.prt starts the daily outputs in {prt.yrc_start}, but the monthly, yearly "
            f"and average annual outputs still start in {first_printed}."
        )
    return CheckResult(
        location="print.prt",
        evidence={"reason": opening + advice + daily, "first_printed": first_printed, **evidence},
    )


# Days in each month, February with its leap day (a date op on Feb 29 is reported apart).
_DAYS_IN_MONTH = (31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
# Operations after which the heat units an operation waits for restart
# (mgt_operatn.f90: the plant's accumulated heat units while it grows, the
# base-zero heat units of the year otherwise).
_HU_RESETS = frozenset({"plnt", "kill", "hvkl"})


def _op_label(index: int, op: ScheduledOp) -> str:
    when = f"hu {op.hu_sch:g}" if op.hu_sch > 0.0 else f"{op.mon:02d}-{op.day:02d}"
    return f"#{index} {op.op_typ} ({when})"


def _date_problem(op: ScheduledOp) -> str | None:
    """Why a date operation never runs (or only in leap years), or None."""
    if not 1 <= op.mon <= 12 or not 1 <= op.day <= _DAYS_IN_MONTH[op.mon - 1]:
        return (
            f"has no valid date (month {op.mon}, day {op.day}) and no heat-unit fraction: "
            "SWAT+ never runs it, and the operations after it in the schedule never run either"
        )
    if (op.mon, op.day) == (2, 29):
        return (
            "is on February 29: SWAT+ runs it only in leap years, and the schedule waits "
            "for the next one"
        )
    return None


@register_check("setup_mgt_date_order")
def setup_mgt_date_order(project: TxtInOutProject) -> list[CheckResult]:
    """Flag scheduled operations that run later than written, or never.

    SWAT+ runs a schedule's operations in order (``mgt_operatn.f90``): a
    date operation waits for its month and day, a heat-unit operation for
    its fraction. So a date earlier in the year than the one before it
    waits for the following year, a smaller heat-unit fraction than the
    one before it runs right after that one, and an operation with
    neither a valid date nor a fraction stops the schedule there. The
    comparison restarts after each ``skip`` (a new year) and, for heat
    units, after planting and kill operations, where the heat units
    restart.
    """
    results: list[CheckResult] = []
    for schedule in project.management_sch.schedules:
        prev_date: tuple[int, ScheduledOp] | None = None
        prev_hu: tuple[int, ScheduledOp] | None = None
        for index, op in enumerate(schedule.ops, start=1):
            if op.op_typ == "skip":
                prev_date = prev_hu = None
                continue
            reason: str | None = None
            prior: tuple[int, ScheduledOp] | None = None
            if op.hu_sch > 0.0:
                prev_date = None
                if prev_hu is not None and op.hu_sch < prev_hu[1].hu_sch:
                    prior = prev_hu
                    reason = (
                        f"has a smaller heat-unit fraction than {_op_label(*prior)}: SWAT+ "
                        "runs it right after that operation, not at its own fraction"
                    )
                prev_hu = None if op.op_typ in _HU_RESETS else (index, op)
            else:
                reason = _date_problem(op)
                if reason is None and prev_date is not None:
                    before = prev_date[1]
                    if (op.mon, op.day) < (before.mon, before.day):
                        prior = prev_date
                        reason = (
                            f"is earlier in the year than {_op_label(*prior)}: SWAT+ runs it "
                            f"on {op.mon:02d}-{op.day:02d} of the following year, and the "
                            "operations after it follow from there. If the crop spans two "
                            "years, a skip operation before it makes the year change explicit"
                        )
                if reason is None or prior is not None:
                    prev_date = (index, op)
                if op.op_typ in _HU_RESETS:
                    prev_hu = None
            if reason is None:
                continue
            results.append(
                CheckResult(
                    location=f"management.sch:{schedule.name}",
                    evidence={
                        "schedule": schedule.name,
                        "op_index": index,
                        "operation": _op_label(index, op),
                        "prior": _op_label(*prior) if prior is not None else None,
                        "reason": reason,
                    },
                ),
            )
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


# object.cnt counts that add up to its ``obj`` total (spatial_objects in
# hydrograph_module.f90); basin_read_objs.f90 allocates every object array
# with that total.
_OBJECT_COUNT_FIELDS: tuple[str, ...] = (
    "hru",
    "lhru",
    "rtu",
    "gwfl",
    "aqu",
    "cha",
    "res",
    "rec",
    "exco",
    "dlr",
    "can",
    "pmp",
    "out",
    "lcha",
    "aqu2d",
    "hrd",
    "wro",
)


@register_check("setup_object_count_consistency")
def setup_object_count_consistency(project: TxtInOutProject) -> list[CheckResult]:
    """Compare the ``object.cnt`` counts with the ``.con`` rows and with its ``obj`` total.

    SWAT+ sizes its object arrays from ``object.cnt`` (``obj``, the
    total, in ``basin_read_objs.f90``) and reads as many rows of each
    ``.con`` file as its count says, so a count that differs from the
    file leaves objects unread or reads past them, and an ``obj`` that
    is not the sum of the counts misplaces every object after the first
    type. With the gwflow module on, SWAT+ does not read ``aquifer.con``
    (``aqu`` is set to 0), so the aquifers are not compared. When a
    ``.con`` file was not read, only that pair is skipped, and a count of
    0 switches the file's objects off (``setup.unused_inputs``).
    """
    object_cnt = project.object_cnt
    assert object_cnt is not None  # guaranteed by rule.requires gate
    gwflow = getattr(project.codes_bsn, "gwflow", 0) == 1
    results: list[CheckResult] = []
    for obj, con_attr, con_file in _OBJECT_CON_PAIRS:
        con = getattr(project, con_attr)
        if con is None or (obj == "aqu" and gwflow):
            continue
        declared = getattr(object_cnt, obj)
        actual = len(con.rows)
        if declared != actual and declared != 0:
            reason = (
                f"object.cnt declares {declared} {obj} objects but {con_file} has {actual} rows"
            )
            results.append(
                CheckResult(
                    location="object.cnt",
                    evidence={
                        "reason": reason,
                        "object": obj,
                        "file": con_file,
                        "declared": declared,
                        "actual": actual,
                    },
                ),
            )
    total = sum(getattr(object_cnt, name) for name in _OBJECT_COUNT_FIELDS)
    if total != object_cnt.obj:
        reason = (
            f"object.cnt declares {object_cnt.obj} objects in all (obj), but its counts add up "
            f"to {total}: SWAT+ sizes the object arrays with obj"
        )
        results.append(
            CheckResult(
                location="object.cnt",
                evidence={
                    "reason": reason,
                    "object": "obj",
                    "file": "object.cnt",
                    "declared": object_cnt.obj,
                    "actual": total,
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
        f"PET ({method}, codes.bsn pet={pet}) uses generated {', '.join(generated)}: every "
        f"weather station ({len(sta.rows)}) takes them from the weather generator "
        "(weather-sta.cli 'sim'), so the potential ET follows the weather-wgn.cli statistics"
        + (f". Observed: {', '.join(observed)}" if observed else ". No variable is observed")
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
    """Report ``hru-data.hru`` ids that make SWAT+ skip, overwrite or leave out records.

    ``hru_read.f90`` takes the largest id as the record count
    (``imax = Max(imax,i)``), allocates ``hru_db(0:imax)``, reads ``imax``
    records and stores each at the index of its id. So with ids from 0
    the last record is not read, a repeated id overwrites the earlier
    record, and ids above the record count leave indices unfilled. SWAT+
    Editor v3.2.1 and newer write sequential ids from 1. A record that
    is not read or is overwritten is an error; ids that only leave gaps
    are a warning.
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
        severity="error" if unread or overwritten else "warning",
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
# subbasins). The SWAT and QSWAT+ documentation gives no figure: QSWAT+'s
# dominant options make one HRU per subbasin and its multiple-HRU
# thresholds more; this is the modeller's rule of thumb.
_FEW_HRUS_PER_SUBBASIN = 10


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
