"""The Evaluation screen's LAI curves (``GET /api/lai``): :mod:`swatplus_studio.metrics.vegetation` as view-models."""

from __future__ import annotations

import math

from swatplus_studio.api.models import LaiCurvesVM, LaiLandUseVM, LaiPlantVM, LaiPointVM
from swatplus_studio.metrics.vegetation import LaiCurves


def to_lai_curves_vm(curves: LaiCurves) -> LaiCurvesVM:
    years = curves.monthly["date"].dt.year
    land_uses = []
    for land_use in curves.land_uses:
        seasonal = curves.seasonal[curves.seasonal["land_use"] == land_use.name]
        monthly = curves.monthly[curves.monthly["land_use"] == land_use.name]
        if monthly.empty:
            continue
        by_month = dict(zip(seasonal["month"], seasonal["lai"], strict=True))
        land_uses.append(
            LaiLandUseVM(
                name=land_use.name,
                area_ha=round(land_use.area_ha, 2),
                hrus=len(land_use.hrus),
                community=land_use.community,
                plants=tuple(
                    LaiPlantVM(
                        name=p.name, plant_type=p.plnt_typ, lai_pot=p.lai_pot, lai_min=p.lai_min
                    )
                    for p in land_use.plants
                ),
                seasonal=tuple(_round(by_month.get(m)) for m in range(1, 13)),
                monthly=tuple(
                    LaiPointVM(date=d.date().isoformat(), lai=round(float(v), 4))
                    for d, v in zip(monthly["date"], monthly["lai"], strict=True)
                ),
            )
        )
    return LaiCurvesVM(
        source=curves.source,
        listed_in_files_out=curves.listed_in_files_out,
        first_year=int(years.min()),
        last_year=int(years.max()),
        land_uses=tuple(land_uses),
    )


def _round(value: float | None) -> float | None:
    if value is None or math.isnan(value):
        return None
    return round(float(value), 4)


__all__ = ["to_lai_curves_vm"]
