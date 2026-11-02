"""Evaluation-stage checks on crop outputs (``basin_crop_yld_yr.txt``)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from swatplus_ai.diagnostics.registry import CheckResult, register_check

if TYPE_CHECKING:
    from swatplus_ai.parser.txtinout import TxtInOutProject


@register_check("crop_harvest_zero_yield")
def crop_harvest_zero_yield(project: TxtInOutProject) -> list[CheckResult]:
    """One result per plant harvested in some year with a zero yield.

    In ``basin_crop_yld_yr.txt`` a positive harvested area means a harvest
    operation ran that year (SWAT+ adds the HRU area at each harvest), so a
    zero yield next to it is unambiguous: the harvest removed nothing.
    Only an exact zero is reported; low but positive yields need crop
    reference values the project does not carry.
    """
    frame = project.outputs.basin_crop_yld_yr
    assert frame is not None  # the rule requires it
    stale = frame.attrs.get("listed_in_files_out") is False
    note = (
        " basin_crop_yld_yr.txt is not listed in files_out.out, so it may come"
        " from an earlier run than the other outputs."
        if stale
        else ""
    )
    results: list[CheckResult] = []
    harvested = frame[frame["harv_area_ha"] > 0]
    for plant, rows in harvested.groupby("plant_name", sort=False):
        zero = rows[rows["yield_t"] == 0]
        if zero.empty:
            continue
        years = [int(y) for y in zero["year"]]
        span = f"{years[0]}" if len(years) == 1 else f"{years[0]}-{years[-1]}"
        results.append(
            CheckResult(
                location=f"basin_crop_yld_yr.txt:{plant}",
                evidence={
                    "plant": str(plant),
                    "years_zero": len(years),
                    "years_harvested": len(rows),
                    "span": span,
                    "area_ha": round(float(zero["harv_area_ha"].sum())),
                    "stale_note": note,
                    "listed_in_files_out": frame.attrs.get("listed_in_files_out"),
                },
            )
        )
    return results


__all__ = ["crop_harvest_zero_yield"]
