"""Tests for ``setup.hru.few_per_subbasin``.

The HRU-to-subbasin mapping comes from the routing units and the basin
graph; the tests set it directly so each case is explicit.
"""

from __future__ import annotations

from pathlib import Path

import pytest

import swatplus_studio.metrics.balance as balance
from swatplus_studio.diagnostics import DiagnosticEngine, Finding
from swatplus_studio.parser.txtinout import TxtInOutProject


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


def test_no_subbasins_to_count_is_silent(
    project: TxtInOutProject, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(balance, "hru_subbasins", lambda project: {})
    assert _findings(project, "setup.hru.few_per_subbasin") == []
