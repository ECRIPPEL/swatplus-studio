"""Tests for :mod:`swatplus_studio.parser.basin_graph`."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from swatplus_studio.parser.basin_graph import BasinGraph, build_basin_graph
from swatplus_studio.parser.inputs.aquifer_con import parse_aquifer_con
from swatplus_studio.parser.inputs.chandeg_con import parse_chandeg_con
from swatplus_studio.parser.inputs.reservoir_con import parse_reservoir_con
from swatplus_studio.parser.inputs.rout_unit_con import parse_rout_unit_con
from swatplus_studio.parser.txtinout import TxtInOutProject

Row = tuple[int, int, float, list[tuple[str, int, str, float]]]  # id, gis_id, area, links
_TYPE_COLUMN = {
    "chandeg.con": "lcha",
    "reservoir.con": "res",
    "aquifer.con": "aqu",
    "rout_unit.con": "rtu",
}
_PREFIX = {
    "chandeg.con": "cha",
    "reservoir.con": "res",
    "aquifer.con": "aqu",
    "rout_unit.con": "rtu",
}


def _write(folder: Path, name: str, rows: list[Row]) -> Path:
    header = (
        f"id  name  gis_id  area  lat  lon  elev  {_TYPE_COLUMN[name]}  wst  cst  ovfl  rule  "
        "out_tot  obj_typ  obj_id  hyd_typ  frac"
    )
    lines = [f"{name}: test basin", header]
    for i, gis, area, links in rows:
        tail = "  ".join(f"{t}  {o}  {h}  {f}" for t, o, h, f in links)
        lines.append(
            f"{i}  {_PREFIX[name]}{i:03d}  {gis}  {area}  0  0  0  {i}  sta1  0  0  0  {len(links)}  {tail}"
        )
    path = folder / name
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _graph(folder: Path, files: dict[str, list[Row]]) -> BasinGraph:
    parsers: dict[str, Any] = {
        "chandeg.con": ("chandeg_con", parse_chandeg_con),
        "reservoir.con": ("reservoir_con", parse_reservoir_con),
        "aquifer.con": ("aquifer_con", parse_aquifer_con),
        "rout_unit.con": ("rout_unit_con", parse_rout_unit_con),
    }
    project = SimpleNamespace(
        chandeg_con=None, reservoir_con=None, aquifer_con=None, rout_unit_con=None
    )
    for name, rows in files.items():
        field, parse = parsers[name]
        setattr(project, field, parse(_write(folder, name, rows)))
    return build_basin_graph(project)  # type: ignore[arg-type]


def _basin() -> dict[str, list[Row]]:
    """Two outfalls: 1 -> 2 -> 3 and 4 -> reservoir 1 -> 5 <- 6; three QSWAT+ subbasins."""
    tot = "tot"
    return {
        "chandeg.con": [
            (1, 1, 10.0, [("sdc", 2, tot, 1.0)]),
            (2, 2, 10.0, [("sdc", 3, tot, 1.0)]),
            (3, 3, 10.0, []),
            (4, 4, 10.0, [("res", 1, tot, 1.0)]),
            (5, 5, 10.0, []),
            (6, 6, 10.0, [("sdc", 5, tot, 1.0)]),
        ],
        "reservoir.con": [(1, 0, 50.0, [("sdc", 5, tot, 1.0)])],
        "aquifer.con": [
            (1, 11, 300.0, [("sdc", 2, tot, 1.0), ("aqu", 7, "rhg", 1.0)]),
            (2, 12, 100.0, [("aqu", 1, tot, 1.0), ("aqu", 7, "rhg", 1.0)]),
            (3, 21, 200.0, [("sdc", 3, tot, 1.0), ("aqu", 7, "rhg", 1.0)]),
            (4, 22, 100.0, [("aqu", 3, tot, 1.0), ("aqu", 7, "rhg", 1.0)]),
            (5, 31, 300.0, [("sdc", 5, tot, 1.0), ("aqu", 7, "rhg", 1.0)]),
            (6, 32, 200.0, [("aqu", 5, tot, 1.0), ("aqu", 7, "rhg", 1.0)]),
            (7, 7, 1300.0, []),
        ],
        # one routing unit per channel: subbasin 1 = channels 1, 2; 2 = 3; 3 = 4, 5, 6
        "rout_unit.con": [
            (i, i * 10 + 1, area, [("sdc", i, tot, 1.0), ("aqu", fp, "rhg", 1.0)])
            for i, fp, area in [
                (1, 1, 200.0),
                (2, 1, 200.0),
                (3, 3, 300.0),
                (4, 5, 100.0),
                (5, 5, 200.0),
                (6, 5, 200.0),
            ]
        ],
    }


def test_subbasins_outlets_and_outfalls(tmp_path: Path) -> None:
    graph = _graph(tmp_path, _basin())
    assert graph.notes == ()
    assert graph.outfalls == (3, 5)
    assert {s.id: s.outlet for s in graph.subbasins.values()} == {1: 2, 2: 3, 3: 5}
    assert graph.subbasins[3].channels == (4, 5, 6)
    assert graph.subbasins[1].upland_aquifers == (2,)
    assert graph.subbasins[3].aquifer_area_ha == 500.0
    kinds = {a.id: a.kind for a in graph.aquifers.values()}
    assert kinds == {
        1: "floodplain",
        2: "upland",
        3: "floodplain",
        4: "upland",
        5: "floodplain",
        6: "upland",
        7: "deep",
    }
    assert graph.is_subbasin_outlet(2)
    assert not graph.is_subbasin_outlet(1)
    assert graph.outfalls_of(1) == (3,)
    assert graph.outfalls_of(4) == (5,)


def test_catchments_pass_through_reservoirs(tmp_path: Path) -> None:
    graph = _graph(tmp_path, _basin())
    outlet = graph.catchment(5)
    assert outlet.channels == frozenset({4, 5, 6})  # channel 4 reaches 5 through the reservoir
    assert outlet.subbasins == (3,)
    assert outlet.area_ha == 500.0
    whole = graph.catchment(3)
    assert whole.subbasins == (1, 2)
    assert whole.floodplain_aquifers == (1, 3)
    assert whole.aquifer_area_ha == 700.0
    inside = graph.catchment(1)
    assert inside.subbasins == ()
    assert inside.partial_subbasin == 1  # channel 1 is not the outlet of subbasin 1
    with pytest.raises(KeyError):
        graph.catchment(99)


def test_tables(tmp_path: Path) -> None:
    graph = _graph(tmp_path, _basin())
    channels = graph.channel_table().set_index("channel")
    assert channels.loc[4, "downstream"] == "res 1"
    assert channels.loc[4, "outfall"] == "5"
    assert bool(channels.loc[2, "subbasin_outlet"])
    assert channels.loc[3, "upstream_area_km2"] == 7.0  # 700 ha
    subbasins = graph.subbasin_table().set_index("subbasin")
    assert subbasins.loc[2, "upstream_subbasins"] == 2
    paths = graph.write_tables(tmp_path / "out")
    assert [p.name for p in paths] == [
        "channels.csv",
        "subbasins.csv",
        "aquifers.csv",
        "routing_units.csv",
    ]
    routing = graph.routing_unit_table()
    assert list(routing["subbasin"]) == [1, 1, 2, 3, 3, 3]


def test_notes_for_what_does_not_fit(tmp_path: Path) -> None:
    files = _basin()
    files["aquifer.con"][0] = (1, 11, 300.0, [("sdc", 1, "tot", 1.0)])  # not the outlet
    files["reservoir.con"].append((2, 0, 10.0, [("sdc", 3, "tot", 1.0)]))  # receives nothing
    graph = _graph(tmp_path, files)
    assert any("subbasin 1" in n and "leaving the subbasin are [2]" in n for n in graph.notes)
    assert any("reservoir res002" in n for n in graph.notes)


def test_subbasins_without_the_qswat_numbering(tmp_path: Path) -> None:
    files = _basin()
    files["aquifer.con"] = [
        (1, 5, 300.0, [("sdc", 2, "tot", 1.0)]),
        (3, 9, 200.0, [("sdc", 3, "tot", 1.0)]),
        (5, 4, 300.0, [("sdc", 5, "tot", 1.0)]),
    ]
    graph = _graph(tmp_path, files)
    assert sorted(graph.subbasins) == [4, 5, 9]
    assert any("QSWAT+ pattern" in n for n in graph.notes)


def test_uru_subbasins(uru_project: Path) -> None:
    graph = TxtInOutProject.read(uru_project).topology.graph()
    assert graph.notes == ()
    assert graph.outfalls == (33,)
    assert len(graph.subbasins) == 23
    for gauge in (33, 73, 79, 194):
        assert graph.is_subbasin_outlet(gauge)
    assert graph.catchment(79).subbasins == (6,)
    assert len(graph.catchment(33).subbasins) == 23
    assert graph.catchment(5).partial_subbasin == 1
