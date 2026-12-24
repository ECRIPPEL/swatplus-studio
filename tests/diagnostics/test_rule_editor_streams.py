"""Tests for the SWAT+ Editor check port: point sources, in-stream processes, reservoirs.

``psrc.*`` compares ``recall_aa`` with the outlet channel of
``channel_sd_aa``; ``instream.*`` the basin channels (``basin_sd_cha_aa``)
with the upland sediment (``basin_ls_aa``) and those loads; ``res.*`` reads
``reservoir_aa``. Each test builds one-row frames over the clean project.
"""

from __future__ import annotations

from typing import Any

import pandas as pd
import pytest

from swatplus_studio.diagnostics import DiagnosticEngine, Finding
from swatplus_studio.parser.outputs import OutputsNamespace
from swatplus_studio.parser.txtinout import TxtInOutProject

_OUTLET = {
    "flo_out": 365.0,
    "sed_out": 100.0,
    "orgn_out": 40.0,
    "no3_out": 50.0,
    "nh3_out": 5.0,
    "no2_out": 5.0,
    "sedp_out": 8.0,
    "solp_out": 2.0,
}
_CHANNELS = {
    "sed_in": 1000.0,
    "sed_out": 800.0,
    "no3_in": 50.0,
    "no3_out": 50.0,
    "nh3_in": 5.0,
    "nh3_out": 5.0,
    "no2_in": 5.0,
    "no2_out": 5.0,
    "orgn_in": 40.0,
    "orgn_out": 40.0,
    "solp_in": 2.0,
    "solp_out": 2.0,
    "sedp_in": 8.0,
    "sedp_out": 8.0,
}
_RESERVOIR = {
    "flo_stor": 1000.0,
    "evap": 100.0,
    "seep": 50.0,
    "sed_in": 100.0,
    "sed_out": 30.0,
    **{
        f"{n}_{s}": v
        for n in ("orgn", "no3", "no2", "nh3")
        for s, v in (("in", 10.0), ("out", 7.0))
    },
    **{f"{n}_{s}": v for n in ("sedp", "solp") for s, v in (("in", 10.0), ("out", 5.0))},
}


def _frame(values: dict[str, float], name: str = "obj") -> pd.DataFrame:
    return pd.DataFrame([{"unit": 1, "gis_id": 1, "name": name, **values}])


def _project(
    base: TxtInOutProject,
    *,
    recall: list[dict[str, Any]] | None = None,
    channels: dict[str, float] | None = None,
    sedyld: float = 1.0,
    reservoirs: list[dict[str, float]] | None = None,
) -> TxtInOutProject:
    rec = None
    if recall is not None:
        rec = pd.DataFrame(
            [
                {"jday": 365, "mon": 12, "day": 31, "yr": 2001, "name": "pt1", "type": "pt", **r}
                for r in recall
            ],
            columns=[
                "jday",
                "mon",
                "day",
                "yr",
                "name",
                "type",
                "flo",
                "sed",
                "orgn",
                "sedp",
                "no3",
                "solp",
                "nh3",
                "no2",
            ],
        )
    res = None
    if reservoirs is not None:
        res = pd.DataFrame(
            [
                {"unit": i, "gis_id": i, "name": f"res{i}", **_RESERVOIR, **r}
                for i, r in enumerate(reservoirs, 1)
            ]
        )
    outputs = OutputsNamespace(
        folder=base.folder,
        channel_sd_aa=_frame(_OUTLET, "cha001"),
        basin_sd_cha_aa=_frame({**_CHANNELS, **(channels or {})}, "basin"),
        basin_ls_aa=_frame({"sedyld": sedyld}, "basin"),
        recall_aa=rec,
        reservoir_aa=res,
    )
    return base.model_copy(update={"outputs": outputs})


def _findings(project: TxtInOutProject, rule: str) -> list[Finding]:
    found = DiagnosticEngine.from_builtin_rules().run(project, stage="evaluation")
    return [f for f in found if f.rule_ref == rule]


def _area(project: TxtInOutProject) -> float:
    assert project.rout_unit_con is not None
    return sum(r.area for r in project.rout_unit_con.rows)


def test_no_point_source_is_one_info(clean_setup_project: TxtInOutProject) -> None:
    project = _project(clean_setup_project, recall=[])
    (finding,) = _findings(project, "psrc.not_present")
    assert finding.severity == "info"
    assert finding.message.startswith(
        "Inlets/point source not present (recall_aa.txt lists no recall object"
    )
    for rule in ("psrc.share", "psrc.load_without_flow", "psrc.flow_without_load", "psrc.np_ratio"):
        assert _findings(project, rule) == []


def test_point_source_shares_above_the_limits(clean_setup_project: TxtInOutProject) -> None:
    # flow 365/365 = 1 at the outlet, 0.5 from the point source: 33 % of the flow.
    recall = [
        {
            "flo": 182.5,
            "sed": 10.0,
            "orgn": 30.0,
            "no3": 0.0,
            "nh3": 0.0,
            "no2": 0.0,
            "sedp": 20.0,
            "solp": 0.0,
        }
    ]
    project = _project(clean_setup_project, recall=recall)
    shares = {f.evidence["kind"]: f for f in _findings(project, "psrc.share")}
    assert set(shares) == {"flow", "phosphorus", "nitrogen"}  # sediment 9 % stays under 30 %
    assert shares["flow"].message.startswith(
        "Inlets/point sources contribute more than 30% of the total streamflow (flow share 33.3 %"
    )
    assert (
        "Inlets/point sources N:P ratio less than 2.8 (N:P = 1.50"
        in _findings(project, "psrc.np_ratio")[0].message
    )


