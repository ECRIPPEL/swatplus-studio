"""Topology helpers derived from parsed TxtInOut connectivity tables.

The connectivity (``*.con``) files already encode the SWAT+ spatial
graph — HRUs feed routing units, which feed channels, which may feed
further channels / reservoirs / aquifers. For downstream code (figures,
calibration targets, upstream-aggregation queries) we don't want each
caller to re-interpret ``out_tot`` and the trailing connection tuples
— :class:`TopologyAccessor` wraps a parsed :class:`TxtInOutProject` and
exposes the most common graph-level questions as one-line methods.

:meth:`TopologyAccessor.outfall_channels` names the channels with
``out_tot == 0`` (no downstream receivers); on the URU fixture that is
exactly ``["cha033"]``. :meth:`TopologyAccessor.graph` builds the whole
basin graph (:mod:`swatplus_studio.parser.basin_graph`): subbasins, their
outlets, aquifers, routing units and the upstream area of every channel.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from swatplus_studio.parser.basin_graph import BasinGraph
    from swatplus_studio.parser.txtinout import TxtInOutProject


class TopologyAccessor:
    """Graph-level queries over a parsed :class:`TxtInOutProject`."""

    def __init__(self, project: TxtInOutProject) -> None:
        self._project = project

    def outfall_channels(self) -> tuple[str, ...]:
        """Return the names of channels with no downstream receiver.

        Reads the already-parsed ``chandeg.con`` and selects rows whose
        ``out_tot`` is ``0``. Returns an empty tuple when the project
        has no ``chandeg.con`` (channels-free projects), and preserves
        the order channels appear in the file.
        """
        chandeg = self._project.chandeg_con
        if chandeg is None:
            return ()
        return tuple(row.name for row in chandeg.rows if row.out_tot == 0)

    def graph(self) -> BasinGraph:
        """The basin graph: channels, reservoirs, aquifers, routing units and subbasins."""
        from swatplus_studio.parser.basin_graph import build_basin_graph

        return build_basin_graph(self._project)


__all__ = ["TopologyAccessor"]
