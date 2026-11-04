"""Post-run ``psrc.*`` checks: the SWAT+ Editor check, Point sources section.

A port of ``get_psrc()`` in the Editor's ``src/api/actions/get_swatplus_check.py``
(swatplus-editor commit ``c234440344e4bf2072bccb536a666d7cc111584b``,
the commit the ``wb.*`` rules port). The load leaving the basin is the
channel of ``channel_sd_aa`` with the largest ``flo_out``: its flow
(``flo_out / 365``, as the Editor scales it), sediment (``sed_out``),
nitrogen (``orgn_out + no3_out + nh3_out + no2_out``) and phosphorus
(``sedp_out + solp_out``). The inlet and point-source load is the sum of
``recall_aa`` (``flo / 365``, ``sed``, ``orgn + no3 + nh3 + no2``,
``sedp + solp``), zero when the run wrote no recall object. Each share is
the inlet load over the inlet load plus the basin load, in percent.

The warning texts and thresholds are the Editor's, verbatim, followed by
the numbers. In that commit ``get_psrc`` builds this list of warnings
without adding it to the section it returns; the checks are ported as
written. "Inlets/point source not present" is reported at info severity,
since it describes the project rather than a problem.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from swatplus_ai.diagnostics.registry import CheckResult, register_check

if TYPE_CHECKING:
    from swatplus_ai.parser.txtinout import TxtInOutProject

_KINDS = ("flow", "sediment", "nitrogen", "phosphorus")
_SHARE_LIMITS = {"flow": 30.0, "phosphorus": 55.0, "nitrogen": 20.0, "sediment": 30.0}
_SHARE_TEXTS = {
    "flow": "Inlets/point sources contribute more than 30% of the total streamflow",
    "phosphorus": "Inlets/point sources contribute more than 55% of the total phosphorus",
    "nitrogen": "Inlets/point sources contribute more than 20% of the total nitrogen",
    "sediment": "Inlets/point sources contribute more than 30% of the total sediment",
}
_NP_HIGH, _NP_LOW = 8.8, 2.8


@dataclass(frozen=True)
class Loads:
    """The basin (outlet channel) load and the inlet / point-source load, Editor units."""

    outlet: str | None
    basin: dict[str, float]
    inlets: dict[str, float]

    def share(self, kind: str) -> float:
        basin, inlet = self.basin[kind], self.inlets[kind]
        return 0.0 if basin == 0 else inlet / (inlet + basin) * 100


def _total(row: Any, columns: tuple[str, ...]) -> float:
    return float(sum(float(row[c]) for c in columns if c in row and row[c] == row[c]))


def point_source_loads(project: TxtInOutProject) -> Loads:
    """The loads the Editor's point-source section compares (also used by ``instream.*``)."""
    basin = dict.fromkeys(_KINDS, 0.0)
    outlet = None
    cha = project.outputs.channel_sd_aa
    if cha is not None and not cha.empty and "flo_out" in cha.columns:
        row = cha.loc[cha["flo_out"].idxmax()]
        outlet = str(row["name"]) if "name" in cha.columns else None
        basin = {
            "flow": float(row["flo_out"]) / 365,
            "sediment": _total(row, ("sed_out",)),
            "nitrogen": _total(row, ("orgn_out", "no3_out", "nh3_out", "no2_out")),
            "phosphorus": _total(row, ("sedp_out", "solp_out")),
        }
    inlets = dict.fromkeys(_KINDS, 0.0)
    rec = project.outputs.recall_aa
    if rec is not None and not rec.empty:
        sums = rec.sum(numeric_only=True)
        inlets = {
            "flow": float(sums.get("flo", 0.0)) / 365,
            "sediment": _total(sums, ("sed",)),
            "nitrogen": _total(sums, ("orgn", "no3", "nh3", "no2")),
            "phosphorus": _total(sums, ("sedp", "solp")),
        }
    return Loads(outlet=outlet, basin=basin, inlets=inlets)


