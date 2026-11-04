"""Post-run ``pw.*`` checks: the SWAT+ Editor check, Plant growth section.

A port of ``get_pg()`` in the Editor's ``src/api/actions/get_swatplus_check.py``
(swatplus-editor commit ``c234440344e4bf2072bccb536a666d7cc111584b``,
the commit the ``wb.*`` rules port). They read the basin row of
``basin_pw_aa``: the stress columns ``strsp``, ``strsn`` and ``strsw``,
which the Editor reads as days of stress per year, and ``bioms`` and
``yield`` (the Editor's ``yld``), in kg/ha. The warning texts are the
Editor's, verbatim; each finding appends the value and the threshold the
code compares with. Some texts quote other numbers than the code uses:
phosphorus and nitrogen stress warn above 60 and water stress above 80
with the text "More than 100 days"; the biomass text says "1 metric ton
per hectare" and the code compares ``bioms`` with 1, the yield text
names no number and the code compares ``yield`` with 0.5. All are kept
as the Editor has them.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from swatplus_ai.diagnostics.checks._basin import basin_values, editor_warning
from swatplus_ai.diagnostics.registry import CheckResult, register_check

if TYPE_CHECKING:
    from swatplus_ai.parser.txtinout import TxtInOutProject

_PW = "basin_pw_aa"

_NUTRIENT_STRESS_HIGH = 60.0
_NUTRIENT_STRESS_LOW = 1.0
_WATER_STRESS_HIGH = 80.0
_YIELD_LOW = 0.5
_BIOMASS_LOW = 1.0

# Warning texts, verbatim from get_pg().
_MSG_P_STRESS_HIGH = "More than 100 days of phosphorus stress"
_MSG_N_STRESS_HIGH = "More than 100 days of nitrogen stress"
_MSG_WATER_STRESS_HIGH = "More than 100 days of water stress"
_MSG_P_STRESS_LOW = "Unusually low phosphorus stress"
_MSG_N_STRESS_LOW = "Unusually low nitrogen stress"
_MSG_YIELD_LOW = "Yield may be low if there is harvested crop"
_MSG_BIOMASS_LOW = "Biomass averages less than 1 metric ton per hectare"


def _nutrient_stress(
    project: TxtInOutProject, column: str, high_message: str, low_message: str
) -> CheckResult | None:
    basin = basin_values(project, _PW, (column,))
    if isinstance(basin, CheckResult):
        return basin
    name, values = basin
    stress = values[column]
    if stress > _NUTRIENT_STRESS_HIGH:
        message, limit = high_message, f"above {_NUTRIENT_STRESS_HIGH:g}"
    elif stress < _NUTRIENT_STRESS_LOW:
        message, limit = low_message, f"below {_NUTRIENT_STRESS_LOW:g}"
    else:
        return None
    return editor_warning(
        _PW, name, message, f"{column} = {stress:.2f}, {limit}", **{column: stress}
    )


@register_check("pw_p_stress")
def pw_p_stress(project: TxtInOutProject) -> CheckResult | None:
    """Editor: phosphorus stress above 60 (text: 100 days) or below 1."""
    return _nutrient_stress(project, "strsp", _MSG_P_STRESS_HIGH, _MSG_P_STRESS_LOW)


@register_check("pw_n_stress")
def pw_n_stress(project: TxtInOutProject) -> CheckResult | None:
    """Editor: nitrogen stress above 60 (text: 100 days) or below 1."""
    return _nutrient_stress(project, "strsn", _MSG_N_STRESS_HIGH, _MSG_N_STRESS_LOW)


@register_check("pw_water_stress")
def pw_water_stress(project: TxtInOutProject) -> CheckResult | None:
    """Editor: water stress above 80 (text: 100 days)."""
    basin = basin_values(project, _PW, ("strsw",))
    if isinstance(basin, CheckResult):
        return basin
    name, values = basin
    stress = values["strsw"]
    if stress <= _WATER_STRESS_HIGH:
        return None
    return editor_warning(
        _PW,
        name,
        _MSG_WATER_STRESS_HIGH,
        f"strsw = {stress:.2f}, above {_WATER_STRESS_HIGH:g}",
        strsw=stress,
    )


@register_check("pw_yield")
def pw_yield(project: TxtInOutProject) -> CheckResult | None:
    """Editor: basin yield below 0.5."""
    basin = basin_values(project, _PW, ("yield",))
    if isinstance(basin, CheckResult):
        return basin
    name, values = basin
    value = values["yield"]
    if value >= _YIELD_LOW:
        return None
    return editor_warning(
        _PW, name, _MSG_YIELD_LOW, f"yield = {value:.3f} kg/ha, below {_YIELD_LOW:g}", yld=value
    )


@register_check("pw_biomass")
def pw_biomass(project: TxtInOutProject) -> CheckResult | None:
    """Editor: basin biomass below 1."""
    basin = basin_values(project, _PW, ("bioms",))
    if isinstance(basin, CheckResult):
        return basin
    name, values = basin
    value = values["bioms"]
    if value >= _BIOMASS_LOW:
        return None
    return editor_warning(
        _PW,
        name,
        _MSG_BIOMASS_LOW,
        f"bioms = {value:.3f} kg/ha, below {_BIOMASS_LOW:g}",
        bioms=value,
    )
