"""Tests for the SWAT+ Editor check port, Land use summary section (``lu.*`` rules).

The minimal fixture has two HRUs, ``hru00001`` (``frse_lum``) and
``hru00002`` (``corn_lum``). Each test gives both the balanced values
below, where no rule fires, and overrides some values of ``hru00002``,
so a rule that fires names land use ``corn`` only.
"""

from __future__ import annotations

from typing import Any

import pandas as pd
import pytest

from swatplus_studio.diagnostics import DiagnosticEngine, Finding
from swatplus_studio.parser.outputs import OutputsNamespace
from swatplus_studio.parser.txtinout import TxtInOutProject

_RULES = (
    "lu.name_lookup",
    "lu.cn",
    "lu.et_ratio",
    "lu.surq_ratio",
    "lu.surq_vs_cn",
    "lu.no3_yield",
    "lu.biomass",
    "lu.area",
    "lu.precip",
    "lu.hru_cn",
)
# cn 70: expected surface runoff (0.0129 x 70 - 0.2857) x 0.26 x 1000 = 160.5 mm,
# so surq_cont 120 mm is 0.75 of it; ET / P 0.5; 8 t/ha of biomass.
_BALANCED: dict[str, float] = {
    "cn": 70.0,
    "irr": 0.0,
    "precip": 1000.0,
    "surq_cont": 120.0,
    "et": 500.0,
    "sedyld": 1.0,
    "surqno3": 5.0,
    "sedorgn": 5.0,
    "bioms": 8000.0,
    "yield": 2000.0,
}
_WB = ("cn", "irr", "precip", "surq_cont", "et")
_LS = ("sedyld", "surqno3", "sedorgn")
_PW = ("bioms", "yield")


def _project(
    base: TxtInOutProject, *, extra_hru: str | None = None, **overrides: float
) -> TxtInOutProject:
    rows = []
    names = ["hru00001", "hru00002", *([extra_hru] if extra_hru else [])]
    for unit, name in enumerate(names, 1):
        values = {**_BALANCED, **(overrides if name == "hru00002" else {})}
        rows.append({"unit": unit, "gis_id": unit, "name": name, **values})
    frame = pd.DataFrame(rows)

    def part(columns: tuple[str, ...]) -> pd.DataFrame:
        return frame[["unit", "gis_id", "name", *columns]].copy()

    outputs = OutputsNamespace(
        folder=base.folder, hru_wb_aa=part(_WB), hru_ls_aa=part(_LS), hru_pw_aa=part(_PW)
    )
    return base.model_copy(update={"outputs": outputs})


def _findings(project: TxtInOutProject, rule_id: str | None = None) -> list[Finding]:
    found = DiagnosticEngine.from_builtin_rules().run(project, stage="evaluation")
    return [f for f in found if f.rule_ref in _RULES and rule_id in (None, f.rule_ref)]


def test_rules_load_as_editor_warnings() -> None:
    rules = {r.id: r for r in DiagnosticEngine.from_builtin_rules().rules}
    for rule_id in _RULES:
        assert rules[rule_id].severity == "warning"
        assert rules[rule_id].references == ("swatplus_editor_check",)
    assert rules["lu.hru_cn"].requires == ("outputs.hru_wb_aa",)


def test_balanced_land_uses_pass_every_check(clean_setup_project: TxtInOutProject) -> None:
    assert _findings(_project(clean_setup_project)) == []


