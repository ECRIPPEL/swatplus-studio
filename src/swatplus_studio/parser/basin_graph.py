"""The connection graph of a SWAT+ basin: channels, reservoirs, aquifers, routing units, subbasins.

The ``*.con`` files list every link (``obj_typ obj_id hyd_typ frac``), but no
file says which subbasin a channel belongs to. QSWAT+ projects carry it in
their aquifers and routing units (checked on URU: 23 subbasins, 211 channels):

* ``aquifer.con``: each subbasin's floodplain aquifer sends its flow to one
  channel, the subbasin outlet; the upland aquifer sends it to the
  floodplain aquifer of the same subbasin; both recharge (``rhg``) the deep
  aquifer, which has no outflow. QSWAT+ numbers them ``gis_id = subbasin *
  10 + 1`` (floodplain) and ``+ 2`` (upland).
* ``rout_unit.con``: each routing unit (a landscape unit, the ``unit`` of
  ``lsunit_wb``) sends water to its channel and recharges an aquifer of its
  subbasin, which puts the channel in that subbasin.

:func:`build_basin_graph` takes the aquifer kinds from their links, not
their names, numbers the subbasins by the aquifer ``gis_id`` when it follows
the QSWAT+ pattern (the ``Subbasin`` field of the QSWAT+ subbasins layer),
and checks that each floodplain aquifer's channel is the member channel
whose downstream leaves the subbasin. Reservoirs stay in the routing, and a
project may have several outfalls (channels with no downstream object).
Areas are in hectares, as in the ``*.con`` files.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal

import pandas as pd

if TYPE_CHECKING:
    from swatplus_studio.parser.models import ConConnection
    from swatplus_studio.parser.txtinout import TxtInOutProject

NodeKey = tuple[str, int]
AquiferKind = Literal["floodplain", "upland", "deep"]

_ROUTE: Final = frozenset({"sdc", "res"})
_RECHARGE: Final = "rhg"
_HA_PER_KM2: Final = 100.0


@dataclass(frozen=True)
class Link:
    source: NodeKey
    target: NodeKey
    hyd_typ: str
    frac: float


@dataclass(frozen=True)
class Channel:
    id: int
    name: str
    subbasin: int | None
    downstream: tuple[NodeKey, ...]
    area_ha: float  # land area of the routing units that drain to it


@dataclass(frozen=True)
class Reservoir:
    id: int
    name: str
    downstream: tuple[NodeKey, ...]
    receives_water: bool


@dataclass(frozen=True)
class Aquifer:
    id: int
    name: str
    gis_id: int
    area_ha: float
    kind: AquiferKind
    subbasin: int | None
    drains_to: NodeKey | None


@dataclass(frozen=True)
class RoutingUnit:
    id: int
    name: str
    gis_id: int
    area_ha: float
    channel: int | None
    subbasin: int | None


@dataclass(frozen=True)
class Subbasin:
    id: int
    outlet: int
    channels: tuple[int, ...]
    floodplain_aquifer: int
    upland_aquifers: tuple[int, ...]
    routing_units: tuple[int, ...]
    area_ha: float
    aquifer_area_ha: float


@dataclass(frozen=True)
class Catchment:
    """Everything upstream of a channel, the channel included."""

    channel: int
    channels: frozenset[int]
    subbasins: tuple[int, ...]  # whole subbasins: their outlet is upstream
    partial_subbasin: int | None  # the channel's own subbasin when it is not the outlet
    floodplain_aquifers: tuple[int, ...]
    area_ha: float
    aquifer_area_ha: float


class BasinGraph:
    """The basin's objects and links, with upstream queries and tables."""

    def __init__(
        self,
        *,
        channels: Sequence[Channel],
        reservoirs: Sequence[Reservoir],
        aquifers: Sequence[Aquifer],
        routing_units: Sequence[RoutingUnit],
        subbasins: Sequence[Subbasin],
        links: Sequence[Link],
        notes: Sequence[str],
    ) -> None:
        self.channels = {c.id: c for c in channels}
        self.reservoirs = {r.id: r for r in reservoirs}
        self.aquifers = {a.id: a for a in aquifers}
        self.routing_units = {r.id: r for r in routing_units}
        self.subbasins = {s.id: s for s in subbasins}
        self.links = tuple(links)
        self.notes = tuple(notes)
        self._up: dict[NodeKey, set[NodeKey]] = defaultdict(set)
        self._down: dict[NodeKey, list[NodeKey]] = defaultdict(list)
        for link in self.links:
            if link.source[0] in _ROUTE and link.target[0] in _ROUTE:
                self._up[link.target].add(link.source)
                self._down[link.source].append(link.target)
        self._outlet_of = {s.outlet: s.id for s in subbasins}
        self._upstream: dict[NodeKey, frozenset[NodeKey]] = {}

    @property
    def outfalls(self) -> tuple[int, ...]:
        """Channels with no channel or reservoir downstream."""
        return tuple(c for c in self.channels if not self._down.get(("sdc", c)))

    def is_subbasin_outlet(self, channel: int) -> bool:
        return channel in self._outlet_of

    def upstream_channels(self, channel: int) -> frozenset[int]:
        """The channels upstream of ``channel`` through channels and reservoirs, itself included."""
        self._known(channel)
        return frozenset(i for kind, i in self._upstream_nodes(("sdc", channel)) if kind == "sdc")

    def outfalls_of(self, channel: int) -> tuple[int, ...]:
        """The outfall channels ``channel`` drains to."""
        self._known(channel)
        seen: set[NodeKey] = set()
        ends: set[int] = set()
        todo = [("sdc", channel)]
        while todo:
            node = todo.pop()
            if node in seen:
                continue
            seen.add(node)
            down = self._down.get(node, [])
            if not down and node[0] == "sdc":
                ends.add(node[1])
            todo.extend(down)
        return tuple(sorted(ends))

    def catchment(self, channel: int) -> Catchment:
        chans = self.upstream_channels(channel)
        whole = tuple(sorted(s.id for s in self.subbasins.values() if s.outlet in chans))
        own = self.channels[channel].subbasin
        partial = own if own is not None and own not in whole else None
        return Catchment(
            channel=channel,
            channels=chans,
            subbasins=whole,
            partial_subbasin=partial,
            floodplain_aquifers=tuple(self.subbasins[s].floodplain_aquifer for s in whole),
            area_ha=sum(self.channels[c].area_ha for c in chans),
            aquifer_area_ha=sum(self.subbasins[s].aquifer_area_ha for s in whole),
        )

    def channel_table(self) -> pd.DataFrame:
        rows = []
        for c in self.channels.values():
            catchment = self.catchment(c.id)
            rows.append(
                {
                    "channel": c.id,
                    "name": c.name,
                    "subbasin": c.subbasin,
                    "subbasin_outlet": self.is_subbasin_outlet(c.id),
                    "downstream": " ".join(f"{k} {i}" for k, i in c.downstream),
                    "outfall": " ".join(str(o) for o in self.outfalls_of(c.id)),
                    "upstream_subbasins": len(catchment.subbasins),
                    "upstream_area_km2": round(catchment.area_ha / _HA_PER_KM2, 3),
                }
            )
        return pd.DataFrame(rows).astype({"subbasin": "Int64"})

    def subbasin_table(self) -> pd.DataFrame:
        rows = []
        for s in self.subbasins.values():
            catchment = self.catchment(s.outlet)
            rows.append(
                {
                    "subbasin": s.id,
                    "outlet_channel": s.outlet,
                    "channels": len(s.channels),
                    "floodplain_aquifer": s.floodplain_aquifer,
                    "upland_aquifers": " ".join(str(a) for a in s.upland_aquifers),
                    "routing_units": len(s.routing_units),
                    "area_km2": round(s.area_ha / _HA_PER_KM2, 3),
                    "aquifer_area_km2": round(s.aquifer_area_ha / _HA_PER_KM2, 3),
                    "upstream_subbasins": len(catchment.subbasins),
                    "upstream_area_km2": round(catchment.area_ha / _HA_PER_KM2, 3),
                    "outfall": " ".join(str(o) for o in self.outfalls_of(s.outlet)),
                }
            )
        return pd.DataFrame(rows)

    def aquifer_table(self) -> pd.DataFrame:
        rows = [
            {
                "aquifer": a.id,
                "name": a.name,
                "gis_id": a.gis_id,
                "kind": a.kind,
                "subbasin": a.subbasin,
                "drains_to": "" if a.drains_to is None else f"{a.drains_to[0]} {a.drains_to[1]}",
                "area_km2": round(a.area_ha / _HA_PER_KM2, 3),
            }
            for a in self.aquifers.values()
        ]
        return pd.DataFrame(rows).astype({"subbasin": "Int64"})

    def routing_unit_table(self) -> pd.DataFrame:
        rows = [
            {
                "routing_unit": r.id,
                "name": r.name,
                "gis_id": r.gis_id,
                "channel": r.channel,
                "subbasin": r.subbasin,
                "area_km2": round(r.area_ha / _HA_PER_KM2, 4),
            }
            for r in self.routing_units.values()
        ]
        return pd.DataFrame(rows).astype({"channel": "Int64", "subbasin": "Int64"})

    def write_tables(self, folder: Path) -> list[Path]:
        """Write the four tables as CSV (and the notes, if any) into ``folder``."""
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        tables = {
            "channels.csv": self.channel_table(),
            "subbasins.csv": self.subbasin_table(),
            "aquifers.csv": self.aquifer_table(),
            "routing_units.csv": self.routing_unit_table(),
        }
        paths = []
        for name, table in tables.items():
            path = folder / name
            table.to_csv(path, index=False)
            paths.append(path)
        notes = folder / "notes.txt"
        notes.unlink(missing_ok=True)
        if self.notes:
            notes.write_text("\n".join(self.notes) + "\n", encoding="utf-8")
            paths.append(notes)
        return paths

    def _upstream_nodes(self, start: NodeKey) -> frozenset[NodeKey]:
        """Upstream nodes of ``start`` (itself included), memoised; a loop ends the walk."""
        visiting: set[NodeKey] = set()
        stack: list[tuple[NodeKey, bool]] = [(start, False)]
        while stack:
            node, expanded = stack.pop()
            if node in self._upstream:
                continue
            if expanded:
                found = {node}
                for parent in self._up.get(node, ()):
                    found |= self._upstream.get(parent, {parent})
                self._upstream[node] = frozenset(found)
                visiting.discard(node)
            elif node not in visiting:
                visiting.add(node)
                stack.append((node, True))
                stack.extend((p, False) for p in self._up.get(node, ()) if p not in self._upstream)
        return self._upstream[start]

    def _known(self, channel: int) -> None:
        if channel not in self.channels:
            raise KeyError(f"no channel {channel} in chandeg.con")


