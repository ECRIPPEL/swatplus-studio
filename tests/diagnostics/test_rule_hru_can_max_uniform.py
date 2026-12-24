"""Tests for rule ``hru.can_max_uniform``.

The minimal fixture has two HRUs: ``hru00001`` (``hyd00001``, can_max
1.0, ``frse_lum`` -> ``frse_comm``) and ``hru00002`` (``hyd00002``,
can_max 2.0, ``corn_lum`` -> ``rotation_comm`` in the clean fixture), so it starts heterogeneous.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from swatplus_studio.diagnostics import INTERNAL_ERROR_KEY, DiagnosticEngine, Finding
from swatplus_studio.parser.txtinout import TxtInOutProject

_RULE = "hru.can_max_uniform"
_URU = Path(__file__).parent.parent / "fixtures" / "txtinout_uru_min"


def _engine() -> DiagnosticEngine:
    return DiagnosticEngine.from_builtin_rules()


def _findings(project: TxtInOutProject) -> list[Finding]:
    return [f for f in _engine().run(project, stage="setup") if f.rule_ref == _RULE]


def _with_uniform_can_max(project: TxtInOutProject, value: float = 1.0) -> TxtInOutProject:
    rows = tuple(r.model_copy(update={"can_max": value}) for r in project.hydrology_hyd.rows)
    hyd = project.hydrology_hyd.model_copy(update={"rows": rows})
    return project.model_copy(update={"hydrology_hyd": hyd})


def test_rule_loads_in_setup_and_calibration_stages() -> None:
    rule = next(r for r in _engine().rules if r.id == _RULE)
    # It also runs in a calibration review: no parameter change repairs it.
    assert rule.stage == ("setup", "calibration")
    assert rule.severity == "warning"
    assert set(rule.requires) == {"hru_data", "hydrology_hyd", "landuse_lum"}


def test_heterogeneous_can_max_is_silent(clean_setup_project: TxtInOutProject) -> None:
    assert _findings(clean_setup_project) == []


def test_uniform_can_max_across_communities_warns(
    clean_setup_project: TxtInOutProject,
) -> None:
    findings = _findings(_with_uniform_can_max(clean_setup_project))
    assert len(findings) == 1
    f = findings[0]
    assert f.id == f"{_RULE}#1"
    assert f.severity == "warning"
    assert f.location == "hydrology.hyd"
    assert f.evidence == {
        "can_max": 1.0,
        "hru_count": 2,
        "community_count": 2,
        # largest first, by HRU area in hru.con (9699.5 and 8539.8 ha)
        "largest_communities": (("rotation_comm", 53.2), ("frse_comm", 46.8)),
        "communities": "rotation_comm 53%, frse_comm 47%",
    }
    assert f.message.startswith(
        "All 2 HRUs share can_max = 1.00 mm in hydrology.hyd, "
        "although they belong to 2 plant communities"
    )
    # Explains the ET consequence, the calibration trap and the fix ...
    assert "underestimates forest ET" in f.message
    assert "neither absval nor pctchg" in f.message
    assert "before calibrating" in f.message
    # ... and claims no cause: stock and remapped codes alike can share one value.
    assert "cause" not in f.message


def test_uniform_zero_can_max_also_warns(clean_setup_project: TxtInOutProject) -> None:
    findings = _findings(_with_uniform_can_max(clean_setup_project, value=0.0))
    assert len(findings) == 1
    assert "can_max = 0.00 mm" in findings[0].message


def test_uniform_can_max_with_one_community_is_silent(
    clean_setup_project: TxtInOutProject,
) -> None:
    project = _with_uniform_can_max(clean_setup_project)
    rows = tuple(r.model_copy(update={"lu_mgt": "frse_lum"}) for r in project.hru_data.rows)
    hru_data = project.hru_data.model_copy(update={"rows": rows})
    assert _findings(project.model_copy(update={"hru_data": hru_data})) == []


def test_hru_without_community_adds_no_community(clean_setup_project: TxtInOutProject) -> None:
    # corn_lum loses its plant community: one community left, so silent.
    project = _with_uniform_can_max(clean_setup_project)
    lum_rows = tuple(
        r.model_copy(update={"plnt_com": None}) if r.name == "corn_lum" else r
        for r in project.landuse_lum.rows
    )
    landuse = project.landuse_lum.model_copy(update={"rows": lum_rows})
    assert _findings(project.model_copy(update={"landuse_lum": landuse})) == []


def test_hru_with_unresolved_hydro_is_ignored(clean_setup_project: TxtInOutProject) -> None:
    # hru00002 points at a missing hydrology row (hru.fk_consistency's job);
    # the one remaining HRU cannot span two communities.
    project = _with_uniform_can_max(clean_setup_project)
    rows = project.hru_data.rows
    hru_data = project.hru_data.model_copy(
        update={"rows": (rows[0], rows[1].model_copy(update={"hydro": "missing_hyd"}))}
    )
    assert _findings(project.model_copy(update={"hru_data": hru_data})) == []


def test_skipped_when_hydrology_hyd_absent(clean_setup_project: TxtInOutProject) -> None:
    # `requires: [..., hydrology_hyd, ...]` gates the rule: no finding,
    # not even an internal-error one.
    project = _with_uniform_can_max(clean_setup_project).model_copy(update={"hydrology_hyd": None})
    assert _findings(project) == []


@pytest.mark.skipif(not _URU.is_dir(), reason="private URU fixture not available")
def test_smoke_uru_new_rules() -> None:
    """Run the rules added with the Editor port on the private URU copy.

    Reports what fires (``pytest -s`` shows it) without pinning counts.
    Only the new rules run: the full setup stage is slow on 12k HRUs.
    """
    new_rules = {_RULE, "wb.precip_range", "wb.surq_ratio", "wb.gw_ratio", "wb.latq_vs_gw"}
    new_rules |= {"wb.et_precip_ratio", "wb.water_yield_ratio", "wb.surq_vs_cn"}
    engine = DiagnosticEngine(tuple(r for r in _engine().rules if r.id in new_rules))
    project = TxtInOutProject.read(_URU)
    findings = [
        *engine.run(project, stage="setup"),
        *engine.run(project, stage="evaluation"),
    ]
    assert not any(f.evidence.get(INTERNAL_ERROR_KEY) for f in findings)
    print(f"\nURU smoke: {len(findings)} finding(s) from the new rules")
    for f in findings:
        print(f"  {f.id} [{f.severity}] {f.message[:120]}")