@pytest.mark.parametrize(
    ("rule_id", "overrides", "editor_text", "detail"),
    [
        ("lu.cn", {"cn": 96.0}, "corn curve number may be too high", "cn = 96.0, above 95"),
        ("lu.cn", {"cn": 30.0}, "corn curve number may be too low", "cn = 30.0, below 35"),
        (
            "lu.et_ratio",
            {"et": 200.0},
            "corn ET less than 31% of irrigation water + precipitation",
            "et / precip = 0.200, below 0.31",
        ),
        (
            "lu.et_ratio",
            {"et": 990.0},
            "corn ET more than 98% of irrigation water + precipitation",
            "et / (precip + irr) = 0.990, above 0.98",
        ),
        (
            "lu.surq_ratio",
            {"surq_cont": 600.0},
            "corn more than 1/2 precipitation is runoff",
            "surq_cont / precip = 0.600, above 0.5",
        ),
        (
            "lu.surq_ratio",
            {"surq_cont": 5.0},
            "corn less than 1% of precipitation in runoff",
            "surq_cont / precip = 0.005, below 0.01",
        ),
        (
            "lu.surq_vs_cn",
            {"surq_cont": 300.0},
            "corn surface runoff may be excessive",
            "surq_cont / expected = 1.869, above 1.5",
        ),
        (
            "lu.surq_vs_cn",
            {"surq_cont": 60.0},
            "corn surface runoff may be too low",
            "surq_cont / expected = 0.374, below 0.5",
        ),
        (
            "lu.no3_yield",
            {"surqno3": 90.0},
            "corn nitrate yield may be too high 90.00 kg/ha",
            "surqno3 above 80",
        ),
        (
            "lu.biomass",
            {"bioms": 60000.0},
            "corn biomass may be too high 60.00 t/ha",
            "bioms above 50 t/ha",
        ),
        (
            "lu.biomass",
            {"bioms": 500.0},
            "corn biomass may be too low 0.50 t/ha",
            "bioms below 1 t/ha",
        ),
        (
            "lu.precip",
            {"precip": 3500.0, "et": 1500.0, "surq_cont": 400.0},
            "corn precipitation greater than 3400mm/yr",
            "precip = 3500.0 mm, above 3400",
        ),
        (
            "lu.precip",
            {"precip": 60.0, "et": 30.0, "surq_cont": 7.0},
            "corn precipitation less than 65mm/yr",
            "precip = 60.0 mm, below 65",
        ),
    ],
)
def test_each_check_reports_the_editor_text_and_its_numbers(
    clean_setup_project: TxtInOutProject,
    rule_id: str,
    overrides: dict[str, float],
    editor_text: str,
    detail: str,
) -> None:
    findings = _findings(_project(clean_setup_project, **overrides), rule_id)
    assert len(findings) == 1, [f.message for f in findings]
    finding = findings[0]
    assert finding.location == "hru_wb_aa.txt:corn"
    assert finding.message.startswith(f"{editor_text} (land use 'corn', 1 HRUs, ")
    assert detail in finding.message
    assert finding.evidence["editor_message"] == editor_text


def test_values_are_weighted_by_hru_area(clean_setup_project: TxtInOutProject) -> None:
    # Both HRUs in one land use: cn 96 on 9,699 ha and 70 on 8,540 ha average to 83.8.
    assert clean_setup_project.hru_data is not None
    rows = tuple(
        r.model_copy(update={"lu_mgt": "corn_lum"}) for r in clean_setup_project.hru_data.rows
    )
    base = clean_setup_project.model_copy(
        update={"hru_data": clean_setup_project.hru_data.model_copy(update={"rows": rows})}
    )
    project = _project(base, cn=130.0)
    (finding,) = _findings(project, "lu.cn")
    expected = (70 * 8539.81964 + 130 * 9699.48441) / (8539.81964 + 9699.48441)
    assert f"cn = {expected:.1f}, above 95" in finding.message
    assert "2 HRUs, 18,239.30 ha" in finding.message


def test_a_land_use_of_less_than_five_hundredths_of_a_hectare(
    clean_setup_project: TxtInOutProject,
) -> None:
    assert clean_setup_project.hru_con is not None
    rows = tuple(
        r.model_copy(update={"area": 0.01}) if r.name == "hru00002" else r
        for r in clean_setup_project.hru_con.rows
    )
    base = clean_setup_project.model_copy(
        update={"hru_con": clean_setup_project.hru_con.model_copy(update={"rows": rows})}
    )
    (finding,) = _findings(_project(base), "lu.area")
    assert finding.message.startswith("corn HRU area is less than 5 hectares, is this necessary?")
    assert "area = 0.0100 ha, below 0.05" in finding.message


def test_hru_curve_numbers_above_98_are_listed(clean_setup_project: TxtInOutProject) -> None:
    (finding,) = _findings(_project(clean_setup_project, cn=99.0), "lu.hru_cn")
    assert finding.message == (
        "Curve number may be too high (>98) for the following HRUs: hru00002 "
        "(1 HRUs with cn above 98)"
    )


def test_an_output_hru_missing_from_hru_con_is_reported(
    clean_setup_project: TxtInOutProject,
) -> None:
    (finding,) = _findings(_project(clean_setup_project, extra_hru="hru00009"), "lu.name_lookup")
    assert finding.message.startswith("Could not successfully lookup landuse name for hru00009.")


def test_outputs_listing_other_hrus_are_one_info_skip(
    clean_setup_project: TxtInOutProject,
) -> None:
    project = _project(clean_setup_project)
    ls = project.outputs.hru_ls_aa
    assert ls is not None
    outputs = project.outputs.model_copy(update={"hru_ls_aa": ls.iloc[:1]})
    findings: list[Any] = _findings(project.model_copy(update={"outputs": outputs}), "lu.cn")
    assert [f.severity for f in findings] == ["info"]
    assert "do not list the same HRUs" in findings[0].message
