"""Pre-run ``setup.*`` checks of the names one input file uses to point to another.

SWAT+ resolves most cross-file references by name when it reads the
inputs, and a name it does not find usually leaves the index at 0
without stopping: ``landuse_read.f90`` for the plant community,
schedule, curve number table and conservation practice of a land use,
``hyd_read_connect.f90`` for the weather station of each object,
``proc_cond.f90`` for the decision tables a schedule runs. These checks
find those names before a run, the input files SWAT+ will not use, and
reservoirs left without their channel connections.
"""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING

from swatplus_studio.diagnostics.registry import CheckResult, register_check

if TYPE_CHECKING:
    from pathlib import Path

    from swatplus_studio.parser.txtinout import TxtInOutProject

# Names listed in a finding; the rest are counted.
_MAX_NAMED = 10


def _named(items: list[str]) -> str:
    hidden = len(items) - _MAX_NAMED
    return ", ".join(items[:_MAX_NAMED]) + (f" (+{hidden} more)" if hidden > 0 else "")


def _used_land_uses(project: TxtInOutProject) -> Counter[str]:
    """Land use name -> number of HRUs that use it (hru-data.hru ``lu_mgt``)."""
    return Counter(r.lu_mgt for r in project.hru_data.rows if r.lu_mgt is not None)


# ---------------------------------------------------------------------------
# setup.weather_links
# ---------------------------------------------------------------------------

# Connection files whose objects name a weather station (``wst``).
_WST_FILES: tuple[tuple[str, str], ...] = (
    ("hru_con", "hru.con"),
    ("rout_unit_con", "rout_unit.con"),
    ("aquifer_con", "aquifer.con"),
    ("chandeg_con", "chandeg.con"),
    ("reservoir_con", "reservoir.con"),
)


@register_check("setup_weather_links")
def setup_weather_links(project: TxtInOutProject) -> list[CheckResult]:
    """Flag weather station and weather generator names that are not defined.

    Each object of a ``.con`` file names its weather station (``wst``),
    which must be a station of ``weather-sta.cli``: SWAT+ looks it up
    without checking (``hyd_read_connect.f90``), so a name it does not
    find leaves the object on station 0, with no weather. Each station
    names its weather generator (``wgn``), which must be a station of
    ``weather-wgn.cli``; SWAT+ only notes a miss in ``diagnostics.out``
    (``cli_staread.f90``), and the station's generated weather then has
    no statistics behind it.
    """
    sta = project.weather_sta
    if sta is None or "weather-sta.cli" in {m.default for m in project.missing_inputs}:
        return []  # no station table: setup.files_present reports it
    stations = {r.name for r in sta.rows}
    results: list[CheckResult] = []
    for attr, file in _WST_FILES:
        con = getattr(project, attr)
        if con is None:
            continue
        missing = Counter(row.wst for row in con.rows if row.wst not in stations)
        if not missing:
            continue
        objects = sum(missing.values())
        names = _named([f"{name} ({n})" for name, n in missing.most_common()])
        reason = (
            f"{objects} object(s) of {file} name a weather station that weather-sta.cli does "
            f"not have: {names}. SWAT+ does not report it: those objects get no weather "
            "station, so no precipitation or temperature reaches them"
        )
        results.append(
            CheckResult(
                location=file,
                evidence={
                    "reason": reason,
                    "file": file,
                    "objects": objects,
                    "stations": sorted(missing),
                },
            ),
        )
    generators = {s.name for s in project.weather_wgn.stations} if project.weather_wgn else set()
    # Without any generator station, setup.files_present asks for the data instead.
    no_wgn = [
        r.name for r in sta.rows if generators and r.wgn is not None and r.wgn not in generators
    ]
    if no_wgn:
        wanted = sorted({r.wgn for r in sta.rows if r.name in no_wgn and r.wgn is not None})
        reason = (
            f"{len(no_wgn)} station(s) of weather-sta.cli name a weather generator that "
            f"weather-wgn.cli does not have ({_named(wanted)}): {_named(no_wgn)}. SWAT+ only "
            "notes it in diagnostics.out, and every variable those stations generate (and "
            "every missing day) then has no statistics behind it"
        )
        results.append(
            CheckResult(
                location="weather-sta.cli",
                evidence={"reason": reason, "file": "weather-sta.cli", "stations": no_wgn},
            ),
        )
    return results


