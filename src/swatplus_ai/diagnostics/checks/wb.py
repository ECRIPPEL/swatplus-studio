"""Post-run ``wb.*`` water-balance diagnostic checks.

Evaluation-stage rules: they read the annual-average output files a
SWAT+ run produces, so they are only useful once a simulation has
completed. The engine's ``requires`` gate skips them automatically on
projects that haven't been run yet.

**Port of the SWAT+ Editor check, Hydrology section.** The seven rules
here reproduce ``get_hyd()`` in the Editor's
``src/api/actions/get_swatplus_check.py`` (swatplus-editor commit
``c234440344e4bf2072bccb536a666d7cc111584b``, v3.2.0 development line).
Thresholds and warning texts are copied as they are, so a user who
knows the Editor's "SWAT+ Check" screen reads the same sentence here;
each finding appends the computed numbers in parentheses. The Editor
texts contain no em-dash. Two of them quote a rounder number than the
code compares against: the surface-runoff ratio warns above 0.78 with
the text "(> 0.8)" and below 0.31 with "(< 0.2)". Both are kept as the
Editor has them; the appended detail names the threshold actually used.

The quantities, as the Editor defines them from the basin outputs:

* precipitation ``precip``, ET ``et``, average CN ``cn``, surface runoff
  ``surq_gen`` and lateral flow ``latq`` from ``basin_wb_aa``;
* return flow, the aquifer ``flo`` of ``basin_aqu_aa``;
* total flow = return flow + ``latq`` + ``surq_gen``.

**Return flow without ``basin_aqu_aa``.** swatplus-ai does not parse
``basin_aqu_aa.txt``, so the basin value is rebuilt from
``aquifer_aa.txt`` exactly as ``basin_aquifer_output.f90`` builds it:
each aquifer's ``flo`` times its area (``aqu_prm(iaq)%area_ha``, the
``area`` of the ``iaq``-th row of ``aquifer.con``) divided by
``bsn%area_tot_ha``, which ``basin_read_objs.f90`` reads as the
``tot_area`` column of ``object.cnt``. ``aquifer_aa``'s ``unit`` column
is that ``iaq`` index. On the URU project both give 93.973 mm.

Deviations from the Editor, both limited to cases where its numbers
are undefined:

* the four rules that need return flow are skipped (their ``requires``
  gate) when aquifer outputs are absent, as in gwflow projects; the
  Editor counts return flow as 0 there;
* the surface-runoff ratio is not reported when total flow is 0; the
  Editor's ratio then stays at its default of 0 and reads as "low".

**Overlap with the earlier ET/P rule.** ``wb.et_precip_ratio`` used to
warn outside an ET/P envelope of 0.35-0.95 with no published source.
It now carries the Editor's "ET greater than precipitation" check
under the same id: ET/P above 1 is the Editor's only direct ET test,
and the tails of the old envelope are covered by the water-yield rule
(``wb.water_yield_ratio``), since low ET leaves too much water yield
and ET close to precipitation leaves too little.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pandas as pd

from swatplus_ai.diagnostics.registry import CheckResult, register_check

if TYPE_CHECKING:
    from swatplus_ai.parser.txtinout import TxtInOutProject


# Thresholds from get_hyd() in the Editor's get_swatplus_check.py.
_PRECIP_LOW_MM = 65.0
_PRECIP_HIGH_MM = 3400.0
_SURQ_RATIO_HIGH = 0.78
_SURQ_RATIO_LOW = 0.31
_GW_RATIO_HIGH = 0.69
_GW_RATIO_LOW = 0.22
# "Jimmy Williams equations": expected water yield and the CN-based
# share of it that leaves as surface runoff.
_WYLD_PRECIP_FRACTION = 0.26
_SURQ_CN_SLOPE = 0.0129
_SURQ_CN_INTERCEPT = 0.2857
_EXPECTED_RATIO_HIGH = 1.5
_EXPECTED_RATIO_LOW = 0.5

# Warning texts, verbatim from get_hyd().
_MSG_PRECIP_LOW = "Precipitation too small. (< 65mm)"
_MSG_PRECIP_HIGH = "Precipitation may be too high. (> 3400 mm)"
_MSG_SURQ_RATIO_HIGH = "Surface runoff ratio may be high (> 0.8)"
_MSG_SURQ_RATIO_LOW = "Surface runoff ratio may be low (< 0.2)"
_MSG_GW_RATIO_HIGH = "Groundwater ratio may be high"
_MSG_GW_RATIO_LOW = "Groundwater ratio may be low"
_MSG_LATQ_GT_GW = "Lateral flow is greater than groundwater flow; may indicate a problem"
_MSG_ET_GT_PRECIP = "ET Greater than precipitation; may indicate a problem unless irrigated"
_MSG_WYLD_HIGH = "Water yield may be excessive"
_MSG_WYLD_LOW = "Water yield may be too low"
_MSG_SURQ_HIGH = "Surface runoff may be excessive"
_MSG_SURQ_LOW = "Surface runoff may be too low"

_BASIN_FILE = "basin_wb_aa.txt"


def _round(value: float) -> float:
    return round(value, 4)


def _skip(reason: str, **evidence: Any) -> CheckResult:
    """Info finding telling the user why a rule could not evaluate."""
    return CheckResult(
        location=_BASIN_FILE,
        severity="info",
        evidence={"reason": reason, **evidence},
    )


def _basin_values(
    project: TxtInOutProject, columns: tuple[str, ...]
) -> tuple[str, dict[str, float]] | CheckResult:
    """``(basin name, {column: value})`` from the basin row, or an info skip.

    SWAT+ writes one basin row; like the Editor
    (``Basin_wb_aa.get_or_none()``) the checks read the first. A column
    the run did not write is absent (synthetic frames) or ``NaN`` (the
    parser maps canonical columns missing from the header to ``NaN``);
    either way the rule reports once, at info severity, why it went quiet.
    """
    df = project.outputs.basin_wb_aa
    assert df is not None  # rule.requires gates on outputs.basin_wb_aa
    row = None if df.empty else df.iloc[0]
    missing = [c for c in columns if row is None or c not in df.columns or _is_nan(row[c])]
    if row is None or missing:
        return _skip(
            f"rule requires {', '.join(repr(c) for c in columns)} in {_BASIN_FILE}; "
            f"column(s) {missing!r} not present in this run, skipping",
            missing_columns=tuple(missing),
        )
    name = str(row["name"]) if "name" in df.columns and not _is_nan(row["name"]) else "basin"
    return name, {c: float(row[c]) for c in columns}


def _is_nan(value: object) -> bool:
    """True for ``None`` and every pandas / numpy missing-value scalar."""
    return bool(pd.isna(value))


def _return_flow(project: TxtInOutProject) -> float | CheckResult:
    """Basin aquifer flow [mm] rebuilt as ``basin_aquifer_output.f90`` does.

    ``sum(aquifer_aa.flo * aquifer.con area) / object.cnt tot_area``;
    see the module docstring. Returns an info skip when the inputs
    cannot be matched.
    """
    aqu = project.outputs.aquifer_aa
    con = project.aquifer_con
    cnt = project.object_cnt
    # rule.requires gates on all three.
    assert aqu is not None
    assert con is not None
    assert cnt is not None
    reason_prefix = "cannot rebuild the basin aquifer flow (basin_aqu_aa flo): "
    if cnt.tot_area <= 0:
        return _skip(
            reason_prefix + f"object.cnt tot_area is {cnt.tot_area}, skipping",
            tot_area=cnt.tot_area,
        )
    missing = [c for c in ("unit", "flo") if c not in aqu.columns]
    if missing:
        return _skip(
            reason_prefix + f"column(s) {missing!r} not present in aquifer_aa.txt, skipping",
            missing_columns=tuple(missing),
        )
    weighted = 0.0
    for unit, flo in zip(aqu["unit"], aqu["flo"], strict=True):
        index = -1 if _is_nan(unit) else int(unit) - 1
        if not 0 <= index < len(con.rows):
            return _skip(
                reason_prefix + f"aquifer_aa.txt unit {unit} has no row {unit} in aquifer.con, "
                "skipping",
                unit=None if _is_nan(unit) else int(unit),
            )
        if _is_nan(flo):
            return _skip(
                reason_prefix + f"aquifer_aa.txt unit {int(unit)} has no flo value, skipping",
                unit=int(unit),
            )
        weighted += float(flo) * con.rows[index].area
    return weighted / cnt.tot_area


def _flow_components(
    project: TxtInOutProject,
) -> tuple[str, float, float, float, float] | CheckResult:
    """``(name, precip, surq_gen, latq, return_flow)`` or an info skip."""
    basin = _basin_values(project, ("precip", "surq_gen", "latq"))
    if isinstance(basin, CheckResult):
        return basin
    name, values = basin
    return_flow = _return_flow(project)
    if isinstance(return_flow, CheckResult):
        return return_flow
    return name, values["precip"], values["surq_gen"], values["latq"], return_flow


def _warning(name: str, editor_message: str, detail: str, **evidence: Any) -> CheckResult:
    """Warning carrying the Editor's text verbatim, then the numbers behind it."""
    return CheckResult(
        location=f"{_BASIN_FILE}:{name}",
        evidence={
            "reason": f"{editor_message} (basin {name!r}: {detail})",
            "editor_message": editor_message,
            "name": name,
            **evidence,
        },
    )