def test_point_sources_with_loads_but_no_flow_and_the_reverse(
    clean_setup_project: TxtInOutProject,
) -> None:
    no_flow = [
        {
            "flo": 0.0,
            "sed": 5.0,
            "orgn": 0.0,
            "no3": 0.0,
            "nh3": 0.0,
            "no2": 0.0,
            "sedp": 0.0,
            "solp": 0.0,
        }
    ]
    texts = [
        f.evidence["editor_message"]
        for f in _findings(_project(clean_setup_project, recall=no_flow), "psrc.load_without_flow")
    ]
    assert texts == ["Inlets/point sources contribute sediment but not flow, error likely"]
    flow_only = [
        {
            "flo": 10.0,
            "sed": 0.0,
            "orgn": 0.0,
            "no3": 0.0,
            "nh3": 0.0,
            "no2": 0.0,
            "sedp": 0.0,
            "solp": 0.0,
        }
    ]
    texts = [
        f.evidence["editor_message"]
        for f in _findings(
            _project(clean_setup_project, recall=flow_only), "psrc.flow_without_load"
        )
    ]
    assert texts == [
        "Inlets/point sources contribute flow, but not sediment",
        "Inlets/point sources contribute flow, but not phosphorus",
        "Inlets/point sources contribute flow, but not nitrogen",
    ]


def test_channel_erosion_and_deposition_shares(clean_setup_project: TxtInOutProject) -> None:
    area = _area(clean_setup_project)
    upland = 100.0  # t, with sedyld = 100 / area t/ha
    gain = _project(
        clean_setup_project, channels={"sed_in": 0.0, "sed_out": 150.0}, sedyld=upland / area
    )
    (erosion,) = _findings(gain, "instream.sediment")
    assert erosion.message.startswith(
        "More than 50% of sediment is from instream processes (channel erosion 60.0 %"
    )
    loss = _project(
        clean_setup_project, channels={"sed_in": 100.0, "sed_out": 2.0}, sedyld=upland / area
    )
    (deposition,) = _findings(loss, "instream.sediment")
    assert deposition.message.startswith(
        "More than 95% of sediment is deposited instream (deposition 98.0 %"
    )


@pytest.mark.parametrize(
    ("sed_out", "text"),
    [
        (1000.0, "No in-stream sediment modification; this is unusual"),
        (999.0, "Very little in-stream sediment modification (< +-2%); this is unusual"),
    ],
)
def test_little_or_no_in_stream_sediment_change(
    clean_setup_project: TxtInOutProject, sed_out: float, text: str
) -> None:
    project = _project(
        clean_setup_project,
        channels={"sed_in": 1000.0, "sed_out": sed_out},
        sedyld=100 / _area(clean_setup_project),
    )
    assert [f.evidence["editor_message"] for f in _findings(project, "instream.sediment")] == [text]


def test_a_moderate_change_is_not_called_little(clean_setup_project: TxtInOutProject) -> None:
    # 30 % deposition: the Editor's both-shares test would also say "very little"; this port does not.
    project = _project(
        clean_setup_project,
        channels={"sed_in": 100.0, "sed_out": 70.0},
        sedyld=100 / _area(clean_setup_project),
    )
    assert _findings(project, "instream.sediment") == []


def test_in_stream_nutrient_loss_and_gain(clean_setup_project: TxtInOutProject) -> None:
    # outlet N load 100 kg, P load 10 kg; no point source.
    loss = _project(clean_setup_project, channels={"no3_out": 0.0, "orgn_out": 0.0}, recall=[])
    (n,) = _findings(loss, "instream.nitrogen")
    assert n.message.startswith(
        "Excessive in-stream nitrogen modification (loss) (in-stream change -90 kg"
    )
    gain = _project(clean_setup_project, channels={"solp_out": 4.0}, recall=[])
    (p,) = _findings(gain, "instream.phosphorus")
    assert p.evidence["editor_message"] == "Excessive in-stream phosphorus modification (gain)"
    assert "20.0 % of the basin outflow at cha001" in p.message


def test_reservoir_warnings_name_the_reservoirs(clean_setup_project: TxtInOutProject) -> None:
    project = _project(
        clean_setup_project,
        reservoirs=[
            {"sed_out": 90.0, "evap": 10.0},
            {},
            {"sed_in": 0.0, "sed_out": 0.0, "flo_stor": 0.0},
        ],
    )
    (sediment,) = _findings(project, "res.sediment_trapping")
    assert sediment.message.startswith(
        "Sediment trapping efficiency less than 40% at one or more reservoirs (sediment trapping below 40 % at 1 reservoirs: res1 10.0 %)"
    )
    (evaporation,) = _findings(project, "res.evaporation")
    assert evaporation.message.startswith(
        "Evaporation losses are less than 2% at one or more reservoirs"
    )
    assert (
        "res1 1.0 %" in evaporation.message and "res3" not in evaporation.message
    )  # no stored water
    assert _findings(project, "res.seepage") == []  # 5 % of storage


def test_stale_reservoir_outputs_are_flagged(clean_setup_project: TxtInOutProject) -> None:
    project = _project(clean_setup_project, reservoirs=[{"sed_out": 90.0}])
    assert project.outputs.reservoir_aa is not None
    project.outputs.reservoir_aa.attrs["listed_in_files_out"] = False
    (finding,) = _findings(project, "res.sediment_trapping")
    assert finding.message.endswith("so it may come from an earlier run.")
