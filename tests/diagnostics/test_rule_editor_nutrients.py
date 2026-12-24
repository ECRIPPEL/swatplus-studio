"""Tests for the SWAT+ Editor check port: nutrient cycles, plant growth, landscape losses.

The ``nb.*`` (Nitrogen and Phosphorus cycle), ``pw.*`` (Plant growth)
and ``ls.*`` (Landscape nutrient losses) rules read one basin row of
``basin_nb_aa``, ``basin_pw_aa`` and ``basin_ls_aa``. Each rule gets the
fertilized basin below, where none fires, and its failing cases, built
by overriding columns of those frames.
"""

from __future__ import annotations

import pandas as pd
import pytest

from swatplus_studio.diagnostics import DiagnosticEngine, Finding
from swatplus_studio.parser.outputs import OutputsNamespace
from swatplus_studio.parser.txtinout import TxtInOutProject

_EDITOR_FILE_URL = (
    "https://github.com/swat-model/swatplus-editor/blob/"
    "c234440344e4bf2072bccb536a666d7cc111584b/src/api/actions/get_swatplus_check.py"
)
_RULES = (
    "nb.denitrification",
    "nb.n_uptake",
    "nb.p_uptake",
    "pw.p_stress",
    "pw.n_stress",
    "pw.water_stress",
    "pw.yield",
    "pw.biomass",
    "ls.n_total",
    "ls.no3_surq",
    "ls.orgn",
    "ls.solp_surq",
    "ls.orgp",
    "ls.n_solubility",
    "ls.p_solubility",
)

# A fertilized basin none of the checks flags (kg/ha unless noted):
# denit / fertn 0.1, uptake / applied 0.8 (N) and 0.6 (P), stress 5-20,
# N losses 30 = 0.3 x fertn, N solubility 2 / 12, P solubility 0.3 / 1.3.
_NB = {"denit": 10.0, "fertn": 100.0, "fertp": 20.0}
_PW = {
    "strsp": 5.0,
    "strsn": 10.0,
    "strsw": 20.0,
    "yield": 3000.0,
    "bioms": 8000.0,
    "nplt": 80.0,
    "pplnt": 12.0,
}
_LS = {"sedorgn": 10.0, "surqno3": 2.0, "lat3no3": 18.0, "sedorgp": 1.0, "surqsolp": 0.3}


def _project(base: TxtInOutProject, **overrides: float) -> TxtInOutProject:
    """``base`` with one-row basin nutrient, plant and loss outputs; ``overrides`` by column."""

    def frame(values: dict[str, float]) -> pd.DataFrame:
        row = {k: overrides.get(k, v) for k, v in values.items()}
        return pd.DataFrame([{"unit": 1, "gis_id": 1, "name": "basin", **row}])

    outputs = OutputsNamespace(
        folder=base.folder,
        basin_nb_aa=frame(_NB),
        basin_pw_aa=frame(_PW),
        basin_ls_aa=frame(_LS),
    )
    return base.model_copy(update={"outputs": outputs})


def _findings(project: TxtInOutProject) -> list[Finding]:
    engine = DiagnosticEngine.from_builtin_rules()
    return [f for f in engine.run(project, stage="evaluation") if f.rule_ref in _RULES]


def test_rules_load_with_editor_reference_and_source() -> None:
    rules = {r.id: r for r in DiagnosticEngine.from_builtin_rules().rules}
    for rule_id in _RULES:
        rule = rules[rule_id]
        assert rule.stage == ("evaluation",)
        assert rule.severity == "warning"
        assert rule.references == ("swatplus_editor_check",)
        assert rule.sources == (_EDITOR_FILE_URL,)
    assert set(rules["nb.n_uptake"].requires) == {"outputs.basin_nb_aa", "outputs.basin_pw_aa"}
    assert set(rules["ls.n_total"].requires) == {"outputs.basin_ls_aa", "outputs.basin_nb_aa"}


def test_fertilized_basin_passes_every_check(clean_setup_project: TxtInOutProject) -> None:
    assert _findings(_project(clean_setup_project)) == []


