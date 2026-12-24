"""Pre-run ``chan.*`` diagnostic checks.

SWAT+ routes water through the connection files: every object of
``hru.con``, ``rout_unit.con``, ``aquifer.con``, ``chandeg.con`` and
``reservoir.con`` ends its line with ``out_tot`` blocks of ``obj_typ
obj_id hyd_typ frac`` that send a fraction of one hydrograph type
(``tot``, ``sur``, ``lat``, ``rhg``, ``til``...) to another object. A
malformed network does not always stop SWAT+: fractions of one
hydrograph type that do not sum to 1 create or lose water without a
message, and a connection to an id that does not exist points into
another object's data. A loop does stop it, after the inputs are read
(``hyd_connect.f90``: "An infinite loop is detected in the connect
file(s)"). This module front-loads those structural checks.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from swatplus_studio.diagnostics.registry import CheckResult, register_check

if TYPE_CHECKING:
    from collections.abc import Sequence

    from swatplus_studio.parser.models import ConConnection
    from swatplus_studio.parser.txtinout import TxtInOutProject


class _ConRow(Protocol):
    id: int
    name: str


def _connections(row: _ConRow) -> tuple[ConConnection, ...]:
    """A row's connection blocks (``hru.con`` rows keep none: HRUs route through units)."""
    return getattr(row, "connections", ())


_FRAC_TOL = 1e-3

# Connection object types SWAT+ Studio reads, with the project attribute of their
# .con file and its name (hyd_read_connect.f90 and hydrograph_module.f90).
_CON_FILES: tuple[tuple[str, str, str], ...] = (
    ("hru", "hru_con", "hru.con"),
    ("ru", "rout_unit_con", "rout_unit.con"),
    ("aqu", "aquifer_con", "aquifer.con"),
    ("sdc", "chandeg_con", "chandeg.con"),
    ("res", "reservoir_con", "reservoir.con"),
)
# The degrading channels of chandeg.con: an edge to one of them stays in the
# channel network when the outfall is looked for.
_CHANNEL_OBJ_TYPES: frozenset[str] = frozenset({"sdc"})

Node = tuple[str, int]


def _tables(project: TxtInOutProject) -> dict[str, tuple[str, Sequence[_ConRow]]]:
    """Object type -> (file name, rows) for every connection file the project has."""
    tables: dict[str, tuple[str, Sequence[_ConRow]]] = {}
    for obj_typ, attr, file in _CON_FILES:
        con = getattr(project, attr)
        if con is not None:
            tables[obj_typ] = (file, con.rows)
    return tables


def _check_outfall_exists(file: str, rows: Sequence[_ConRow]) -> CheckResult | None:
    """Emit a finding when every channel routes to another channel.

    A channel is an outfall when none of its connections goes to another
    channel of ``chandeg.con`` (no connection at all, or only to a
    reservoir, an aquifer or an outlet). Without one, the channel network
    has no sink and must contain a loop.
    """
    for row in rows:
        if not any(c.obj_typ in _CHANNEL_OBJ_TYPES for c in _connections(row)):
            return None
    reason = f"{file} has no outfall: every channel routes to another channel"
    return CheckResult(location=file, evidence={"reason": reason, "row_count": len(rows)})


def _check_fracs(file: str, row: _ConRow) -> list[CheckResult]:
    """One finding per hydrograph type whose fractions do not sum to 1.

    SWAT+ sends each connection its fraction of the hydrograph type it
    names, so the fractions of one type (``tot``, ``sur``, ``lat``,
    ``rhg``...) are what must sum to 1: a routing unit that sends ``tot``
    1.0 to a channel and ``rhg`` 1.0 to an aquifer is right.
    """
    sums: dict[str, float] = {}
    for conn in _connections(row):
        sums[conn.hyd_typ] = sums.get(conn.hyd_typ, 0.0) + conn.frac
    results: list[CheckResult] = []
    for hyd_typ, total in sums.items():
        if abs(total - 1.0) <= _FRAC_TOL:
            continue
        effect = "creates" if total > 1.0 else "loses"
        reason = (
            f"{file} row {row.name!r}: the fractions of its {hyd_typ!r} outflow sum to "
            f"{total:.4f}, not 1. SWAT+ routes each fraction as written, so this object "
            f"{effect} {abs(total - 1.0) * 100:.1f}% of that water without a message."
        )
        results.append(
            CheckResult(
                location=f"{file}:{row.name}",
                evidence={
                    "reason": reason,
                    "file": file,
                    "row": row.name,
                    "hyd_typ": hyd_typ,
                    "frac_sum": round(total, 6),
                },
            ),
        )
    return results


