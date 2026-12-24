"""Tests for the SWAT+ Editor check port, Hydrology section (``wb.*`` rules).

Each rule gets a passing case (the balanced basin below, where none of
the seven fires) and its failing cases, built by overriding the parsed
``basin_wb_aa`` / ``aquifer_aa`` frames. ``wb.et_precip_ratio`` has its
own file. Return flow is rebuilt from ``aquifer_aa`` x ``aquifer.con``
area / ``object.cnt`` ``tot_area``; the helper gives one aquifer whose
area equals ``tot_area``, so return flow equals its ``flo``.
"""

from __future__ import annotations

import math

import pandas as pd
import pytest

from swatplus_studio.diagnostics import DiagnosticEngine, Finding
from swatplus_studio.parser.outputs import OutputsNamespace
from swatplus_studio.parser.txtinout import TxtInOutProject

_EDITOR_FILE_URL = (
    "https://github.com/swat-model/swatplus-editor/blob/"
    "c234440344e4bf2072bccb536a666d7cc111584b/src/api/actions/get_swatplus_check.py"
)
_EDITOR_RULES = (
    "wb.precip_range",
    "wb.surq_ratio",
    "wb.gw_ratio",
    "wb.latq_vs_gw",
    "wb.et_precip_ratio",
    "wb.water_yield_ratio",
    "wb.surq_vs_cn",
)
_AQUIFER_RULES = ("wb.surq_ratio", "wb.gw_ratio", "wb.latq_vs_gw", "wb.water_yield_ratio")

# A basin none of the seven Editor checks flags: total flow 300 mm =
# 1.15 x (0.26 x 1000); surface-runoff share 0.40; groundwater share
# 0.47; latq < return flow; ET < P; surq 120 mm = 0.75 x the CN-based
# expectation (0.0129 x 70 - 0.2857) x 260 = 160.5 mm.
_BALANCED: dict[str, float] = {
    "precip": 1000.0,
    "et": 500.0,
    "surq_gen": 120.0,
    "latq": 40.0,
    "cn": 70.0,
    "gw": 140.0,
}


def _engine() -> DiagnosticEngine:
    return DiagnosticEngine.from_builtin_rules()


def _evaluation(project: TxtInOutProject) -> list[Finding]:
    return [f for f in _engine().run(project, stage="evaluation") if f.rule_ref in _EDITOR_RULES]


def _by_rule(project: TxtInOutProject, rule_id: str) -> list[Finding]:
    return [f for f in _evaluation(project) if f.rule_ref == rule_id]


def _project(
    base: TxtInOutProject,
    *,
    aquifers: tuple[tuple[float, float], ...] | None = None,
    tot_area: float = 1000.0,
    **overrides: float,
) -> TxtInOutProject:
    """``base`` with a one-row ``basin_wb_aa`` and matching aquifer data.

    ``overrides`` replace values of :data:`_BALANCED`; ``gw`` is the
    return flow. ``aquifers`` gives ``(flo, area)`` per aquifer.con row
    instead, for the area-weighting tests.
    """
    values = {**_BALANCED, **overrides}
    gw = values.pop("gw")
    basin = pd.DataFrame([{"unit": 1, "gis_id": 1, "name": "basin", **values}])
    rows = aquifers if aquifers is not None else ((gw, tot_area),)
    aqu_df = pd.DataFrame(
        [
            {"unit": i, "gis_id": i, "name": f"aqu{i}", "flo": flo}
            for i, (flo, _) in enumerate(rows, 1)
        ]
    )
    assert base.aquifer_con is not None
    template = base.aquifer_con.rows[0]
    con_rows = tuple(
        template.model_copy(update={"id": i, "name": f"aqu{i:03d}", "area": area})
        for i, (_, area) in enumerate(rows, 1)
    )
    assert base.object_cnt is not None
    return base.model_copy(
        update={
            "outputs": OutputsNamespace(folder=base.folder, basin_wb_aa=basin, aquifer_aa=aqu_df),
            "aquifer_con": base.aquifer_con.model_copy(update={"rows": con_rows}),
            "object_cnt": base.object_cnt.model_copy(update={"tot_area": tot_area}),
        }
    )