@pytest.mark.parametrize(
    ("rule_id", "overrides", "editor_text", "detail"),
    [
        (
            "nb.denitrification",
            {"denit": 0.0},
            "Denitrification is zero, consider decreasing SDNCO: (Denitrification threshold "
            "water content)",
            "denit = 0 kg/ha",
        ),
        (
            "nb.denitrification",
            {"denit": 0.5},
            "Denitrification is less than 2% of the applied fertilizer amount",
            "denit / fertn = 0.005, below 0.01",
        ),
        (
            "nb.denitrification",
            {"denit": 45.0},
            "Denitrification is greater than 25% of the applied fertilizer amount",
            "denit / fertn = 0.450, above 0.4",
        ),
        (
            "nb.n_uptake",
            {"nplt": 30.0},
            "Crop is consuming less than half the amount of applied nitrogen",
            "plant N uptake / applied fertilizer N = 0.300, below 0.5",
        ),
        (
            "nb.p_uptake",
            {"pplnt": 4.0},
            "Crop is consuming less than half the amount of applied phosphorus",
            "plant P uptake / applied fertilizer P = 0.200, below 0.5",
        ),
        ("pw.p_stress", {"strsp": 61.0}, "More than 100 days of phosphorus stress", "above 60"),
        ("pw.p_stress", {"strsp": 0.5}, "Unusually low phosphorus stress", "below 1"),
        ("pw.n_stress", {"strsn": 70.0}, "More than 100 days of nitrogen stress", "above 60"),
        ("pw.n_stress", {"strsn": 0.0}, "Unusually low nitrogen stress", "below 1"),
        ("pw.water_stress", {"strsw": 81.0}, "More than 100 days of water stress", "above 80"),
        (
            "pw.yield",
            {"yield": 0.2},
            "Yield may be low if there is harvested crop",
            "yield = 0.200 kg/ha, below 0.5",
        ),
        (
            "pw.biomass",
            {"bioms": 0.5},
            "Biomass averages less than 1 metric ton per hectare",
            "bioms = 0.500 kg/ha, below 1",
        ),
        (
            "ls.n_total",
            {"lat3no3": 40.0},
            "Total nitrogen losses are greater than 40% of applied N",
            "N losses 52.00 kg/ha",
        ),
        (
            "ls.n_total",
            {"sedorgn": 1.0, "surqno3": 1.0, "lat3no3": 1.0},
            "Total nitrogen losses are less than 8% of applied N, may be incorrect in agricultural "
            "areas. Likely fine in unmanaged areas or forest dominated watersheds.",
            "below 0.1 x fertn",
        ),
        (
            "ls.no3_surq",
            {"surqno3": 5.0},
            "Nitrate losses in surface runoff may be high",
            "above 4.7",
        ),
        (
            "ls.no3_surq",
            {"surqno3": 0.1},
            "Nitrate losses in surface runoff may be low",
            "below 0.15",
        ),
        (
            "ls.orgn",
            {"sedorgn": 40.0},
            "Organic/Particulate nitrogen losses in surface runoff may be high",
            "sedorgn = 40.000 kg/ha, above 33",
        ),
        (
            "ls.orgn",
            {"sedorgn": 0.2},
            "Organic/Particulate nitrogen losses in surface runoff may be low",
            "below 0.3",
        ),
        (
            "ls.solp_surq",
            {"surqsolp": 1.5},
            "Soluble phosphorus losses in surface runoff may be high",
            "above 1.2",
        ),
        (
            "ls.solp_surq",
            {"surqsolp": 0.01, "sedorgp": 0.05},
            "Soluble phosphorus losses in surface runoff may be low",
            "below 0.025",
        ),
        (
            "ls.orgp",
            {"sedorgp": 15.0},
            "Organic/Particulate phosphorus losses in surface runoff may be high",
            "above 14",
        ),
        (
            "ls.n_solubility",
            {"surqno3": 4.0, "sedorgn": 0.5, "lat3no3": 30.0},
            "Solubility ratio for nitrogen in runoff is high",
            "surqno3 / (surqno3 + sedorgn) = 0.889, above 0.85",
        ),
        (
            "ls.p_solubility",
            {"sedorgp": 3.0},
            "Solubility ratio for phosphorus in runoff is low, may indicate a problem",
            "surqsolp / (surqsolp + sedorgp) = 0.091, below 0.13",
        ),
        (
            "ls.p_solubility",
            {"sedorgp": 0.01},
            "Solubility ratio for phosphorus in runoff is high, may be ok in uncultivated areas",
            "above 0.95",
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
    findings = [
        f for f in _findings(_project(clean_setup_project, **overrides)) if f.rule_ref == rule_id
    ]
    assert len(findings) == 1, [
        f.message for f in _findings(_project(clean_setup_project, **overrides))
    ]
    finding = findings[0]
    assert finding.severity == "warning"
    assert finding.message.startswith(f"{editor_text} (basin 'basin': ")
    assert detail in finding.message
    assert finding.evidence["editor_message"] == editor_text


def test_without_fertilizer_the_ratio_checks_stay_quiet(
    clean_setup_project: TxtInOutProject,
) -> None:
    # No fertilizer: the ratios to applied N and P are undefined. The Editor
    # still reports any N loss as "greater than 40% of applied N"; this port
    # does not.
    project = _project(clean_setup_project, fertn=0.0, fertp=0.0, nplt=0.0, pplnt=0.0)
    fired = {f.rule_ref for f in _findings(project)}
    assert not fired & {"nb.n_uptake", "nb.p_uptake", "ls.n_total"}
    assert "nb.denitrification" not in fired  # denit is not zero, and no ratio without fertn


def test_a_zero_total_leaves_the_solubility_ratio_unreported(
    clean_setup_project: TxtInOutProject,
) -> None:
    project = _project(clean_setup_project, surqsolp=0.0, sedorgp=0.0)
    fired = {f.rule_ref for f in _findings(project)}
    assert "ls.p_solubility" not in fired
    assert "ls.solp_surq" in fired  # 0 kg/ha is still "may be low"


def test_a_missing_column_is_one_info_skip(clean_setup_project: TxtInOutProject) -> None:
    project = _project(clean_setup_project)
    pw = project.outputs.basin_pw_aa
    assert pw is not None
    outputs = project.outputs.model_copy(update={"basin_pw_aa": pw.drop(columns=["yield"])})
    skipped = [
        f
        for f in _findings(project.model_copy(update={"outputs": outputs}))
        if f.rule_ref == "pw.yield"
    ]
    assert [f.severity for f in skipped] == ["info"]
    assert "'yield'" in skipped[0].message