def _numbers(loads: Loads) -> str:
    inlets = ", ".join(f"{k} {loads.inlets[k]:.4g}" for k in _KINDS)
    basin = ", ".join(f"{k} {loads.basin[k]:.4g}" for k in _KINDS)
    where = f" at {loads.outlet}" if loads.outlet else ""
    return f"inlets and point sources: {inlets}; basin outflow{where}: {basin}"


def _result(text: str, detail: str, **evidence: Any) -> CheckResult:
    return CheckResult(
        location="recall_aa.txt",
        evidence={"reason": f"{text} ({detail})", "editor_message": text, **evidence},
    )


@register_check("psrc_share")
def psrc_share(project: TxtInOutProject) -> list[CheckResult]:
    """Editor: inlets and point sources above 30 % of flow, 55 % of P, 20 % of N or 30 % of sediment."""
    loads = point_source_loads(project)
    results = []
    for kind in ("flow", "phosphorus", "nitrogen", "sediment"):
        share = loads.share(kind)
        if share > _SHARE_LIMITS[kind]:
            results.append(
                _result(
                    _SHARE_TEXTS[kind],
                    f"{kind} share {share:.1f} %; {_numbers(loads)}",
                    kind=kind,
                    share=round(share, 2),
                )
            )
    return results


@register_check("psrc_load_without_flow")
def psrc_load_without_flow(project: TxtInOutProject) -> list[CheckResult]:
    """Editor: inlets and point sources that bring sediment, phosphorus or nitrogen but no flow."""
    loads = point_source_loads(project)
    if loads.inlets["flow"] != 0:
        return []
    return [
        _result(
            f"Inlets/point sources contribute {kind} but not flow, error likely",
            _numbers(loads),
            kind=kind,
        )
        for kind in ("sediment", "phosphorus", "nitrogen")
        if loads.inlets[kind] > 0
    ]


@register_check("psrc_flow_without_load")
def psrc_flow_without_load(project: TxtInOutProject) -> list[CheckResult]:
    """Editor: inlets and point sources that bring flow but no sediment, phosphorus or nitrogen."""
    loads = point_source_loads(project)
    if loads.inlets["flow"] <= 0:
        return []
    return [
        _result(f"Inlets/point sources contribute flow, but not {kind}", _numbers(loads), kind=kind)
        for kind in ("sediment", "phosphorus", "nitrogen")
        if loads.inlets[kind] == 0
    ]


@register_check("psrc_not_present")
def psrc_not_present(project: TxtInOutProject) -> CheckResult | None:
    """Editor: no inlet or point source load at all (reported at info severity)."""
    loads = point_source_loads(project)
    if any(loads.inlets[k] != 0 for k in _KINDS):
        return None
    rec = project.outputs.recall_aa
    detail = (
        "recall_aa.txt lists no recall object"
        if rec is not None
        else "the run wrote no recall_aa.txt"
    )
    return CheckResult(
        location="recall_aa.txt",
        severity="info",
        evidence={
            "reason": f"Inlets/point source not present ({detail})",
            "editor_message": "Inlets/point source not present",
        },
    )


@register_check("psrc_np_ratio")
def psrc_np_ratio(project: TxtInOutProject) -> CheckResult | None:
    """Editor: the inlet and point-source N:P ratio above 8.8 or below 2.8."""
    loads = point_source_loads(project)
    p, n = loads.inlets["phosphorus"], loads.inlets["nitrogen"]
    if p <= 0:
        return None
    ratio = n / p
    if ratio > _NP_HIGH:
        text, limit = "Inlets/point sources N:P ratio greater than 8.8", f"above {_NP_HIGH:g}"
    elif ratio < _NP_LOW:
        text, limit = "Inlets/point sources N:P ratio less than 2.8", f"below {_NP_LOW:g}"
    else:
        return None
    return _result(text, f"N:P = {ratio:.2f}, {limit}; N {n:.4g}, P {p:.4g}", ratio=round(ratio, 4))
