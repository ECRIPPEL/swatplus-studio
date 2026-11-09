"""Tests for ``setup.hru.few_per_subbasin`` and ``setup.hru.subbasins_with_few_hrus``.

The HRU-to-subbasin mapping comes from the routing units and the basin
graph; the tests set it directly so each case is explicit.
"""

from __future__ import annotations

from pathlib import Path

import pytest

import swatplus_ai.metrics.balance as balance
from swatplus_ai.diagnostics import DiagnosticEngine, Finding
from swatplus_ai.parser.txtinout import TxtInOutProject


def _findings(project: TxtInOutProject, rule: str) -> list[Finding]:
    engine = DiagnosticEngine.from_builtin_rules()
    return [f for f in engine.run(project, stage="setup") if f.rule_ref == rule]


@pytest.fixture
def project(clean_setup_project: TxtInOutProject, minimal_project: Path) -> TxtInOutProject:
    """The clean project with its routing units (the clean fixture drops them)."""
    routing = TxtInOutProject.read(minimal_project).rout_unit_def
    return clean_setup_project.model_copy(update={"rout_unit_def": routing})


def _map(monkeypatch: pytest.MonkeyPatch, hrus_by_subbasin: dict[int, int]) -> None:
    mapping: dict[int, int] = {}
    hru = 1
    for sub, n in hrus_by_subbasin.items():
        for _ in range(n):
            mapping[hru] = sub
            hru += 1
    monkeypatch.setattr(balance, "hru_subbasins", lambda project: mapping)


def test_few_hrus_per_subbasin_on_average(
    project: TxtInOutProject, monkeypatch: pytest.MonkeyPatch
) -> None:
    _map(monkeypatch, {1: 3, 2: 4, 3: 5})
    (f,) = _findings(project, "setup.hru.few_per_subbasin")
    assert f.severity == "warning"
    assert f.evidence["mean"] == 4.0
    assert f.evidence["hrus"] == 12 and f.evidence["subbasins"] == 3
    assert "4.0 HRUs on average" in f.message


def test_enough_hrus_per_subbasin_is_silent(
    project: TxtInOutProject, monkeypatch: pytest.MonkeyPatch
) -> None:
    _map(monkeypatch, {1: 20, 2: 25})
    assert _findings(project, "setup.hru.few_per_subbasin") == []
    assert _findings(project, "setup.hru.subbasins_with_few_hrus") == []


def test_subbasins_with_one_or_two_hrus_are_named(
    project: TxtInOutProject, monkeypatch: pytest.MonkeyPatch
) -> None:
    _map(monkeypatch, {1: 30, 7: 1, 9: 2, 12: 3})
    (f,) = _findings(project, "setup.hru.subbasins_with_few_hrus")
    assert f.evidence["count"] == 2
    assert f.evidence["subbasins"] == "7 (1 HRU), 9 (2 HRUs)"
    assert "2 of the 4 subbasins have 2 HRUs or fewer" in f.message


def test_no_subbasins_to_count_is_silent(
    project: TxtInOutProject, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(balance, "hru_subbasins", lambda project: {})
    assert _findings(project, "setup.hru.few_per_subbasin") == []
    assert _findings(project, "setup.hru.subbasins_with_few_hrus") == []