@register_check("wb_precip_range")
def wb_precip_range(project: TxtInOutProject) -> CheckResult | None:
    """Editor: precipitation below 65 mm or above 3400 mm per year."""
    basin = _basin_values(project, ("precip",))
    if isinstance(basin, CheckResult):
        return basin
    name, values = basin
    precip = values["precip"]
    if precip < _PRECIP_LOW_MM:
        message, limit = _MSG_PRECIP_LOW, f"below {_PRECIP_LOW_MM:g} mm"
    elif precip > _PRECIP_HIGH_MM:
        message, limit = _MSG_PRECIP_HIGH, f"above {_PRECIP_HIGH_MM:g} mm"
    else:
        return None
    return _warning(
        name,
        message,
        f"precip = {precip:.1f} mm, {limit}",
        precip=_round(precip),
    )


@register_check("wb_surq_ratio")
def wb_surq_ratio(project: TxtInOutProject) -> CheckResult | None:
    """Editor: surface runoff share of total flow above 0.78 or below 0.31."""
    flows = _flow_components(project)
    if isinstance(flows, CheckResult):
        return flows
    name, _precip, surq, latq, return_flow = flows
    total_flow = return_flow + latq + surq
    if total_flow <= 0:
        return None
    ratio = surq / total_flow
    if ratio > _SURQ_RATIO_HIGH:
        message, limit = _MSG_SURQ_RATIO_HIGH, f"above {_SURQ_RATIO_HIGH:g}"
    elif ratio < _SURQ_RATIO_LOW:
        message, limit = _MSG_SURQ_RATIO_LOW, f"below {_SURQ_RATIO_LOW:g}"
    else:
        return None
    return _warning(
        name,
        message,
        f"surq_gen / total flow = {ratio:.3f}, {limit}; "
        f"total flow = surq_gen {surq:.1f} + latq {latq:.1f} + aquifer flo {return_flow:.1f} mm",
        ratio=_round(ratio),
        surq_gen=_round(surq),
        latq=_round(latq),
        return_flow=_round(return_flow),
        total_flow=_round(total_flow),
    )


