"""Tests for rule ``setup.mgt_date_order``."""

from __future__ import annotations

from swatplus_studio.diagnostics import DiagnosticEngine, Finding
from swatplus_studio.parser.inputs.management_sch import (
    ManagementSchedule,
    ScheduledOp,
)
from swatplus_studio.parser.txtinout import TxtInOutProject


def _engine() -> DiagnosticEngine:
    return DiagnosticEngine.from_builtin_rules()


def _mgt_findings(project: TxtInOutProject) -> list[Finding]:
    return [
        f for f in _engine().run(project, stage="setup") if f.rule_ref == "setup.mgt_date_order"
    ]


def _with_schedules(
    project: TxtInOutProject, schedules: tuple[ManagementSchedule, ...]
) -> TxtInOutProject:
    new_mgt = project.management_sch.model_copy(update={"schedules": schedules})
    return project.model_copy(update={"management_sch": new_mgt})


def _date_op(op_typ: str, mon: int, day: int) -> ScheduledOp:
    return ScheduledOp(
        op_typ=op_typ,
        mon=mon,
        day=day,
        hu_sch=0.0,
        op_data1=None,
        op_data2=None,
        op_data3=0.0,
    )


def _hu_op(op_typ: str, hu_sch: float) -> ScheduledOp:
    return ScheduledOp(
        op_typ=op_typ,
        mon=0,
        day=0,
        hu_sch=hu_sch,
        op_data1=None,
        op_data2=None,
        op_data3=0.0,
    )


def _schedule(name: str, ops: tuple[ScheduledOp, ...]) -> ManagementSchedule:
    return ManagementSchedule(name=name, numb_ops=len(ops), numb_auto=0, ops=ops, autos=())


def test_mgt_date_order_clean_project(clean_setup_project: TxtInOutProject) -> None:
    # The committed soyb_rot schedule is already monotonic (3/20, 9/30, 10/1).
    assert _mgt_findings(clean_setup_project) == []


def _with_bad(project: TxtInOutProject, *ops: ScheduledOp) -> list[Finding]:
    bad = _schedule("bad", ops)
    return _mgt_findings(
        _with_schedules(project, (*project.management_sch.schedules, bad)),
    )


def test_a_date_earlier_in_the_year_waits_for_the_next_one(
    clean_setup_project: TxtInOutProject,
) -> None:
    (f,) = _with_bad(clean_setup_project, _date_op("plnt", 5, 10), _date_op("hvkl", 3, 1))
    assert (f.severity, f.location) == ("warning", "management.sch:bad")
    assert (f.evidence["op_index"], f.evidence["prior"]) == (2, "#1 plnt (05-10)")
    assert f.evidence["operation"] == "#2 hvkl (03-01)"
    assert "runs it on 03-01 of the following year" in f.message
    assert f.message.startswith("management.sch schedule bad: operation #2 hvkl (03-01) is earlier")


def test_a_skip_starts_a_new_year(clean_setup_project: TxtInOutProject) -> None:
    ops = (_date_op("plnt", 9, 15), _date_op("skip", 0, 0), _date_op("hvkl", 7, 1))
    assert _with_bad(clean_setup_project, *ops) == []


def test_an_operation_without_a_valid_date_stops_the_schedule(
    clean_setup_project: TxtInOutProject,
) -> None:
    (f,) = _with_bad(clean_setup_project, _date_op("plnt", 4, 1), _date_op("fert", 6, 31))
    assert "has no valid date (month 6, day 31)" in f.message
    assert "never run either" in f.message


def test_february_29_runs_only_in_leap_years(clean_setup_project: TxtInOutProject) -> None:
    (f,) = _with_bad(clean_setup_project, _date_op("fert", 2, 29))
    assert "only in leap years" in f.message


def test_a_smaller_heat_unit_fraction_runs_right_after(
    clean_setup_project: TxtInOutProject,
) -> None:
    ops = (_hu_op("plnt", 0.15), _hu_op("fert", 0.5), _hu_op("irrm", 0.2))
    (f,) = _with_bad(clean_setup_project, *ops)
    assert (f.evidence["op_index"], f.evidence["prior"]) == (3, "#2 fert (hu 0.5)")
    assert "runs it right after that operation" in f.message


def test_heat_units_restart_after_planting_and_kill(clean_setup_project: TxtInOutProject) -> None:
    # Before planting the fraction is of the year's heat units, after it of the plant's.
    ops = (_hu_op("till", 0.12), _hu_op("plnt", 0.15), _hu_op("fert", 0.1), _hu_op("hvkl", 1.2))
    assert _with_bad(clean_setup_project, *ops) == []
    ops = (_hu_op("hvkl", 1.2), _hu_op("till", 0.9))
    assert _with_bad(clean_setup_project, *ops) == []


def test_date_and_heat_unit_operations_are_compared_apart(
    clean_setup_project: TxtInOutProject,
) -> None:
    ops = (_date_op("plnt", 5, 10), _hu_op("hvkl", 0.2), _date_op("till", 3, 1))
    assert _with_bad(clean_setup_project, *ops) == []
