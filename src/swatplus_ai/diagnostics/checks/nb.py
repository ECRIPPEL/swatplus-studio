"""Post-run ``nb.*`` checks: the SWAT+ Editor check, Nitrogen and Phosphorus cycle sections.

A port of ``get_ncycle()`` and ``get_pcycle()`` in the Editor's
``src/api/actions/get_swatplus_check.py`` (swatplus-editor commit
``c234440344e4bf2072bccb536a666d7cc111584b``, the commit the ``wb.*``
rules port). They read the basin row of ``basin_nb_aa`` (``denit``,
``fertn``, ``fertp``) and of ``basin_pw_aa`` (plant uptake ``nplt``,
``pplnt``), all in kg/ha. The warning texts are the Editor's, verbatim;
each finding appends the numbers and the threshold the code compares
with. Two denitrification texts quote other percentages than the code
uses: below 1 % of the applied fertilizer N reads "less than 2%", above
40 % reads "greater than 25%". Both are kept as the Editor has them.

As in the Editor, the ratios to applied fertilizer are only computed
when fertilizer N (or P) was applied; a zero denitrification is reported
either way. The Editor's soil-pool trend checks are commented out in
that commit and are not ported.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from swatplus_ai.diagnostics.checks._basin import basin_values, editor_warning
from swatplus_ai.diagnostics.registry import CheckResult, register_check

if TYPE_CHECKING:
    from swatplus_ai.parser.txtinout import TxtInOutProject

_NB = "basin_nb_aa"

_DENIT_RATIO_LOW = 0.01
_DENIT_RATIO_HIGH = 0.4
_UPTAKE_RATIO_LOW = 0.5

# Warning texts, verbatim from get_ncycle() and get_pcycle().
_MSG_DENIT_ZERO = (
    "Denitrification is zero, consider decreasing SDNCO: (Denitrification threshold water content)"
)
_MSG_DENIT_LOW = "Denitrification is less than 2% of the applied fertilizer amount"
_MSG_DENIT_HIGH = "Denitrification is greater than 25% of the applied fertilizer amount"
_MSG_N_UPTAKE_LOW = "Crop is consuming less than half the amount of applied nitrogen"
_MSG_P_UPTAKE_LOW = "Crop is consuming less than half the amount of applied phosphorus"


@register_check("nb_denitrification")
def nb_denitrification(project: TxtInOutProject) -> CheckResult | None:
    """Editor: denitrification zero, or below 1 % / above 40 % of the applied fertilizer N."""
    basin = basin_values(project, _NB, ("denit", "fertn"))
    if isinstance(basin, CheckResult):
        return basin
    name, values = basin
    denit, fertn = values["denit"], values["fertn"]
    if denit == 0:
        return editor_warning(_NB, name, _MSG_DENIT_ZERO, "denit = 0 kg/ha", denit=denit)
    if fertn == 0:
        return None
    ratio = denit / fertn
    if ratio < _DENIT_RATIO_LOW:
        message, limit = _MSG_DENIT_LOW, f"below {_DENIT_RATIO_LOW:g}"
    elif ratio > _DENIT_RATIO_HIGH:
        message, limit = _MSG_DENIT_HIGH, f"above {_DENIT_RATIO_HIGH:g}"
    else:
        return None
    return editor_warning(
        _NB,
        name,
        message,
        f"denit / fertn = {ratio:.3f}, {limit}; denit {denit:.2f} kg/ha, fertn {fertn:.2f} kg/ha",
        ratio=ratio,
        denit=denit,
        fertn=fertn,
    )


def _uptake(
    project: TxtInOutProject, nutrient: str, applied: str, uptake: str, message: str
) -> CheckResult | None:
    fert = basin_values(project, _NB, (applied,))
    if isinstance(fert, CheckResult):
        return fert
    plant = basin_values(project, "basin_pw_aa", (uptake,))
    if isinstance(plant, CheckResult):
        return plant
    name, applied_kg = fert[0], fert[1][applied]
    if applied_kg == 0:
        return None
    taken = plant[1][uptake]
    ratio = taken / applied_kg
    if ratio >= _UPTAKE_RATIO_LOW:
        return None
    return editor_warning(
        _NB,
        name,
        message,
        f"plant {nutrient} uptake / applied fertilizer {nutrient} = {ratio:.3f}, below "
        f"{_UPTAKE_RATIO_LOW:g}; basin_pw_aa {uptake} {taken:.2f} kg/ha, {applied} "
        f"{applied_kg:.2f} kg/ha",
        ratio=ratio,
        uptake=taken,
        applied=applied_kg,
    )


@register_check("nb_n_uptake")
def nb_n_uptake(project: TxtInOutProject) -> CheckResult | None:
    """Editor: plant N uptake below half the applied fertilizer N."""
    return _uptake(project, "N", "fertn", "nplt", _MSG_N_UPTAKE_LOW)


@register_check("nb_p_uptake")
def nb_p_uptake(project: TxtInOutProject) -> CheckResult | None:
    """Editor: plant P uptake below half the applied fertilizer P."""
    return _uptake(project, "P", "fertp", "pplnt", _MSG_P_UPTAKE_LOW)
