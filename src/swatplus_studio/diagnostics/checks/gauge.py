"""Evaluation-stage checks against observed streamflow at gauges.

They run only when observed data is attached to the project
(:meth:`TxtInOutProject.with_observed`; rules ``require`` ``observed``).
For each gauge and time step (daily, monthly) with a common window,
:func:`swatplus_studio.observed.project_gauge_fits` pairs the simulated
flow of the gauge's channel (``flo_out``, or ``flo_in`` or their mean
for a gauge at the start or in the middle of its channel) with the
observed flow and scores
NSE, KGE, PBIAS and R2, rated by Moriasi et al. (2015) Table 9.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from swatplus_studio.diagnostics.registry import CheckResult, register_check

if TYPE_CHECKING:
    from swatplus_studio.metrics import MetricName
    from swatplus_studio.observed import GaugeFit, Timestep
    from swatplus_studio.parser.txtinout import TxtInOutProject

_STEPS: tuple[Timestep, ...] = ("daily", "monthly")


@register_check("gauge_streamflow_fit")
def check_gauge_streamflow_fit(project: TxtInOutProject) -> list[CheckResult]:
    """One result per gauge and time step that could be scored.

    A gauge with an "unsatisfactory" NSE, PBIAS or R2 is a warning,
    otherwise the rule's ``info``. A gauge whose channel id does not
    resolve in ``chandeg.con`` is a warning, reported once; a time step
    without a ``channel_sdmorph`` output is one ``info`` result.
    """
    # Deferred: swatplus_studio.observed imports the parser, which imports diagnostics.
    from swatplus_studio.observed import project_gauge_fits

    results: list[CheckResult] = []
    for step in _STEPS:
        report = project_gauge_fits(project, project.observed, timestep=step)
        if step == _STEPS[0]:
            results.extend(
                CheckResult(
                    location=f"gauge {problem.gauge_code}",
                    evidence={"summary": problem.message, "gauge": problem.gauge_code},
                    severity="warning",
                )
                for problem in report.problems
            )
        if report.simulated_source is None:
            results.append(
                CheckResult(
                    location="outputs",
                    evidence={
                        "summary": (
                            f"No channel_sdmorph output for the {step} step, so the {step} "
                            "observed flow cannot be compared; the print.prt channel_sd "
                            f"{step} flag writes it."
                        )
                    },
                )
            )
            continue
        results.extend(
            _fit_result(fit, report.simulated_source) for fit in report.gauges if fit.note is None
        )
    return results


def _fit_result(fit: GaugeFit, source: str) -> CheckResult:
    values = {m.metric: m.value for m in fit.metrics}
    weak = [m.metric for m in fit.metrics if m.rating == "unsatisfactory"]

    def shown(name: MetricName) -> str:
        value = values.get(name)
        return "n/a" if value is None else f"{value:.2f}"

    assert fit.window is not None  # scored fits always have a window
    start, end = fit.window
    verdict = (
        f"Unsatisfactory by Moriasi et al. (2015): {', '.join(weak)}."
        if weak
        else "No rated metric is unsatisfactory by Moriasi et al. (2015)."
    )
    summary = (
        f"Gauge {fit.code} ({fit.channel}), {fit.timestep}, {start} to {end}, "
        f"{fit.n_pairs} steps: NSE {shown('NSE')}, KGE {shown('KGE')}, "
        f"PBIAS {shown('PBIAS')} %, R2 {shown('R2')}. {verdict}"
    )
    evidence: dict[str, Any] = {
        "summary": summary,
        "gauge": fit.code,
        "channel": fit.channel,
        "timestep": fit.timestep,
        "window": [start.isoformat(), end.isoformat()],
        "n_pairs": fit.n_pairs,
        "n_dropped": fit.n_dropped,
        "simulated_source": source,
        "metrics": {m.metric: {"value": m.value, "rating": m.rating} for m in fit.metrics},
    }
    return CheckResult(
        location=f"gauge {fit.code}",
        evidence=evidence,
        severity="warning" if weak else None,
    )
