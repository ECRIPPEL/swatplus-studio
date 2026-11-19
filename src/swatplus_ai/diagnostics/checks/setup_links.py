"""Pre-run ``setup.*`` checks of the names one input file uses to point to another.

SWAT+ resolves most cross-file references by name when it reads the
inputs, and a name it does not find usually leaves the index at 0
without stopping: ``landuse_read.f90`` for the plant community,
schedule, curve number table and conservation practice of a land use,
``hyd_read_connect.f90`` for the weather station of each object,
``proc_cond.f90`` for the decision tables a schedule runs. These checks
find those names before a run, and the objects a ``.con`` file holds
that SWAT+ will not simulate.
"""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING

from swatplus_ai.diagnostics.registry import CheckResult, register_check

if TYPE_CHECKING:
    from pathlib import Path

    from swatplus_ai.parser.txtinout import TxtInOutProject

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
# setup.objects_switched_off
# ---------------------------------------------------------------------------

# object.cnt column, project attribute, file.cio slot (section, index), file
# name, connection type other objects use to reach it.
_SWITCHABLE: tuple[tuple[str, str, str, int, str, str], ...] = (
    ("hru", "hru_con", "connect", 1, "hru.con", "hru"),
    ("rtu", "rout_unit_con", "connect", 3, "rout_unit.con", "ru"),
    ("aqu", "aquifer_con", "connect", 5, "aquifer.con", "aqu"),
    ("res", "reservoir_con", "connect", 8, "reservoir.con", "res"),
    ("lcha", "chandeg_con", "connect", 13, "chandeg.con", "sdc"),
)


def _data_rows(path: Path) -> int:
    """Rows of a ``.con`` file after its title and header lines (0 when unreadable)."""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return 0
    return sum(1 for line in lines[2:] if line.strip())


def _connections_to(project: TxtInOutProject, obj_typ: str) -> int:
    count = 0
    for _, attr, _, _, _, _ in _SWITCHABLE:
        con = getattr(project, attr)
        if con is None:
            continue
        count += sum(
            1 for row in con.rows for c in getattr(row, "connections", ()) if c.obj_typ == obj_typ
        )
    return count


@register_check("setup_objects_switched_off")
def setup_objects_switched_off(project: TxtInOutProject) -> list[CheckResult]:
    """Report objects of a ``.con`` file that SWAT+ will not simulate.

    A ``.con`` file in the project folder is not simulated when its
    ``file.cio`` slot is ``null`` (SWAT+ does not open it) or when
    ``object.cnt`` counts 0 of its objects (SWAT+ reads none of its
    rows). That can be on purpose (the SWAT+ Editor switches reservoirs
    off this way), but the objects then hold or route no water, and the
    connections of other objects to them lead nowhere.
    """
    from swatplus_ai.parser.inputs.file_cio import CioSlot

    object_cnt = project.object_cnt
    gwflow = getattr(project.codes_bsn, "gwflow", 0) == 1
    results: list[CheckResult] = []
    for obj, attr, section, index, default, obj_typ in _SWITCHABLE:
        if obj == "aqu" and gwflow:
            continue  # the gwflow module replaces aquifer.con on purpose
        named = project.file_cio.file_for(CioSlot(section, index, default))
        if named is None:
            if object_cnt is not None and getattr(object_cnt, obj) > 0:
                continue  # counted but not read: setup.files_present reports it
            rows = _data_rows(project.folder / default)
            why = f"file.cio has null in its slot (the {section} line), so SWAT+ does not open it"
            file = default
        else:
            con = getattr(project, attr)
            if con is None or object_cnt is None or getattr(object_cnt, obj) != 0:
                continue
            rows = len(con.rows)
            why = f"object.cnt counts 0 {obj} objects, so SWAT+ reads none of its rows"
            file = named
        if rows == 0:
            continue
        links = _connections_to(project, obj_typ)
        tail = (
            f"; {links} connection(s) of other objects point to them and lead nowhere"
            if links
            else ""
        )
        reason = (
            f"{file} holds {rows} object(s) that SWAT+ will not simulate: {why}{tail}. "
            "If that is not on purpose, switch them on in the SWAT+ Editor"
        )
        results.append(
            CheckResult(
                location=file,
                evidence={
                    "reason": reason,
                    "file": file,
                    "objects": rows,
                    "connections": links,
                },
            ),
        )
    return results


__all__ = [
    "setup_landuse_references",
    "setup_mgt_decision_tables",
    "setup_objects_switched_off",
    "setup_weather_links",
]
