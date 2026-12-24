"""Calibration-stage checks: what a calibration folder holds, step by step.

They run only when a calibration is attached to the project
(:meth:`TxtInOutProject.with_calibration`; rules ``require``
``calibration``) and report facts read from the folder, with no
thresholds of their own: the plan, the steps still running or stopped,
failed runs, the Morris classes, why runs were rejected, how the ranges
narrowed, and the validation. A warning marks only what needs action
(failed runs, a stopped step, a validation that kept no set).
"""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING, Any

from swatplus_studio.diagnostics.registry import CheckResult, register_check

if TYPE_CHECKING:
    import pandas as pd

    from swatplus_studio.calibration.config import IterationConfig
    from swatplus_studio.calibration.results import CalibrationRecord, IterationRecord, StepRecord
    from swatplus_studio.parser.txtinout import TxtInOutProject

# The criteria a run can miss, as scores.csv names them, and how to print them.
_CRITERIA = {"rc": "e_RC", "bfi": "e_BFI", "et": "e_ET", "nse": "NSE", "kge": "KGE"}
_MESSAGE_CHARS = 160


def _record(project: TxtInOutProject) -> CalibrationRecord:
    record: CalibrationRecord = project.calibration
    return record


def _steps(record: CalibrationRecord) -> list[StepRecord]:
    steps: list[StepRecord] = []
    for it in record.iterations:
        if it.morris is not None:
            steps.append(it.morris)
        steps.append(it.runs)
    if record.validation is not None:
        steps.append(record.validation)
    return steps


def _pct(value: float) -> str:
    return f"{value * 100:.1f} %"


def _num(value: float) -> str:
    return f"{value:.4g}"


def _limits(config: IterationConfig, *, et: bool) -> str:
    parts = [f"e_RC <= {config.rc_tolerance_pct:g} %"]
    parts.append(f"e_BFI <= {config.bfi_tolerance_pct:g} %")
    if et:
        parts.append(f"e_ET <= {config.et_tolerance_pct:g} %")
    if config.nse_min is not None:
        parts.append(f"NSE >= {config.nse_min:g}")
    if config.kge_min is not None:
        parts.append(f"KGE >= {config.kge_min:g}")
    return ", ".join(parts)


@register_check("cal_plan")
def check_cal_plan(project: TxtInOutProject) -> list[CheckResult]:
    """One result: the configuration, iteration by iteration, and where the calibration stands."""
    record = _record(project)
    config = record.config
    et = config.observed.et is not None
    window = config.window
    span = f"{window.start or 'the first printed day'} to {window.end or 'the last printed day'}"
    gauges = config.gauges
    lines = [
        f"{len(config.iterations)} iteration{'s' if len(config.iterations) > 1 else ''}, "
        f"{config.sampling.upper()} sampling from seed "
        f"{config.seed}, evaluation window {span}. Gauges (channel numbers): runoff coefficient "
        f"{list(gauges.rc)}, NSE and KGE {list(gauges.fit_gauges)}, BFI {list(gauges.bfi)}; "
        + (
            "observed ET per landscape unit (LSU) is scored."
            if et
            else "no observed ET, so e_ET is not scored."
        )
    ]
    for it in record.iterations:
        c = it.config
        screen = (
            f"Morris {c.morris.trajectories} trajectories (delta {c.morris.delta:g})"
            if c.morris is not None
            else f"reuses the Morris classes of {it.screened_by}"
        )
        changes = []
        if c.add_parameters:
            changes.append(f"adds {', '.join(r.key for r in c.add_parameters)}")
        if c.drop:
            changes.append(f"drops {', '.join(c.drop)}")
        if c.auto_drop_threshold is not None:
            changes.append(f"auto-drops parameters with mu* <= {c.auto_drop_threshold:g}")
        status = it.runs.status if it.morris is None else f"{it.morris.status} / {it.runs.status}"
        lines.append(
            f"{c.name} ({c.step}): {screen}, {c.runs} runs, accepted when {_limits(c, et=et)}"
            + (f"; {'; '.join(changes)}" if changes else "")
            + f"; {len(it.tested)} parameters; status {status}."
        )
    if config.validation is not None and record.validation is not None:
        v = config.validation
        lines.append(
            f"Validation: the last iteration's accepted sets over {v.first_year}-{v.last_year} "
            f"({v.warmup_years} warm-up years); status {record.validation.status}."
        )
    return [
        CheckResult(
            location=record.root.name,
            evidence={"name": config.name, "summary": " ".join(lines)},
        )
    ]


