"""The basin drawn from chandeg.con (``GET /api/network``)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

import swatplus_studio.api.server as server
from swatplus_studio.api.network import basin_network
from swatplus_studio.parser.txtinout import TxtInOutProject

FIXTURE = Path(__file__).parents[1] / "fixtures" / "txtinout_minimal"


def test_every_channel_is_a_point_joined_to_the_one_downstream() -> None:
    project = TxtInOutProject.read(FIXTURE)
    network = basin_network(project)
    assert network is not None
    channels = {c["id"]: c for c in network["channels"]}
    assert channels and len(channels) == len(project.chandeg_con.rows)  # type: ignore[union-attr]
    for row in project.chandeg_con.rows:  # type: ignore[union-attr]
        drawn = channels[row.id]
        assert (drawn["lat"], drawn["lon"]) == (row.lat, row.lon)
        assert drawn["areaKm2"] == round(row.area / 100, 3)
        assert all(down in channels and down != row.id for down in drawn["to"])
    assert all(c["to"] == [] for c in channels.values() if c["outfall"])
    assert network["gauges"] == []  # no observed data attached


def test_the_endpoint_serves_the_network() -> None:
    res = TestClient(server.create_app(FIXTURE)).get("/api/network")
    assert res.status_code == 200
    body = res.json()
    assert {"channels", "reservoirs", "gauges", "subbasins"} <= set(body)
    assert {"id", "name", "lat", "lon", "areaKm2", "to", "outfall"} <= set(body["channels"][0])