def test_editor_rules_load_with_editor_reference_and_pinned_source() -> None:
    rules = {r.id: r for r in _engine().rules}
    for rule_id in _EDITOR_RULES:
        rule = rules[rule_id]
        assert rule.stage == ("evaluation",)
        assert rule.severity == "warning"
        assert rule.references == ("swatplus_editor_check",)
        assert rule.sources[0].startswith(_EDITOR_FILE_URL + "#L")


def test_aquifer_rules_require_aquifer_inputs() -> None:
    rules = {r.id: r for r in _engine().rules}
    for rule_id in _AQUIFER_RULES:
        assert set(rules[rule_id].requires) == {
            "outputs.basin_wb_aa",
            "outputs.aquifer_aa",
            "aquifer_con",
            "object_cnt",
        }


def test_balanced_basin_passes_every_editor_check(clean_setup_project: TxtInOutProject) -> None:
    assert _evaluation(_project(clean_setup_project)) == []


@pytest.mark.parametrize(
    ("rule_id", "overrides", "editor_text", "detail"),
    [
        (
            "wb.precip_range",
            {"precip": 50.0, "et": 40.0},
            "Precipitation too small. (< 65mm)",
            "precip = 50.0 mm, below 65 mm",
        ),
        (
            "wb.precip_range",
            {"precip": 4000.0},
            "Precipitation may be too high. (> 3400 mm)",
            "precip = 4000.0 mm, above 3400 mm",
        ),
        (
            "wb.surq_ratio",
            {"surq_gen": 900.0, "latq": 40.0, "gw": 60.0},
            "Surface runoff ratio may be high (> 0.8)",
            "surq_gen / total flow = 0.900, above 0.78",
        ),
        (
            "wb.surq_ratio",
            {"surq_gen": 50.0, "latq": 100.0, "gw": 150.0},
            "Surface runoff ratio may be low (< 0.2)",
            "surq_gen / total flow = 0.167, below 0.31",
        ),
        (
            "wb.gw_ratio",
            {"surq_gen": 30.0, "latq": 20.0, "gw": 250.0},
            "Groundwater ratio may be high",
            "aquifer flo / total flow = 0.833, above 0.69",
        ),
        (
            "wb.gw_ratio",
            {"surq_gen": 200.0, "latq": 20.0, "gw": 30.0},
            "Groundwater ratio may be low",
            "aquifer flo / total flow = 0.120, below 0.22",
        ),
        (
            "wb.latq_vs_gw",
            {"latq": 150.0, "gw": 100.0},
            "Lateral flow is greater than groundwater flow; may indicate a problem",
            "latq = 150.0 mm > aquifer flo = 100.0 mm",
        ),
        (
            "wb.water_yield_ratio",
            {"surq_gen": 240.0, "latq": 80.0, "gw": 280.0},
            "Water yield may be excessive",
            "total flow 600.0 mm is 2.31 times the expected water yield",
        ),
        (
            "wb.water_yield_ratio",
            {"surq_gen": 40.0, "latq": 20.0, "gw": 40.0},
            "Water yield may be too low",
            "total flow 100.0 mm is 0.38 times the expected water yield",
        ),
        (
            "wb.surq_vs_cn",
            {"surq_gen": 300.0},
            "Surface runoff may be excessive",
            "surq_gen 300.0 mm is 1.87 times the CN-based expectation",
        ),
        (
            "wb.surq_vs_cn",
            {"surq_gen": 60.0},
            "Surface runoff may be too low",
            "surq_gen 60.0 mm is 0.37 times the CN-based expectation",
        ),
    ],
)
def test_editor_rule_fires_with_editor_text(
    clean_setup_project: TxtInOutProject,
    rule_id: str,
    overrides: dict[str, float],
    editor_text: str,
    detail: str,
) -> None:
    findings = _by_rule(_project(clean_setup_project, **overrides), rule_id)
    assert len(findings) == 1
    f = findings[0]
    assert f.severity == "warning"
    assert f.location == "basin_wb_aa.txt:basin"
    assert f.id == f"{rule_id}#1"
    # UX parity: the Editor's sentence comes first, unchanged.
    assert f.message.startswith(editor_text + " (basin 'basin': ")
    assert detail in f.message
    assert f.evidence["editor_message"] == editor_text
    assert f.references == ("swatplus_editor_check",)


