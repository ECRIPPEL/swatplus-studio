"""The basin as a light vector drawing (``GET /api/network``).

Each channel of ``chandeg.con`` is a point at its centroid (``lat``,
``lon``) with its drainage area (``area``, hectares); the basin graph says
which channel each one drains to, through a reservoir when one is in
between. Joining every channel to the one downstream draws the river
network without any GIS file: a few kilobytes even for thousands of
channels. The outfalls, the subbasin outlets, the reservoirs that get
water and the observed stations paired with a channel are marked.
"""

from __future__ import annotations

from typing import Any

from swatplus_studio.parser.basin_graph import BasinGraph, NodeKey
from swatplus_studio.parser.txtinout import TxtInOutProject

__all__ = ["basin_network"]

_HA_PER_KM2 = 100.0


def _downstream_channels(graph: BasinGraph, nodes: tuple[NodeKey, ...]) -> list[int]:
    """The channels ``nodes`` lead to, looking through reservoirs."""
    found: list[int] = []
    seen: set[NodeKey] = set()
    todo = list(nodes)
    while todo:
        node = todo.pop(0)
        if node in seen:
            continue
        seen.add(node)
        kind, ident = node
        if kind == "sdc" and ident in graph.channels:
            found.append(ident)
        elif kind == "res" and ident in graph.reservoirs:
            todo.extend(graph.reservoirs[ident].downstream)
    return found


def basin_network(
    project: TxtInOutProject, graph: BasinGraph | None = None
) -> dict[str, Any] | None:
    """Channels as points joined to the channel downstream; None without ``chandeg.con``.

    ``graph`` is the project's basin graph when the caller has it already.
    """
    table = project.chandeg_con
    if table is None or not table.rows:
        return None
    if graph is None:
        graph = project.topology.graph()
    rows = {r.id: r for r in table.rows}
    outfalls = set(graph.outfalls)  # a property that walks every channel: once
    channels = []
    for row in table.rows:
        node = graph.channels.get(row.id)
        to = _downstream_channels(graph, node.downstream) if node is not None else []
        channels.append(
            {
                "id": row.id,
                "name": row.name,
                "lat": row.lat,
                "lon": row.lon,
                "areaKm2": round(row.area / _HA_PER_KM2, 3),
                "subbasin": None if node is None else node.subbasin,
                "to": [c for c in to if c in rows and c != row.id],  # no zero-length lines
                "outfall": row.id in outfalls,
                "subbasinOutlet": graph.is_subbasin_outlet(row.id),
            }
        )
    reservoirs = []
    if project.reservoir_con is not None:
        for res in project.reservoir_con.rows:
            known = graph.reservoirs.get(res.id)
            if known is not None and known.receives_water:
                reservoirs.append({"id": res.id, "name": res.name, "lat": res.lat, "lon": res.lon})
    gauges = []
    if project.observed is not None:
        for gauge in project.observed.gauges:
            if gauge.channel_id in rows and gauge.extra.get("match") != "excluded":
                gauges.append(
                    {
                        "code": gauge.code,
                        "name": gauge.extra.get("station_name") or None,
                        "channelId": gauge.channel_id,
                    }
                )
    return {
        "channels": channels,
        "reservoirs": reservoirs,
        "gauges": gauges,
        "subbasins": len(graph.subbasins),
    }