# ---------------------------------------------------------------------------
# setup.landuse_references
# ---------------------------------------------------------------------------


_FIELD_LABELS = {
    "plnt_com": "plant community (plnt_com)",
    "mgt": "management schedule (mgt)",
    "cn2": "curve number table (cn2)",
    "cons_prac": "conservation practice (cons_prac)",
}


@register_check("setup_landuse_references")
def setup_landuse_references(project: TxtInOutProject) -> list[CheckResult]:
    """Flag land-use references to a plant community, schedule, CN table or practice not defined.

    ``landuse_read.f90`` looks up the ``plnt_com``, ``mgt``, ``cn2`` and
    ``cons_prac`` of every land use in ``plant.ini``, ``management.sch``,
    ``cntable.lum`` and ``cons_practice.lum``; a name it does not find
    leaves the index at 0, without a message. Only land uses that an
    HRU uses are checked; ``null`` means none on purpose.
    """
    used = _used_land_uses(project)
    lum_by_name = {r.name: r for r in project.landuse_lum.rows}
    targets: tuple[tuple[str, str, frozenset[str], str], ...] = (
        (
            "plnt_com",
            "plant.ini",
            frozenset(c.pcom_name for c in project.plant_ini.communities),
            "start with no plant community (bare soil)",
        ),
        (
            "mgt",
            "management.sch",
            frozenset(s.name for s in project.management_sch.schedules),
            "run with no management schedule",
        ),
        (
            "cn2",
            "cntable.lum",
            frozenset(r.name for r in project.cntable_lum.rows)
            if project.cntable_lum is not None
            else frozenset(),
            "get no curve numbers from cntable.lum",
        ),
        (
            "cons_prac",
            "cons_practice.lum",
            frozenset(r.name for r in project.cons_practice_lum.rows)
            if project.cons_practice_lum is not None
            else frozenset(),
            "get no conservation practice (USLE P factor and slope length limit)",
        ),
    )
    results: list[CheckResult] = []
    missing = frozenset(m.default for m in project.missing_inputs)
    for field, target, known, effect in targets:
        if target in missing:
            continue  # setup.files_present reports the missing file
        broken: dict[str, list[str]] = {}
        hrus = 0
        for lum_name, n in sorted(used.items()):
            lum = lum_by_name.get(lum_name)
            if lum is None:
                continue  # hru.fk_consistency reports land uses that do not exist
            value = getattr(lum, field)
            if value is None or value in known:
                continue
            broken.setdefault(value, []).append(lum_name)
            hrus += n
        if not broken:
            continue
        pairs = _named([f"{', '.join(lums)} -> {value}" for value, lums in sorted(broken.items())])
        reason = (
            f"landuse.lum: {sum(len(v) for v in broken.values())} land use(s) used by {hrus} "
            f"HRU(s) name a {_FIELD_LABELS[field]} that {target} does not have: {pairs}. SWAT+ "
            f"does not report it, and those HRUs {effect}"
        )
        results.append(
            CheckResult(
                location="landuse.lum",
                evidence={
                    "reason": reason,
                    "field": field,
                    "target": target,
                    "hrus": hrus,
                    "missing": sorted(broken),
                },
            ),
        )
    return results


# ---------------------------------------------------------------------------
# setup.mgt_decision_tables
# ---------------------------------------------------------------------------