def test_ratio_rules_silent_when_total_flow_is_zero(
    clean_setup_project: TxtInOutProject,
) -> None:
    # The shares of total flow are undefined; the Editor's surface-runoff
    # share stays at 0 there and reads "low", which this port does not report.
    project = _project(clean_setup_project, surq_gen=0.0, latq=0.0, gw=0.0)
    assert _by_rule(project, "wb.surq_ratio") == []
    assert _by_rule(project, "wb.gw_ratio") == []
    assert _by_rule(project, "wb.latq_vs_gw") == []


def test_return_flow_is_area_weighted_over_basin_total_area(
    clean_setup_project: TxtInOutProject,
) -> None:
    # basin_aquifer_output.f90: sum(flo x aquifer area) / object.cnt tot_area
    # = (100 x 600 + 50 x 400) / 1000 = 80 mm, not the plain mean of 75.
    project = _project(
        clean_setup_project,
        aquifers=((100.0, 600.0), (50.0, 400.0)),
        tot_area=1000.0,
        latq=90.0,
    )
    findings = _by_rule(project, "wb.latq_vs_gw")
    assert len(findings) == 1
    assert findings[0].evidence["return_flow"] == 80.0


def test_return_flow_counts_shallow_and_deep_layers_over_land_area(
    clean_setup_project: TxtInOutProject,
) -> None:
    # Editor projects pair a shallow and a deep aquifer over the same land,
    # so aquifer areas add up to twice tot_area; the deep one has no flo.
    project = _project(
        clean_setup_project,
        aquifers=((140.0, 1000.0), (0.0, 1000.0)),
        tot_area=1000.0,
    )
    assert _evaluation(project) == []


def test_aquifer_rules_skipped_without_aquifer_outputs(
    clean_setup_project: TxtInOutProject,
) -> None:
    # The rules that need return flow are gated by `requires`; the
    # basin-only rules still run. Values here would fire all seven.
    project = _project(
        clean_setup_project, precip=50.0, et=60.0, surq_gen=900.0, latq=150.0, gw=10.0
    )
    outputs = project.outputs.model_copy(update={"aquifer_aa": None})
    no_aquifer = project.model_copy(update={"outputs": outputs})
    assert {f.rule_ref for f in _evaluation(project)} == set(_EDITOR_RULES)
    assert {f.rule_ref for f in _evaluation(no_aquifer)} == {
        "wb.precip_range",
        "wb.et_precip_ratio",
        "wb.surq_vs_cn",
    }


def test_aquifer_rules_skipped_without_object_cnt(
    clean_setup_project: TxtInOutProject,
) -> None:
    project = _project(clean_setup_project, latq=150.0, gw=100.0).model_copy(
        update={"object_cnt": None}
    )
    assert not any(f.rule_ref in _AQUIFER_RULES for f in _evaluation(project))


def test_unmatched_aquifer_unit_gives_info_skip(clean_setup_project: TxtInOutProject) -> None:
    project = _project(clean_setup_project)
    aqu = project.outputs.aquifer_aa
    assert aqu is not None
    outputs = project.outputs.model_copy(update={"aquifer_aa": aqu.assign(unit=7)})
    findings = _evaluation(project.model_copy(update={"outputs": outputs}))
    assert {f.rule_ref for f in findings} == set(_AQUIFER_RULES)
    for f in findings:
        assert f.severity == "info"
        assert f.evidence["unit"] == 7
        assert "no row 7 in aquifer.con" in f.message


def test_zero_basin_area_gives_info_skip(clean_setup_project: TxtInOutProject) -> None:
    findings = _evaluation(_project(clean_setup_project, tot_area=0.0))
    assert {f.rule_ref for f in findings} == set(_AQUIFER_RULES)
    assert all(f.severity == "info" and "tot_area" in f.message for f in findings)


def test_missing_cn_gives_info_skip_for_cn_rule_only(
    clean_setup_project: TxtInOutProject,
) -> None:
    findings = _evaluation(_project(clean_setup_project, cn=math.nan))
    assert len(findings) == 1
    f = findings[0]
    assert f.rule_ref == "wb.surq_vs_cn"
    assert f.severity == "info"
    assert f.evidence["missing_columns"] == ("cn",)
