"""Tests for rule ``setup.object_count_consistency``."""

from __future__ import annotations

from swatplus_studio.diagnostics import DiagnosticEngine, Finding
from swatplus_studio.parser.txtinout import TxtInOutProject

_COUNTS = (
    "hru",
    "lhru",
    "rtu",
    "gwfl",
    "aqu",
    "cha",
    "res",
    "rec",
    "exco",
    "dlr",
    "can",
    "pmp",
    "out",
    "lcha",
    "aqu2d",
    "hrd",
    "wro",
)


def _findings(
    project: TxtInOutProject, rule: str = "setup.object_count_consistency"
) -> list[Finding]:
    engine = DiagnosticEngine.from_builtin_rules()
    return [f for f in engine.run(project, stage="setup") if f.rule_ref == rule]


def _counts(project: TxtInOutProject, *, keep_obj: bool = False, **counts: int) -> TxtInOutProject:
    """Change object.cnt counts; ``obj`` follows their sum unless ``keep_obj``."""
    assert project.object_cnt is not None
    cnt = project.object_cnt.model_copy(update=counts)
    if not keep_obj:
        cnt = cnt.model_copy(update={"obj": sum(getattr(cnt, c) for c in _COUNTS)})
    return project.model_copy(update={"object_cnt": cnt})


def test_clean_project(clean_setup_project: TxtInOutProject) -> None:
    assert _findings(clean_setup_project) == []


def test_a_count_that_differs_from_the_con_file(clean_setup_project: TxtInOutProject) -> None:
    (f,) = _findings(_counts(clean_setup_project, hru=5))
    assert (f.severity, f.location) == ("error", "object.cnt")
    assert {k: f.evidence[k] for k in ("object", "file", "declared", "actual")} == {
        "object": "hru",
        "file": "hru.con",
        "declared": 5,
        "actual": 2,
    }
    assert f.message == "object.cnt declares 5 hru objects but hru.con has 2 rows."


def test_swat_deg_channels_count_in_lcha_not_cha(clean_setup_project: TxtInOutProject) -> None:
    # chandeg.con holds the SWAT-DEG channels, counted in lcha (sp_ob%chandeg).
    (f,) = _findings(_counts(clean_setup_project, lcha=3))
    assert (f.evidence["object"], f.evidence["file"]) == ("lcha", "chandeg.con")
    assert _findings(_counts(clean_setup_project, cha=4)) == []


def test_a_count_of_zero_switches_the_objects_off(clean_setup_project: TxtInOutProject) -> None:
    project = _counts(clean_setup_project, res=0)
    assert _findings(project) == []
    (f,) = _findings(project, "setup.unused_inputs")
    assert f.severity == "info"
    assert "reservoir.con (object.cnt counts 0 res objects, so SWAT+ reads none of its 1 rows" in (
        f.message
    )


def test_obj_must_be_the_sum_of_the_counts(clean_setup_project: TxtInOutProject) -> None:
    assert clean_setup_project.object_cnt is not None
    total = clean_setup_project.object_cnt.obj
    (f,) = _findings(_counts(clean_setup_project, keep_obj=True, obj=total + 4))
    assert (f.evidence["object"], f.evidence["declared"], f.evidence["actual"]) == (
        "obj",
        total + 4,
        total,
    )
    assert "SWAT+ sizes the object arrays with obj" in f.message


def test_gwflow_replaces_the_aquifers(clean_setup_project: TxtInOutProject) -> None:
    project = _counts(clean_setup_project, aqu=7)
    assert [f.evidence["object"] for f in _findings(project)] == ["aqu"]
    codes = project.codes_bsn.model_copy(update={"gwflow": 1})
    assert _findings(project.model_copy(update={"codes_bsn": codes})) == []


def test_a_con_file_not_read_is_skipped(clean_setup_project: TxtInOutProject) -> None:
    project = _counts(clean_setup_project, rtu=9).model_copy(update={"rout_unit_con": None})
    assert _findings(project) == []


def test_several_mismatches(clean_setup_project: TxtInOutProject) -> None:
    findings = _findings(_counts(clean_setup_project, hru=3, aqu=4))
    assert sorted(f.evidence["object"] for f in findings) == ["aqu", "hru"]