@register_check("setup_mgt_decision_tables")
def setup_mgt_decision_tables(project: TxtInOutProject) -> CheckResult | None:
    """Flag automatic operations of a schedule whose decision table ``lum.dtl`` does not have.

    The automatic operations at the end of a ``management.sch`` schedule
    (planting, harvest, irrigation or fertiliser rules) name a decision
    table of ``lum.dtl``. SWAT+ looks the name up without checking, so a
    table it does not find never runs, without a message. Only the
    schedules of land uses an HRU uses are checked.
    """
    used = _used_land_uses(project)
    schedules_used = {
        r.mgt for r in project.landuse_lum.rows if r.name in used and r.mgt is not None
    }
    tables = (
        frozenset(t.name for t in project.lum_dtl.tables)
        if project.lum_dtl is not None
        else frozenset()
    )
    missing: dict[str, list[str]] = {}
    for schedule in project.management_sch.schedules:
        if schedule.name not in schedules_used:
            continue
        for auto in schedule.autos:
            if auto.op_typ not in tables:
                missing.setdefault(auto.op_typ, []).append(schedule.name)
    if not missing:
        return None
    pairs = _named(
        [f"{name} (in {', '.join(sorted(set(s)))})" for name, s in sorted(missing.items())]
    )
    source = "lum.dtl" if project.lum_dtl is not None else "lum.dtl (not read: file.cio has none)"
    return CheckResult(
        location="management.sch",
        evidence={
            "count": len(missing),
            "tables": pairs,
            "source": source,
            "missing": sorted(missing),
        },
    )


# ---------------------------------------------------------------------------
# setup.unused_inputs
# ---------------------------------------------------------------------------

# object.cnt count, file.cio slot (section, index) and connection type of the
# .con files whose objects other objects connect to.
_CON_SLOTS: dict[str, tuple[str, str, int, str]] = {
    "hru.con": ("hru", "connect", 1, "hru"),
    "rout_unit.con": ("rtu", "connect", 3, "ru"),
    "aquifer.con": ("aqu", "connect", 5, "aqu"),
    "reservoir.con": ("res", "connect", 8, "res"),
    "chandeg.con": ("lcha", "connect", 13, "sdc"),
}
_CON_ATTRS = ("hru_con", "rout_unit_con", "aquifer_con", "chandeg_con", "reservoir_con")
# Written by the SWAT+ Editor in every project, with its file.cio slot null.
_EDITOR_ALWAYS_WRITES = frozenset({"salt_hru.ini"})


def _data_rows(path: Path) -> int:
    """Rows of a table after its title and header lines (0 when unreadable)."""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return 0
    return sum(1 for line in lines[2:] if line.strip())


def _connections_to(project: TxtInOutProject, obj_typ: str) -> int:
    count = 0
    for attr in _CON_ATTRS:
        con = getattr(project, attr)
        if con is None:
            continue
        count += sum(
            1 for row in con.rows for c in getattr(row, "connections", ()) if c.obj_typ == obj_typ
        )
    return count


