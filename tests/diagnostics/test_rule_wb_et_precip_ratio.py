"""Tests for rule ``wb.et_precip_ratio``.

Since the SWAT+ Editor check port, the rule carries the Editor's
"ET greater than precipitation" warning (threshold ET/P = 1) in place
of the earlier 0.35-0.95 envelope; the other Editor hydrology rules
live in ``test_rule_wb_editor_hydrology.py``.
"""

from __future__ import annotations

import math

import pandas as pd

from swatplus_studio.diagnostics import DiagnosticEngine, Finding
from swatplus_studio.parser.outputs import OutputsNamespace
from swatplus_studio.parser.txtinout import TxtInOutProject

_EDITOR_TEXT = "ET Greater than precipitation; may indicate a problem unless irrigated"


def _engine() -> DiagnosticEngine:
    return DiagnosticEngine.from_builtin_rules()


def _findings(project: TxtInOutProject) -> list[Finding]:
    return [
        f for f in _engine().run(project, stage="evaluation") if f.rule_ref == "wb.et_precip_ratio"
    ]


def _project_with_wb(
    base: TxtInOutProject, precip: float, et: float, name: str = "basin"
) -> TxtInOutProject:
    df = pd.DataFrame([{"precip": precip, "et": et, "name": name}])
    outputs = OutputsNamespace(folder=base.folder, basin_wb_aa=df)
    return base.model_copy(update={"outputs": outputs})


def test_wb_et_precip_ratio_rule_loads_in_evaluation_stage() -> None:
    rule = next(r for r in _engine().rules if r.id == "wb.et_precip_ratio")
    assert rule.stage == ("evaluation",)
    assert rule.references == ("swatplus_editor_check",)


def test_wb_et_precip_ratio_et_below_precip_emits_nothing(
    clean_setup_project: TxtInOutProject,
) -> None:
    project = _project_with_wb(clean_setup_project, precip=1000.0, et=500.0)
    assert _findings(project) == []


def test_wb_et_precip_ratio_old_envelope_no_longer_fires(
    clean_setup_project: TxtInOutProject,
) -> None:
    # 0.2 and 0.98 fell outside the retired 0.35-0.95 envelope; the
    # Editor only flags ET above precipitation.
    for et in (200.0, 980.0, 1000.0):
        project = _project_with_wb(clean_setup_project, precip=1000.0, et=et)
        assert _findings(project) == []


def test_wb_et_precip_ratio_et_above_precip_warns_with_editor_text(
    clean_setup_project: TxtInOutProject,
) -> None:
    project = _project_with_wb(clean_setup_project, precip=1000.0, et=1100.0, name="basin_high")
    findings = _findings(project)
    assert len(findings) == 1
    f = findings[0]
    assert f.severity == "warning"
    assert f.location == "basin_wb_aa.txt:basin_high"
    assert f.message.startswith(_EDITOR_TEXT)
    assert "et = 1100.0 mm > precip = 1000.0 mm" in f.message
    assert f.evidence["editor_message"] == _EDITOR_TEXT
    assert f.evidence["ratio"] == 1.1


def test_wb_et_precip_ratio_zero_precip_warns_without_ratio(
    clean_setup_project: TxtInOutProject,
) -> None:
    # The Editor compares ET with precipitation directly, so zero
    # precipitation with some ET still warns; the ratio is undefined.
    project = _project_with_wb(clean_setup_project, precip=0.0, et=10.0)
    findings = _findings(project)
    assert len(findings) == 1
    assert findings[0].evidence["ratio"] is None
    assert "ET/precip" not in findings[0].message


def test_wb_et_precip_ratio_skipped_when_outputs_unset(
    clean_setup_project: TxtInOutProject,
) -> None:
    # OutputsNamespace with basin_wb_aa=None: the rule's `requires` gate
    # (outputs.basin_wb_aa) skips the check entirely.
    outputs = OutputsNamespace(folder=clean_setup_project.folder, basin_wb_aa=None)
    project = clean_setup_project.model_copy(update={"outputs": outputs})
    assert _findings(project) == []


def test_wb_et_precip_ratio_info_finding_when_columns_missing(
    clean_setup_project: TxtInOutProject,
) -> None:
    # Variable-suffix output: basin_wb_aa.txt parsed but the run didn't emit
    # 'et'. The rule emits one info-severity finding explaining why it went
    # quiet instead of crashing on a KeyError.
    df = pd.DataFrame([{"precip": 1000.0, "name": "basin"}])
    outputs = OutputsNamespace(folder=clean_setup_project.folder, basin_wb_aa=df)
    project = clean_setup_project.model_copy(update={"outputs": outputs})
    findings = _findings(project)
    assert len(findings) == 1
    f = findings[0]
    assert f.severity == "info"
    assert f.location == "basin_wb_aa.txt"
    assert f.evidence["missing_columns"] == ("et",)
    assert "not present in this run" in f.message


def test_wb_et_precip_ratio_info_finding_when_value_is_nan(
    clean_setup_project: TxtInOutProject,
) -> None:
    # The parser maps a canonical column absent from the header to NaN.
    project = _project_with_wb(clean_setup_project, precip=1000.0, et=math.nan)
    findings = _findings(project)
    assert len(findings) == 1
    assert findings[0].severity == "info"
    assert findings[0].evidence["missing_columns"] == ("et",)