@register_check("wb_gw_ratio")
def wb_gw_ratio(project: TxtInOutProject) -> CheckResult | None:
    """Editor: groundwater (aquifer return flow) share of total flow above 0.69 or below 0.22."""
    flows = _flow_components(project)
    if isinstance(flows, CheckResult):
        return flows
    name, _precip, surq, latq, return_flow = flows
    total_flow = return_flow + latq + surq
    if total_flow <= 0:
        return None
    ratio = return_flow / total_flow
    if ratio > _GW_RATIO_HIGH:
        message, limit = _MSG_GW_RATIO_HIGH, f"above {_GW_RATIO_HIGH:g}"
    elif ratio < _GW_RATIO_LOW:
        message, limit = _MSG_GW_RATIO_LOW, f"below {_GW_RATIO_LOW:g}"
    else:
        return None
    return _warning(
        name,
        message,
        f"aquifer flo / total flow = {ratio:.3f}, {limit}; "
        f"total flow = surq_gen {surq:.1f} + latq {latq:.1f} + aquifer flo {return_flow:.1f} mm",
        ratio=_round(ratio),
        surq_gen=_round(surq),
        latq=_round(latq),
        return_flow=_round(return_flow),
        total_flow=_round(total_flow),
    )


@register_check("wb_latq_vs_gw")
def wb_latq_vs_gw(project: TxtInOutProject) -> CheckResult | None:
    """Editor: lateral flow greater than groundwater (aquifer return) flow."""
    flows = _flow_components(project)
    if isinstance(flows, CheckResult):
        return flows
    name, _precip, _surq, latq, return_flow = flows
    if latq <= return_flow:
        return None
    return _warning(
        name,
        _MSG_LATQ_GT_GW,
        f"latq = {latq:.1f} mm > aquifer flo = {return_flow:.1f} mm",
        latq=_round(latq),
        return_flow=_round(return_flow),
    )


