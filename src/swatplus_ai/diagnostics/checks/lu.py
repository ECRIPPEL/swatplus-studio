"""Post-run ``lu.*`` checks: plants and runoff by land use.

``lu.lai_curve`` reports, for every land use, the mean LAI of each
calendar month over the printed years (:func:`swatplus_ai.metrics.vegetation.lai_curves`):
the growth and senescence curve the modeler reads to judge whether the
simulated plant growth makes physical sense, next to the plants'
potential and dormant LAI from ``plants.plt``. It is a report, with no
threshold. Without ``hru_pw`` monthly or daily outputs it says how to
print them.
"""

from __future__ import annotations

import calendar
from typing import TYPE_CHECKING

from swatplus_ai.diagnostics.registry import CheckResult, register_check

if TYPE_CHECKING:
    import pandas as pd

    from swatplus_ai.metrics.vegetation import LandUse
    from swatplus_ai.parser.txtinout import TxtInOutProject

_MONTHS = tuple(calendar.month_abbr[m] for m in range(1, 13))


def _plants(land_use: LandUse) -> str:
    if not land_use.plants:
        community = land_use.community or "none"
        return f"Plant community {community}: no plants.plt parameters found."
    plants = "; ".join(
        f"{p.name} ({p.plnt_typ}, lai_pot {p.lai_pot:g}, lai_min {p.lai_min:g})"
        for p in land_use.plants
    )
    return f"Plants of {land_use.community}: {plants}."


def _curve(seasonal: pd.DataFrame) -> str:
    by_month = dict(zip(seasonal["month"], seasonal["lai"], strict=True))
    values = ", ".join(f"{_MONTHS[m - 1]} {by_month[m]:.2f}" for m in range(1, 13) if m in by_month)
    high = seasonal.loc[seasonal["lai"].idxmax()]
    low = seasonal.loc[seasonal["lai"].idxmin()]
    return (
        f"{values}; highest {high['lai']:.2f} in {_MONTHS[int(high['month']) - 1]}, lowest "
        f"{low['lai']:.2f} in {_MONTHS[int(low['month']) - 1]}"
    )


def _has_outputs(project: TxtInOutProject) -> bool:
    outputs = project.outputs
    names = set(type(outputs).model_fields) - {"folder", "errors"}
    return any(getattr(outputs, name) is not None for name in names)


@register_check("lu_lai_curve")
def lu_lai_curve(project: TxtInOutProject) -> list[CheckResult]:
    """One info result per land use: its mean LAI by calendar month and its plants."""
    from swatplus_ai.metrics.vegetation import lai_curves

    curves = lai_curves(project)
    if curves is None:
        if not _has_outputs(project):  # nothing ran yet: nothing to say about its prints
            return []
        return [
            CheckResult(
                location="print.prt",
                evidence={
                    "summary": (
                        "No hru_pw monthly or daily output in this run, so the LAI growth and "
                        "senescence curves by land use cannot be drawn; the print.prt hru_pw "
                        "monthly flag writes hru_pw_mon.txt."
                    )
                },
            )
        ]
    stale = (
        f" {curves.source}.txt is not listed in files_out.out, so it may come from an earlier run."
        if curves.listed_in_files_out is False
        else ""
    )
    results = []
    for land_use in curves.land_uses:
        seasonal = curves.seasonal[curves.seasonal["land_use"] == land_use.name]
        monthly = curves.monthly[curves.monthly["land_use"] == land_use.name]
        if seasonal.empty:
            continue
        years = sorted(monthly["date"].dt.year.unique())
        span = f"{years[0]}-{years[-1]}" if len(years) > 1 else f"{years[0]}"
        summary = (
            f"{land_use.name} ({len(land_use.hrus)} HRUs, {land_use.area_ha:,.0f} ha): mean LAI "
            f"by month from {curves.source} over {span} ({len(monthly)} months): "
            f"{_curve(seasonal)}. {_plants(land_use)}{stale}"
        )
        results.append(
            CheckResult(
                location=f"{curves.source}.txt:{land_use.name}",
                evidence={"summary": summary, "land_use": land_use.name},
            )
        )
    return results
