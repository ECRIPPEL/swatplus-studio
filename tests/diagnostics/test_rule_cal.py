"""Tests for the calibration-stage rules (``cal.*``) on a calibration folder."""

from __future__ import annotations

import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

import pandas as pd
import pytest

from swatplus_studio.calibration.results import read_calibration, read_stored_config
from swatplus_studio.diagnostics import DiagnosticEngine, Finding
from swatplus_studio.parser.txtinout import TxtInOutProject


def _findings(root: Path, *, now: float | None = None) -> dict[str, list[Finding]]:
    config = read_stored_config(root)
    project = TxtInOutProject.read(Path(config.project))
    project = project.with_calibration(read_calibration(config, root, now=now))
    by_rule: dict[str, list[Finding]] = {}
    for finding in DiagnosticEngine.from_builtin_rules().run(project, stage="calibration"):
        by_rule.setdefault(finding.rule_ref, []).append(finding)
    return by_rule


@pytest.fixture
def copy(finished_calibration: tuple[Path, Path], tmp_path: Path) -> Path:
    root = finished_calibration[1]
    return Path(shutil.copytree(root, tmp_path / root.name))


def test_a_finished_calibration_reports_each_step(finished_calibration: tuple[Path, Path]) -> None:
    root = finished_calibration[1]
    found = _findings(root)
    assert {"cal.plan", "cal.morris_classes", "cal.acceptance", "cal.narrowing"} <= set(found)
    assert "cal.step_progress" not in found and "cal.failed_runs" not in found
    assert all(
        f.severity == "info" for rule, fs in found.items() if rule.startswith("cal.") for f in fs
    )

    plan = found["cal.plan"][0].message
    assert plan.startswith("Calibration test: 2 iterations, LHS sampling from seed 123")
    assert "iteration2 (monthly): reuses the Morris classes of iteration1, 10 runs" in plan
    assert "observed ET per landscape unit (LSU) is scored" in plan
    assert "NSE >= -10" in plan and "Validation: the last iteration's accepted sets" in plan

    classes = pd.read_csv(root / "iteration1" / "morris" / "classes.csv")
    morris = found["cal.morris_classes"][0].message
    for row in classes.itertuples():
        assert f"{row.parameter} (mu* {row.mu_star:.4g}" in morris

    scores = pd.read_csv(root / "iteration1" / "runs" / "scores.csv")
    first = found["cal.acceptance"][0]
    assert first.location == "iteration1/runs"
    accepted = int(scores["accepted"].sum())
    assert f"{accepted} of {len(scores)} runs accepted" in first.message
    missed_rc = int(scores["failed"].fillna("").str.split().apply(lambda f: "rc" in f).sum())
    assert f"e_RC {missed_rc} (" in first.message
    assert f"lowest E_agg, {scores.loc[scores['accepted'], 'e_agg'].min():.3f}" in first.message

    ranges = pd.read_csv(root / "iteration1" / "runs" / "ranges.csv").set_index("parameter")
    narrowing = found["cal.narrowing"][0].message
    for key in ("cn2", "esco"):
        new = ranges.loc[key]
        assert f"narrowed to {new['new_min']:.4g} to {new['new_max']:.4g}" in narrowing
    assert "(classes of iteration1)" in found["cal.narrowing"][1].message

    validation = found["cal.validation"][0].message
    kept = int(pd.read_csv(root / "validation" / "runs" / "scores.csv")["accepted"].sum())
    assert f"{kept} of " in validation and "accepted sets of iteration2" in validation


def test_a_step_without_scores_is_running_then_stopped(copy: Path) -> None:
    (copy / "iteration2" / "runs" / "scores.csv").unlink()
    shutil.rmtree(copy / "validation")
    saved = (copy / "iteration2" / "runs" / "runs.sqlite").stat().st_mtime

    running = _findings(copy, now=saved + 60)["cal.step_progress"]
    assert [(f.severity, f.location) for f in running] == [("info", "iteration2/runs")]
    assert "is running: 10 of 10 runs done" in running[0].message

    stopped = _findings(copy, now=saved + 20 * 60)["cal.step_progress"]
    assert stopped[0].severity == "warning"
    assert "stopped" in stopped[0].message and "resumes it" in stopped[0].message


def test_failed_runs_are_a_warning_with_their_message(copy: Path) -> None:
    with closing(sqlite3.connect(copy / "iteration1" / "runs" / "runs.sqlite")) as con, con:
        con.execute(
            "UPDATE runs SET status = 'failed', message = 'SWAT+ exited with code 157' "
            "WHERE run_id IN (1, 2)"
        )
    failed = _findings(copy)["cal.failed_runs"]
    assert [(f.severity, f.location) for f in failed] == [("warning", "iteration1/runs")]
    assert "2 runs failed and 0 timed out, of 20" in failed[0].message
    assert '"SWAT+ exited with code 157" (2)' in failed[0].message


def test_a_validation_that_keeps_no_set_is_a_warning(copy: Path) -> None:
    path = copy / "validation" / "runs" / "scores.csv"
    pd.read_csv(path).assign(accepted=False).to_csv(path, index=False)
    validation = _findings(copy)["cal.validation"][0]
    assert validation.severity == "warning"
    assert "0 of " in validation.message


def test_without_a_calibration_the_rules_are_skipped() -> None:
    from tests.calibration.project import FIXTURE

    findings = DiagnosticEngine.from_builtin_rules().run(
        TxtInOutProject.read(FIXTURE), stage="calibration"
    )
    assert not [f for f in findings if f.rule_ref.startswith("cal.")]


def test_with_calibration_rejects_other_objects() -> None:
    from tests.calibration.project import FIXTURE

    with pytest.raises(TypeError, match="CalibrationRecord"):
        TxtInOutProject.read(FIXTURE).with_calibration("a folder")  # type: ignore[arg-type]