def build_basin_graph(project: TxtInOutProject) -> BasinGraph:
    """The graph of ``project``'s ``chandeg.con``, ``reservoir.con``, ``aquifer.con`` and ``rout_unit.con``."""
    notes: list[str] = []
    links: list[Link] = []
    chandeg = project.chandeg_con.rows if project.chandeg_con is not None else ()
    reservoir = project.reservoir_con.rows if project.reservoir_con is not None else ()
    aquifer = project.aquifer_con.rows if project.aquifer_con is not None else ()
    rout_unit = project.rout_unit_con.rows if project.rout_unit_con is not None else ()
    for kind, rows in (("sdc", chandeg), ("res", reservoir), ("aqu", aquifer), ("ru", rout_unit)):
        for row in rows:
            links.extend(_links((kind, row.id), row.connections))
    targets = {link.target for link in links}

    # aquifers: kind from the links, then one group per floodplain aquifer
    main = {
        a.id: [c for c in a.connections if c.hyd_typ != _RECHARGE and c.obj_typ in ("sdc", "aqu")]
        for a in aquifer
    }
    kinds: dict[int, AquiferKind] = {}
    for a in aquifer:
        out = main[a.id]
        kinds[a.id] = (
            "floodplain" if any(c.obj_typ == "sdc" for c in out) else "upland" if out else "deep"
        )
    floodplain = {a.id: a for a in aquifer if kinds[a.id] == "floodplain"}
    group: dict[int, int] = {i: i for i in floodplain}  # aquifer -> its floodplain aquifer
    for a in aquifer:
        if kinds[a.id] == "upland":
            target = _floodplain_of(a.id, main, kinds)
            if target is None:
                notes.append(f"aquifer {a.name}: its flow never reaches a floodplain aquifer")
            else:
                group[a.id] = target
    gis = {a.id: a.gis_id for a in aquifer}
    aquifer_area = {a.id: a.area for a in aquifer}
    qswat = all(
        (kinds[i] == "floodplain" and gis[i] % 10 == 1)
        or (kinds[i] == "upland" and gis[i] % 10 == 2 and gis[i] // 10 == gis[group[i]] // 10)
        for i in group
    ) and len({gis[i] // 10 for i in floodplain}) == len(floodplain)
    if floodplain and not qswat:
        notes.append(
            "aquifer gis_id does not follow the QSWAT+ pattern (subbasin * 10 + 1 or 2): "
            "subbasins are numbered by the gis_id of their floodplain aquifer"
        )
    number = {i: (gis[i] // 10 if qswat else gis[i]) for i in floodplain}
    sub_of_aquifer = {i: number[g] for i, g in group.items()}

    # routing units: their channel and, through the aquifer they recharge, their subbasin
    units: list[RoutingUnit] = []
    for r in rout_unit:
        channel = next((c.obj_id for c in r.connections if c.obj_typ == "sdc"), None)
        subs = {
            sub_of_aquifer[c.obj_id]
            for c in r.connections
            if c.obj_typ == "aqu" and c.obj_id in sub_of_aquifer
        }
        if len(subs) > 1:
            notes.append(f"routing unit {r.name} recharges aquifers of subbasins {sorted(subs)}")
        units.append(
            RoutingUnit(
                id=r.id,
                name=r.name,
                gis_id=r.gis_id,
                area_ha=r.area,
                channel=channel,
                subbasin=min(subs) if subs else None,
            )
        )

    # channels: subbasin from their routing units, else from a floodplain aquifer draining to them
    area: dict[int, float] = defaultdict(float)
    sub_area: dict[int, dict[int, float]] = defaultdict(lambda: defaultdict(float))
    for u in units:
        if u.channel is not None:
            area[u.channel] += u.area_ha
            if u.subbasin is not None:
                sub_area[u.channel][u.subbasin] += u.area_ha
    drained_by = {
        next(c.obj_id for c in main[i] if c.obj_typ == "sdc"): number[i] for i in floodplain
    }
    channels: list[Channel] = []
    for c in chandeg:
        shares = sub_area.get(c.id, {})
        if len(shares) > 1:
            notes.append(f"channel {c.name} has routing units in subbasins {sorted(shares)}")
        sub = max(shares, key=lambda s: shares[s]) if shares else drained_by.get(c.id)
        channels.append(
            Channel(
                id=c.id,
                name=c.name,
                subbasin=sub,
                downstream=tuple(
                    (x.obj_typ, x.obj_id) for x in c.connections if x.obj_typ in _ROUTE
                ),
                area_ha=area.get(c.id, 0.0),
            )
        )
    by_channel = {c.id: c for c in channels}

    reservoirs = [
        Reservoir(
            id=r.id,
            name=r.name,
            downstream=tuple((x.obj_typ, x.obj_id) for x in r.connections if x.obj_typ in _ROUTE),
            receives_water=("res", r.id) in targets,
        )
        for r in reservoir
    ]
    for res in reservoirs:
        if not res.receives_water:
            notes.append(f"reservoir {res.name}: no object routes water to it")

    subbasins: list[Subbasin] = []
    graph_down = {("sdc", c.id): list(c.downstream) for c in channels} | {
        ("res", res.id): list(res.downstream) for res in reservoirs
    }
    for i, fp in floodplain.items():
        sub = number[i]
        outlet = next(c.obj_id for c in main[i] if c.obj_typ == "sdc")
        members = tuple(sorted(c.id for c in channels if c.subbasin == sub))
        leaving = [c for c in members if not _reaches_member(c, set(members), graph_down)]
        if outlet not in by_channel:
            notes.append(
                f"aquifer {fp.name} drains to channel {outlet}, which is not in chandeg.con"
            )
        elif leaving != [outlet]:
            notes.append(
                f"subbasin {sub}: its aquifer drains to channel {outlet}, but the channels "
                f"leaving the subbasin are {leaving}"
            )
        uplands = tuple(sorted(a for a, g in group.items() if g == i and a != i))
        subbasins.append(
            Subbasin(
                id=sub,
                outlet=outlet,
                channels=members,
                floodplain_aquifer=i,
                upland_aquifers=uplands,
                routing_units=tuple(u.id for u in units if u.subbasin == sub),
                area_ha=sum(by_channel[c].area_ha for c in members),
                aquifer_area_ha=fp.area + sum(aquifer_area[a] for a in uplands),
            )
        )
    if chandeg and not aquifer:
        notes.append("no aquifer.con: subbasins cannot be derived")

    return BasinGraph(
        channels=channels,
        reservoirs=reservoirs,
        aquifers=[
            Aquifer(
                id=a.id,
                name=a.name,
                gis_id=a.gis_id,
                area_ha=a.area,
                kind=kinds[a.id],
                subbasin=sub_of_aquifer.get(a.id),
                drains_to=(main[a.id][0].obj_typ, main[a.id][0].obj_id) if main[a.id] else None,
            )
            for a in aquifer
        ],
        routing_units=units,
        subbasins=sorted(subbasins, key=lambda s: s.id),
        links=links,
        notes=notes,
    )


def _links(source: NodeKey, connections: Iterable[ConConnection]) -> list[Link]:
    return [Link(source, (c.obj_typ, c.obj_id), c.hyd_typ, c.frac) for c in connections]


def _floodplain_of(
    aquifer: int, main: dict[int, list[ConConnection]], kinds: dict[int, AquiferKind]
) -> int | None:
    seen = {aquifer}
    current = aquifer
    while kinds.get(current) == "upland":
        nxt = next((c.obj_id for c in main[current] if c.obj_typ == "aqu"), None)
        if nxt is None or nxt in seen:
            return None
        seen.add(nxt)
        current = nxt
    return current if kinds.get(current) == "floodplain" else None


def _reaches_member(channel: int, members: set[int], down: dict[NodeKey, list[NodeKey]]) -> bool:
    """True when ``channel``'s water enters another member channel (through reservoirs too)."""
    todo = list(down.get(("sdc", channel), []))
    seen: set[NodeKey] = set()
    while todo:
        node = todo.pop()
        if node in seen:
            continue
        seen.add(node)
        if node[0] == "sdc":
            if node[1] in members and node[1] != channel:
                return True
            continue  # left the subbasin through a channel of another one
        todo.extend(down.get(node, []))
    return False


__all__ = [
    "Aquifer",
    "AquiferKind",
    "BasinGraph",
    "Catchment",
    "Channel",
    "Link",
    "NodeKey",
    "Reservoir",
    "RoutingUnit",
    "Subbasin",
    "build_basin_graph",
]