@register_check("setup_unused_inputs")
def setup_unused_inputs(project: TxtInOutProject) -> CheckResult | None:
    """List the input files in the project folder that SWAT+ will not use, in one finding.

    A known input file (the default name of a ``file.cio`` slot) is not
    used when its slot is ``null`` or names another file, and a ``.con``
    file's objects are not simulated when ``object.cnt`` counts 0 of them.
    That can be on purpose (the SWAT+ Editor switches reservoirs off this
    way). Objects ``object.cnt`` counts are left out: their files being
    off is ``setup.files_present``'s to report, and ``salt_hru.ini``,
    which the SWAT+ Editor writes in every project, is not listed.
    """
    from swatplus_studio.parser.defaults import CIO_SLOT_DEFAULTS

    cnt = project.object_cnt
    gwflow = getattr(project.codes_bsn, "gwflow", 0) == 1
    items: list[str] = []
    listed: set[str] = set()
    for section, defaults in CIO_SLOT_DEFAULTS.items():
        line = project.file_cio.section(section)
        for index, default in enumerate(defaults, start=1):
            named = line.files[index - 1] if line is not None and len(line.files) >= index else None
            if named is not None and named.lower() == default.lower():
                continue
            if default in _EDITOR_ALWAYS_WRITES or not (project.folder / default).is_file():
                continue
            con = _CON_SLOTS.get(default)
            if con is not None:
                if default == "aquifer.con" and gwflow:
                    continue  # the gwflow module replaces aquifer.con on purpose
                if cnt is not None and getattr(cnt, con[0]) > 0:
                    continue  # counted objects: setup.files_present reports their files
                rows = _data_rows(project.folder / default)
                links = _connections_to(project, con[3])
                detail = f"{rows} object(s)" + (
                    f", {links} connection(s) of other objects lead to them" if links else ""
                )
                why = "null in file.cio" if named is None else f"file.cio names {named}"
                items.append(f"{default} ({why}; {detail})")
                listed.add(default)
            else:
                why = "null in file.cio" if named is None else f"file.cio names {named}"
                items.append(f"{default} ({why})")
    if cnt is not None:
        for default, (count, _, _, obj_typ) in _CON_SLOTS.items():
            attr = f"{default.split('.')[0]}_con"  # hru_con, rout_unit_con ...
            con_file = getattr(project, attr, None)
            if con_file is None or getattr(cnt, count) != 0 or not con_file.rows:
                continue
            if default in listed:
                continue
            links = _connections_to(project, obj_typ)
            tail = f", {links} connection(s) of other objects lead to them" if links else ""
            items.append(
                f"{default} (object.cnt counts 0 {count} objects, so SWAT+ reads none of its "
                f"{len(con_file.rows)} rows{tail})"
            )
    if not items:
        return None
    return CheckResult(
        location="file.cio",
        evidence={"count": len(items), "files": _named(items), "items": items},
    )


# ---------------------------------------------------------------------------
# setup.reservoir_connections
# ---------------------------------------------------------------------------


def _reservoir_rows(project: TxtInOutProject) -> tuple[str, tuple[object, ...]] | None:
    """The reservoirs of reservoir.con: the ones SWAT+ reads, else the file in the folder."""
    if project.reservoir_con is not None:
        return "reservoir.con", project.reservoir_con.rows
    path = project.folder / "reservoir.con"
    if not path.is_file():
        return None
    from swatplus_studio.parser.inputs.reservoir_con import parse_reservoir_con

    try:
        return "reservoir.con", parse_reservoir_con(path).rows
    except Exception:  # a file SWAT+ does not read and the parser cannot either
        return None


@register_check("setup_reservoir_connections")
def setup_reservoir_connections(project: TxtInOutProject) -> CheckResult | None:
    """Warn about reservoirs that no channel flows into, or that have no channel as outlet.

    A reservoir should receive the outlet of a channel (a ``chandeg.con``
    connection to it) and send its own outlet to a channel (a
    ``reservoir.con`` connection to a channel). Checked for every row of
    ``reservoir.con``, simulated or not: reservoirs left in the project
    with their connections removed by hand are reported too.
    """
    found = _reservoir_rows(project)
    if found is None:
        return None
    file, rows = found
    inflow: set[int] = set()
    if project.chandeg_con is not None:
        for channel in project.chandeg_con.rows:
            for conn in channel.connections:
                if conn.obj_typ == "res":
                    inflow.add(conn.obj_id)
    items: list[str] = []
    for row in rows:
        problems = []
        if getattr(row, "id", None) not in inflow:
            problems.append("no channel flows into it")
        if not any(c.obj_typ in ("sdc", "cha") for c in getattr(row, "connections", ())):
            problems.append("no channel as its outlet")
        if problems:
            items.append(f"{getattr(row, 'name', '?')} ({' and '.join(problems)})")
    if not items:
        return None
    return CheckResult(
        location=file,
        evidence={"count": len(items), "reservoirs": _named(items), "total": len(rows)},
    )


__all__ = [
    "setup_landuse_references",
    "setup_mgt_decision_tables",
    "setup_reservoir_connections",
    "setup_unused_inputs",
    "setup_weather_links",
]
