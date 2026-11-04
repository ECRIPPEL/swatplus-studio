"""Post-run ``ls.*`` checks: the SWAT+ Editor check, Landscape nutrient losses section.

A port of ``get_landscape()`` in the Editor's
``src/api/actions/get_swatplus_check.py`` (swatplus-editor commit
``c234440344e4bf2072bccb536a666d7cc111584b``, the commit the ``wb.*``
rules port). They read the basin row of ``basin_ls_aa``, in kg/ha:
organic N and P with sediment (``sedorgn``, ``sedorgp``), nitrate in
surface runoff (``surqno3``) and lateral flow (``lat3no3``), and soluble
P in surface runoff (``surqsolp``); the total-N check also reads the
applied fertilizer N (``fertn`` of ``basin_nb_aa``). The warning texts
are the Editor's, verbatim; each finding appends the numbers and the
threshold the code compares with. The low total-N text says "less than
8% of applied N" and the code compares with 10 %; it is kept as the
Editor has it.

Deviations from the Editor, limited to cases where its ratios are
undefined:

* the total-N losses are not compared with the applied N when no
  fertilizer N was applied (the Editor then compares with 0 and reports
  any loss as "greater than 40% of applied N");
* a solubility ratio is not reported when its total is 0 (the Editor's
  ratio then stays at 0 and reads as "low").

The Editor's leaching checks are commented out in that commit and are
not ported.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from swatplus_ai.diagnostics.checks._basin import basin_values, editor_warning, low_high
from swatplus_ai.diagnostics.registry import CheckResult, register_check

if TYPE_CHECKING:
    from swatplus_ai.parser.txtinout import TxtInOutProject

_LS = "basin_ls_aa"

_N_LOSS_HIGH = 0.4  # of the applied fertilizer N
_N_LOSS_LOW = 0.1

# Warning texts, verbatim from get_landscape().
_MSG_N_LOSS_HIGH = "Total nitrogen losses are greater than 40% of applied N"
_MSG_N_LOSS_LOW = (
    "Total nitrogen losses are less than 8% of applied N, may be incorrect in agricultural "
    "areas. Likely fine in unmanaged areas or forest dominated watersheds."
)

# (low, high, low text, high text) for the single-column checks.
_LIMITS: dict[str, tuple[float, float, str, str]] = {
    "surqno3": (
        0.15,
        4.7,
        "Nitrate losses in surface runoff may be low",
        "Nitrate losses in surface runoff may be high",
    ),
    "sedorgn": (
        0.3,
        33.0,
        "Organic/Particulate nitrogen losses in surface runoff may be low",
        "Organic/Particulate nitrogen losses in surface runoff may be high",
    ),
    "surqsolp": (
        0.025,
        1.2,
        "Soluble phosphorus losses in surface runoff may be low",
        "Soluble phosphorus losses in surface runoff may be high",
    ),
    "sedorgp": (
        0.0,
        14.0,
        "Organic/Particulate phosphorus losses in surface runoff may be low",
        "Organic/Particulate phosphorus losses in surface runoff may be high",
    ),
}
_N_SOLUBILITY = (
    0.1,
    0.85,
    "Solubility ratio for nitrogen in runoff is low",
    "Solubility ratio for nitrogen in runoff is high",
)
_P_SOLUBILITY = (
    0.13,
    0.95,
    "Solubility ratio for phosphorus in runoff is low, may indicate a problem",
    "Solubility ratio for phosphorus in runoff is high, may be ok in uncultivated areas",
)


@register_check("ls_n_total")
def ls_n_total(project: TxtInOutProject) -> CheckResult | None:
    """Editor: total N losses above 40 % or below 10 % of the applied fertilizer N."""
    basin = basin_values(project, _LS, ("sedorgn", "surqno3", "lat3no3"))
    if isinstance(basin, CheckResult):
        return basin
    fert = basin_values(project, "basin_nb_aa", ("fertn",))
    if isinstance(fert, CheckResult):
        return fert
    name, values = basin
    fertn = fert[1]["fertn"]
    if fertn == 0:
        return None
    total = values["sedorgn"] + values["surqno3"] + values["lat3no3"]
    if total > _N_LOSS_HIGH * fertn:
        message, limit = _MSG_N_LOSS_HIGH, f"above {_N_LOSS_HIGH:g} x fertn"
    elif total < _N_LOSS_LOW * fertn:
        message, limit = _MSG_N_LOSS_LOW, f"below {_N_LOSS_LOW:g} x fertn"
    else:
        return None
    return editor_warning(
        _LS,
        name,
        message,
        f"N losses {total:.2f} kg/ha (sedorgn {values['sedorgn']:.2f} + surqno3 "
        f"{values['surqno3']:.2f} + lat3no3 {values['lat3no3']:.2f}), {limit}; basin_nb_aa "
        f"fertn {fertn:.2f} kg/ha",
        total=total,
        fertn=fertn,
    )


def _single(project: TxtInOutProject, column: str) -> CheckResult | None:
    basin = basin_values(project, _LS, (column,))
    if isinstance(basin, CheckResult):
        return basin
    name, values = basin
    low, high, low_text, high_text = _LIMITS[column]
    hit = low_high(values[column], low, high, low_text, high_text)
    if hit is None:
        return None
    message, limit = hit
    return editor_warning(
        _LS,
        name,
        message,
        f"{column} = {values[column]:.3f} kg/ha, {limit}",
        **{column: values[column]},
    )


@register_check("ls_no3_surq")
def ls_no3_surq(project: TxtInOutProject) -> CheckResult | None:
    """Editor: nitrate in surface runoff above 4.7 or below 0.15 kg/ha."""
    return _single(project, "surqno3")


@register_check("ls_orgn")
def ls_orgn(project: TxtInOutProject) -> CheckResult | None:
    """Editor: organic N with sediment above 33 or below 0.3 kg/ha."""
    return _single(project, "sedorgn")


@register_check("ls_solp_surq")
def ls_solp_surq(project: TxtInOutProject) -> CheckResult | None:
    """Editor: soluble P in surface runoff above 1.2 or below 0.025 kg/ha."""
    return _single(project, "surqsolp")


@register_check("ls_orgp")
def ls_orgp(project: TxtInOutProject) -> CheckResult | None:
    """Editor: organic P with sediment above 14 or below 0 kg/ha."""
    return _single(project, "sedorgp")


def _solubility(
    project: TxtInOutProject,
    nutrient: str,
    soluble: str,
    particulate: str,
    limits: tuple[float, float, str, str],
) -> CheckResult | None:
    basin = basin_values(project, _LS, (soluble, particulate))
    if isinstance(basin, CheckResult):
        return basin
    name, values = basin
    total = values[soluble] + values[particulate]
    if total == 0:
        return None
    ratio = values[soluble] / total
    low, high, low_text, high_text = limits
    hit = low_high(ratio, low, high, low_text, high_text)
    if hit is None:
        return None
    message, limit = hit
    return editor_warning(
        _LS,
        name,
        message,
        f"{soluble} / ({soluble} + {particulate}) = {ratio:.3f}, {limit}; {soluble} "
        f"{values[soluble]:.3f}, {particulate} {values[particulate]:.3f} kg/ha",
        ratio=ratio,
        nutrient=nutrient,
    )


@register_check("ls_n_solubility")
def ls_n_solubility(project: TxtInOutProject) -> CheckResult | None:
    """Editor: nitrate share of the N in surface runoff above 0.85 or below 0.1."""
    return _solubility(project, "N", "surqno3", "sedorgn", _N_SOLUBILITY)


@register_check("ls_p_solubility")
def ls_p_solubility(project: TxtInOutProject) -> CheckResult | None:
    """Editor: soluble share of the P in surface runoff above 0.95 or below 0.13."""
    return _solubility(project, "P", "surqsolp", "sedorgp", _P_SOLUBILITY)
