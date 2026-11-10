"""Tests for :mod:`swatplus_ai.calibration.outputs` and :mod:`swatplus_ai.observed.long`."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from swatplus_ai.calibration import (
    RunOutputs,
    check_outputs,
    flows_by_channel,
    make_extractor,
    observed_flows,
    simulated_bfi,
)
from swatplus_ai.observed import ObservedDataError
from swatplus_ai.observed.long import read_et_long, read_flow_long
from swatplus_ai.parser.basin_graph import BasinGraph
from tests.parser.test_basin_graph import _basin, _graph

_AQUIFER_HEADER = (
    " test basin SWAT+\n"
    "  jday mon day yr unit gis_id name flo dep_wt stor rchrg seep revap no3_st minp orgn orgp "
    "no3_rchg no3_loss no3_lat no3_seep flo_cha flo_res flo_ls\n"
    "  ---  mo  d   yr -    -     -    mm  m      mm   mm    mm   mm    kg/ha  kg/ha kg/ha kg/ha "
    "kg/ha    kg/ha    kg/ha   kg/ha    mm      mm      mm\n"
)


@pytest.fixture
def graph(tmp_path: Path) -> BasinGraph:
    return _graph(tmp_path, _basin())


def test_read_flow_long(tmp_path: Path) -> None:
    path = tmp_path / "flow.csv"
    path.write_text("channel,date,flow\ncha033,2001-01-01,10.5\n73,2001-01-01,NA\n33,2001-01-02,\n")
    flow = read_flow_long(path)
    assert list(flow["channel"]) == [33, 73, 33]
    assert flow["flow"].isna().tolist() == [False, True, True]
    path.write_text("channel,date,flow\n33,2001-01-01,1\n33,2001-01-01,2\n")
    with pytest.raises(ObservedDataError, match="already on line 2"):
        read_flow_long(path)
    path.write_text("channel,date,flow\nx33,2001-01-01,1\n")
    with pytest.raises(ObservedDataError, match="not a channel id"):
        read_flow_long(path)


def test_read_et_long_with_coverage(tmp_path: Path) -> None:
    path = tmp_path / "et.csv"
    path.write_text(
        "subbasin,date,modis_et_mm,modis_valid_fraction\n"
        "1,2001-01-01,80.5,0.9\n1,2001-02-01,70.0,0.3\n2,2001-01-15,,0.9\n"
    )
    et = read_et_long(path, value="modis_et_mm", coverage="modis_valid_fraction")
    assert et.to_dict("records") == [
        {"subbasin": 1, "month": pd.Timestamp("2001-01-01"), "et_mm": 80.5}
    ]
    assert len(read_et_long(path, value="modis_et_mm")) == 2
    with pytest.raises(ObservedDataError, match="lacks 'et_mm'"):
        read_et_long(path)


def test_bfi_gauges_must_be_subbasin_outlets(graph: BasinGraph) -> None:
    check_outputs(graph, RunOutputs(gauges=(2, 5), bfi_gauges=(2, 5), et_subbasins=(1, 3)))
    with pytest.raises(ValueError, match="channel 1 is not a subbasin outlet"):
        check_outputs(graph, RunOutputs(gauges=(1,), bfi_gauges=(1,)))
    with pytest.raises(ValueError, match="also be flow gauges"):
        check_outputs(graph, RunOutputs(gauges=(5,), bfi_gauges=(2,)))
    with pytest.raises(ValueError, match="not in chandeg"):
        check_outputs(graph, RunOutputs(gauges=(99,)))


def test_gauge_positions_along_the_channel(graph: BasinGraph) -> None:
    placed = RunOutputs(gauges=(2, 5), positions={2: "inlet", 5: "outlet"})
    assert placed.inflow_gauges == (2,)
    assert placed.settings()["positions"] == {"2": "inlet"}
    # all at the outlet: the record of earlier batches, so they still resume
    assert "positions" not in RunOutputs(gauges=(2,), positions={2: "outlet"}).settings()
    with pytest.raises(ValueError, match="channels that are not gauges"):
        check_outputs(graph, RunOutputs(gauges=(2,), positions={5: "middle"}))


def test_prints_follow_what_is_calibrated() -> None:
    assert RunOutputs(gauges=(3,)).prints() == {"basin_wb": ["avann"]}
    full = RunOutputs(
        gauges=(3,), bfi_gauges=(3,), et_subbasins=(1,), keep={"basin_wb": ("yearly",)}
    )
    assert full.prints() == {
        "basin_wb": ["avann", "yearly"],
        "aquifer": ["avann"],
        "lsunit_wb": ["monthly"],
    }


def test_extractor_reads_flows_aquifers_and_subbasin_et(graph: BasinGraph, tmp_path: Path) -> None:
    worker = tmp_path / "w01"
    worker.mkdir()
    (worker / "time.sim").write_text(
        "time.sim\nday_start yrc_start day_end yrc_end step\n1 2001 365 2001 0\n"
    )
    (worker / "print.prt").write_text(
        (Path(__file__).parents[1] / "fixtures" / "txtinout_minimal" / "print.prt")
        .read_text()
        .replace("\n1        0", "\n0        0", 1)
    )
    for channel, flow in ((3, 864000.0), (5, 432000.0)):
        (worker / f"cha{channel:03d}_obj.txt").write_text(
            "jday mon day yr name type flo\n"
            + "".join(f"{d} 1 {d} 2001 chandeg cha{channel:03d} {flow}\n" for d in (1, 2))
        )
    (worker / "aquifer_aa.txt").write_text(
        _AQUIFER_HEADER
        + "".join(
            f"365 12 31 2001 {a} {a} aqu{a} 1 1 1 1 1 1 1 1 1 1 1 1 1 1 {flo} 0 0\n"
            for a, flo in ((1, 100.0), (3, 200.0), (5, 300.0))
        )
    )
    (worker / "lsunit_wb_mon.txt").write_text(
        " title\n jday mon day yr unit gis_id name precip et\n - - - - - - - mm mm\n"
        + "".join(
            f"31 1 31 2001 {u} {u} rtu{u:03d} 100.0 {et}\n"
            for u, et in ((1, 40.0), (2, 60.0), (4, 30.0), (5, 60.0), (6, 90.0))
        )
    )
    outputs = RunOutputs(gauges=(3, 5), bfi_gauges=(3, 5), et_subbasins=(1, 3))
    tables = make_extractor(graph, outputs)(worker)
    assert list(tables["flow"]["cha003"]) == [10.0, 10.0]  # m3/day to m3/s
    assert sorted(tables["aquifer"]["aquifer"]) == [1, 3, 5]
    et = tables["et"].set_index("subbasin")["et_mm"]
    assert et[1] == pytest.approx(50.0)  # routing units 1 and 2, 200 ha each
    assert et[3] == pytest.approx((30 * 100 + 60 * 200 + 90 * 200) / 500)
    bfi = simulated_bfi(graph, outputs, tables["flow"], tables["aquifer"])
    # gauge 5: aquifer 5 only, 300 mm over 300 ha = 9e5 m3/yr against 5 m3/s
    assert bfi[5] == pytest.approx(300 * 300 * 10 / (5 * 86400 * 365))
    assert bfi[3] == pytest.approx((100 * 300 + 200 * 200) * 10 / (10 * 86400 * 365))


def test_flow_series_by_channel() -> None:
    wide = pd.DataFrame({"date": ["2001-01-01", "2001-01-02"], "cha033": [1.0, 2.0]})
    assert list(flows_by_channel(wide)[33]) == [1.0, 2.0]
    long = pd.DataFrame(
        {
            "channel": [33, 33],
            "date": pd.to_datetime(["2001-01-01", "2001-01-02"]),
            "flow": [3.0, 4.0],
        }
    )
    assert list(observed_flows(long)[33].index.day) == [1, 2]