def _check_targets_in_range(
    file: str, row: _ConRow, sizes: dict[str, tuple[str, int]]
) -> list[CheckResult]:
    """Flag a connection to an id its object type does not have."""
    results: list[CheckResult] = []
    for idx, conn in enumerate(_connections(row), start=1):
        target = sizes.get(conn.obj_typ)
        if target is None:
            continue
        target_file, n_rows = target
        if 1 <= conn.obj_id <= n_rows:
            continue
        reason = (
            f"{file} row {row.name!r}: connection #{idx} points to {conn.obj_typ} "
            f"id={conn.obj_id}, but {target_file} has ids 1 to {n_rows}"
        )
        results.append(
            CheckResult(
                location=f"{file}:{row.name}",
                evidence={
                    "reason": reason,
                    "file": file,
                    "row": row.name,
                    "conn_index": idx,
                    "obj_typ": conn.obj_typ,
                    "obj_id": conn.obj_id,
                },
            ),
        )
    return results


def _detect_cycles(tables: dict[str, tuple[str, Sequence[_ConRow]]]) -> list[CheckResult]:
    """Depth-first search over every connection between the files read.

    SWAT+ fires an object once every object that sends it water has
    fired, so any loop, inside one file or across files (a channel to an
    aquifer and back), stops it. One finding per distinct loop, keyed by
    its sorted set of objects so a loop met from two entry points is
    reported once. Iterative, so a long channel chain cannot hit the
    recursion limit.
    """
    rows: dict[Node, _ConRow] = {}
    files: dict[str, str] = {}
    for obj_typ, (file, table) in tables.items():
        files[obj_typ] = file
        for row in table:
            rows[(obj_typ, row.id)] = row

    def targets(node: Node) -> list[Node]:
        return [
            (c.obj_typ, c.obj_id) for c in _connections(rows[node]) if (c.obj_typ, c.obj_id) in rows
        ]

    white, grey, black = 0, 1, 2
    color: dict[Node, int] = dict.fromkeys(rows, white)
    seen: set[tuple[Node, ...]] = set()
    results: list[CheckResult] = []
    for start in rows:
        if color[start] != white:
            continue
        color[start] = grey
        path: list[Node] = [start]
        pending: list[list[Node]] = [targets(start)]
        while pending:
            if not pending[-1]:
                color[path.pop()] = black
                pending.pop()
                continue
            nxt = pending[-1].pop()
            if color[nxt] == white:
                color[nxt] = grey
                path.append(nxt)
                pending.append(targets(nxt))
            elif color[nxt] == grey:
                loop = path[path.index(nxt) :]
                key = tuple(sorted(loop))
                if key in seen:
                    continue
                seen.add(key)
                names = [f"{rows[n].name} ({files[n[0]]})" for n in (*loop, nxt)]
                cycle = " -> ".join(names)
                reason = (
                    f"Routing loop: {cycle}. SWAT+ stops before the first day "
                    "(an infinite loop in the connect files)."
                )
                results.append(
                    CheckResult(
                        location=files[nxt[0]],
                        evidence={"reason": reason, "cycle": cycle, "objects": len(loop)},
                    ),
                )
    return results


@register_check("chan_routing_topology")
def chan_routing_topology(project: TxtInOutProject) -> list[CheckResult]:
    """Flag fractions that do not sum to 1, connections to missing ids and routing loops.

    Covers ``hru.con``, ``rout_unit.con``, ``aquifer.con``,
    ``chandeg.con`` and ``reservoir.con``: the fractions of each
    hydrograph type must sum to 1, every connection must point to an id
    of its object type, the channels need an outfall and no loop may
    join the objects.
    """
    tables = _tables(project)
    results: list[CheckResult] = []
    if "sdc" in tables:
        outfall = _check_outfall_exists(*tables["sdc"])
        if outfall is not None:
            results.append(outfall)
    sizes = {obj_typ: (file, len(table)) for obj_typ, (file, table) in tables.items()}
    for file, table in tables.values():
        for row in table:
            results.extend(_check_fracs(file, row))
            results.extend(_check_targets_in_range(file, row, sizes))
    results.extend(_detect_cycles(tables))
    return results


__all__ = ["chan_routing_topology"]