@register_check("wb_et_precip_ratio")
def wb_et_precip_ratio(project: TxtInOutProject) -> CheckResult | None:
    """Editor: ET greater than precipitation."""
    basin = _basin_values(project, ("precip", "et"))
    if isinstance(basin, CheckResult):
        return basin
    name, values = basin
    precip, et = values["precip"], values["et"]
    if et <= precip:
        return None
    ratio = et / precip if precip > 0 else None
    ratio_text = f", ET/precip = {ratio:.3f}" if ratio is not None else ""
    return _warning(
        name,
        _MSG_ET_GT_PRECIP,
        f"et = {et:.1f} mm > precip = {precip:.1f} mm{ratio_text}",
        precip=_round(precip),
        et=_round(et),
        ratio=None if ratio is None else _round(ratio),
    )


@register_check("wb_water_yield_ratio")
def wb_water_yield_ratio(project: TxtInOutProject) -> CheckResult | None:
    """Editor: total flow more than 1.5 or less than 0.5 times ``0.26 x precip``."""
    flows = _flow_components(project)
    if isinstance(flows, CheckResult):
        return flows
    name, precip, surq, latq, return_flow = flows
    total_flow = return_flow + latq + surq
    expected = _WYLD_PRECIP_FRACTION * precip
    if expected == 0:
        return None
    ratio = total_flow / expected
    if ratio > _EXPECTED_RATIO_HIGH:
        message, limit = _MSG_WYLD_HIGH, f"above {_EXPECTED_RATIO_HIGH:g}"
    elif ratio < _EXPECTED_RATIO_LOW:
        message, limit = _MSG_WYLD_LOW, f"below {_EXPECTED_RATIO_LOW:g}"
    else:
        return None
    return _warning(
        name,
        message,
        f"total flow {total_flow:.1f} mm is {ratio:.2f} times the expected water yield "
        f"{_WYLD_PRECIP_FRACTION:g} x precip = {expected:.1f} mm, {limit}; "
        f"total flow = surq_gen {surq:.1f} + latq {latq:.1f} + aquifer flo {return_flow:.1f} mm",
        ratio=_round(ratio),
        total_flow=_round(total_flow),
        expected_water_yield=_round(expected),
        precip=_round(precip),
    )


@register_check("wb_surq_vs_cn")
def wb_surq_vs_cn(project: TxtInOutProject) -> CheckResult | None:
    """Editor: surface runoff more than 1.5 or less than 0.5 times the CN-based expectation.

    Expected surface runoff = ``(0.0129 x cn - 0.2857) x 0.26 x precip``.
    As in the Editor, only an expectation of exactly 0 is skipped; a
    negative one (``cn`` below about 22) reads as "too low".
    """
    basin = _basin_values(project, ("precip", "surq_gen", "cn"))
    if isinstance(basin, CheckResult):
        return basin
    name, values = basin
    precip, surq, cn = values["precip"], values["surq_gen"], values["cn"]
    expected = (_SURQ_CN_SLOPE * cn - _SURQ_CN_INTERCEPT) * _WYLD_PRECIP_FRACTION * precip
    if expected == 0:
        return None
    ratio = surq / expected
    if ratio > _EXPECTED_RATIO_HIGH:
        message, limit = _MSG_SURQ_HIGH, f"above {_EXPECTED_RATIO_HIGH:g}"
    elif ratio < _EXPECTED_RATIO_LOW:
        message, limit = _MSG_SURQ_LOW, f"below {_EXPECTED_RATIO_LOW:g}"
    else:
        return None
    return _warning(
        name,
        message,
        f"surq_gen {surq:.1f} mm is {ratio:.2f} times the CN-based expectation "
        f"({_SURQ_CN_SLOPE:g} x cn - {_SURQ_CN_INTERCEPT:g}) x {_WYLD_PRECIP_FRACTION:g} x precip "
        f"= {expected:.1f} mm (cn = {cn:.1f}, precip = {precip:.1f} mm), {limit}",
        ratio=_round(ratio),
        surq_gen=_round(surq),
        expected_surq=_round(expected),
        cn=_round(cn),
        precip=_round(precip),
    )


__all__ = [
    "wb_et_precip_ratio",
    "wb_gw_ratio",
    "wb_latq_vs_gw",
    "wb_precip_range",
    "wb_surq_ratio",
    "wb_surq_vs_cn",
    "wb_water_yield_ratio",
]