@register_check("cal_step_progress")
def check_cal_step_progress(project: TxtInOutProject) -> list[CheckResult]:
    """One result per step that started and has not finished: running (info) or stopped (warning)."""
    results = []
    for step in _steps(_record(project)):
        if step.status not in ("running", "stopped") or step.counts is None:
            continue
        counts = step.counts
        done = counts.ok + counts.failed + counts.timeout
        mean = (
            ""
            if counts.mean_seconds is None
            else f", {counts.mean_seconds / 60:.1f} min per run on average"
        )
        if step.status == "running":
            summary = f"{step.name} is running: {done} of {counts.total} runs done{mean}."
        else:
            summary = (
                f"{step.name} stopped: {done} of {counts.total} runs done{mean}, and no run was "
                "saved for a while. Running calibrate again with the same YAML resumes it."
            )
        results.append(
            CheckResult(
                location=step.name,
                evidence={"summary": summary},
                severity="warning" if step.status == "stopped" else None,
            )
        )
    return results


@register_check("cal_failed_runs")
def check_cal_failed_runs(project: TxtInOutProject) -> list[CheckResult]:
    """One result per step with failed or timed-out runs, with their most common messages."""
    from swatplus_studio.runner.report import failures

    results = []
    for step in _steps(_record(project)):
        counts = step.counts
        if counts is None or counts.failed + counts.timeout == 0:
            continue
        messages = Counter(
            str(m).strip()[:_MESSAGE_CHARS] for m in failures(step.folder)["message"].fillna("")
        )
        common = "; ".join(f'"{m}" ({n})' for m, n in messages.most_common(2) if m)
        results.append(
            CheckResult(
                location=step.name,
                evidence={
                    "step": step.name,
                    "failed": counts.failed,
                    "timeout": counts.timeout,
                    "total": counts.total,
                    "messages": f" Most common messages: {common}." if common else "",
                },
            )
        )
    return results


@register_check("cal_morris_classes")
def check_cal_morris_classes(project: TxtInOutProject) -> list[CheckResult]:
    """One result per finished Morris screening: the parameters by class, with mu* and sigma."""
    results = []
    for it in _record(project).iterations:
        if it.morris is None or it.classes is None:
            continue
        table = it.classes.sort_values("mu_star", ascending=False)
        groups = []
        for group, rows in table.groupby("group", sort=False):
            members = ", ".join(
                f"{r.parameter} (mu* {_num(r.mu_star)}, sigma {_num(r.sigma)})"
                for r in rows.itertuples()
            )
            groups.append(f"{group}: {members}")
        dropped = (
            f" Left out of the runs by auto-drop: {', '.join(it.auto_dropped)}."
            if it.auto_dropped
            else ""
        )
        counts = it.morris.counts
        runs = "" if counts is None else f" from {counts.ok} of {counts.total} runs"
        results.append(
            CheckResult(
                location=it.morris.name,
                evidence={
                    "summary": (
                        f"{it.config.name} ({it.config.step}) Morris screening on the aggregate "
                        f"error E_agg{runs}. " + "; ".join(groups) + "." + dropped
                    )
                },
            )
        )
    return results


def _rejections(scores: pd.DataFrame) -> str:
    """How many ok runs missed each criterion, and how many missed only that one."""
    ok = scores[scores["status"] == "ok"]
    missed: Counter[str] = Counter()
    alone: Counter[str] = Counter()
    errors = 0
    for text in ok["failed"].fillna("").astype(str):
        if text.startswith("score:"):
            errors += 1
            continue
        names = [n for n in text.split() if n in _CRITERIA]
        missed.update(names)
        if len(names) == 1:
            alone.update(names)
    if not missed and not errors:
        return "No ok run missed a criterion."
    parts = [
        f"{_CRITERIA[n]} {missed[n]} ({alone[n]} on that criterion alone)"
        for n in _CRITERIA
        if missed[n]
    ]
    text = f"Ok runs that missed each criterion: {', '.join(parts)}." if parts else ""
    if errors:
        text += f" {errors} ok runs could not be scored."
    return text.strip()


def _best(accepted: pd.DataFrame) -> str:
    row = accepted.loc[accepted["e_agg"].idxmin()]
    parts = [
        f"{label} {_pct(row[col])}"
        for col, label in (("e_rc", "e_RC"), ("e_bfi", "e_BFI"), ("e_et", "e_ET"))
        if row[col] == row[col]
    ]
    parts += [
        f"{label} {row[col]:.2f}"
        for col, label in (("nse", "NSE"), ("kge", "KGE"))
        if row[col] == row[col]
    ]
    return f"Best accepted run (lowest E_agg, {row['e_agg']:.3f}): run {int(row['run_id'])}, {', '.join(parts)}."


@register_check("cal_acceptance")
def check_cal_acceptance(project: TxtInOutProject) -> list[CheckResult]:
    """One result per finished calibration step: accepted runs, why the others were rejected, the best run."""
    record = _record(project)
    et = record.config.observed.et is not None
    results = []
    for it in record.iterations:
        scores = it.runs.scores
        if scores is None:
            continue
        accepted = scores[scores["accepted"].astype(bool)]
        ok = int((scores["status"] == "ok").sum())
        summary = (
            f"{it.config.name} ({it.config.step}): {len(accepted)} of {len(scores)} runs accepted "
            f"({_pct(len(accepted) / max(len(scores), 1))}; {ok} ran ok) with "
            f"{_limits(it.config, et=et)}. {_rejections(scores)}"
        )
        if not accepted.empty:
            summary += f" {_best(accepted)}"
        results.append(CheckResult(location=it.runs.name, evidence={"summary": summary}))
    return results


def _narrowing(it: IterationRecord) -> str:
    assert it.ranges is not None
    table = it.ranges.set_index("parameter")
    parts = []
    for r in it.tested:
        if r.key not in table.index:
            continue
        row: Any = table.loc[r.key]
        width = r.max - r.min
        share = (row["new_max"] - row["new_min"]) / width if width else float("nan")
        median_at = (row["median"] - r.min) / width if width else float("nan")
        parts.append(
            f"{r.key} ({r.change}; {row['group']}, Q{row['q_low'] * 100:g}-Q{row['q_high'] * 100:g}): "
            f"tested {_num(r.min)} to {_num(r.max)}; accepted runs {_num(row['post_min'])} to "
            f"{_num(row['post_max'])}, median {_num(row['median'])} (at {median_at * 100:.0f} % of "
            f"the tested range); narrowed to {_num(row['new_min'])} to {_num(row['new_max'])} "
            f"({share * 100:.0f} % of the width)"
        )
    return "; ".join(parts)


@register_check("cal_narrowing")
def check_cal_narrowing(project: TxtInOutProject) -> list[CheckResult]:
    """One result per finished calibration step: each parameter's tested, accepted and narrowed range."""
    results = []
    for it in _record(project).iterations:
        if it.ranges is None:
            continue
        n = int(it.ranges["n_runs"].max()) if "n_runs" in it.ranges else 0
        results.append(
            CheckResult(
                location=it.runs.name,
                evidence={
                    "summary": (
                        f"{it.config.name} ({it.config.step}) ranges narrowed from the {n} accepted "
                        f"runs by Morris class (classes of {it.screened_by}). {_narrowing(it)}."
                    )
                },
            )
        )
    return results


@register_check("cal_validation")
def check_cal_validation(project: TxtInOutProject) -> list[CheckResult]:
    """One result for a finished validation: how many accepted sets stay accepted (warning when none)."""
    record = _record(project)
    period, step = record.config.validation, record.validation
    if period is None or step is None or step.scores is None:
        return []
    scores = step.scores
    kept = int(scores["accepted"].astype(bool).sum())
    ok = int((scores["status"] == "ok").sum())
    last = record.iterations[-1].config
    summary = (
        f"Validation over {period.first_year + period.warmup_years}-{period.last_year} "
        f"(simulated from {period.first_year}): {kept} of {len(scores)} accepted sets of "
        f"{last.name} are still accepted with its limits ({ok} ran ok). {_rejections(scores)}"
    )
    return [
        CheckResult(
            location=step.name,
            evidence={"summary": summary},
            severity="warning" if kept == 0 else None,
        )
    ]
