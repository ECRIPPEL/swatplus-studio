"""The Evaluation screen's water, nutrient and carbon balance (``/api/balance``, ``/api/balance/options``).

Maps :mod:`swatplus_studio.metrics.balance` results to the view-models.
"""

from __future__ import annotations

from collections.abc import Sequence

from swatplus_studio.api.models import (
    AquiferBalanceVM,
    BalanceOptionsVM,
    BalanceOptionVM,
    BalanceViewVM,
    CarbonBalanceVM,
    LandUseShareVM,
    NitrogenBalanceVM,
    PhosphorusBalanceVM,
    WaterBalanceVM,
)
from swatplus_studio.metrics.balance import Balance, BalanceOption


def to_balance_vm(result: Balance) -> BalanceViewVM:
    aquifer = None if result.aquifer is None else AquiferBalanceVM(**result.aquifer)
    return BalanceViewVM(
        scope=result.scope,
        id=result.id,
        label=result.label,
        area_ha=round(result.area_ha, 2),
        hrus=result.hrus,
        land_uses=tuple(
            LandUseShareVM(name=name, share_pct=round(share, 2)) for name, share in result.land_uses
        ),
        water=WaterBalanceVM(**result.water, aquifer=aquifer),
        nitrogen=NitrogenBalanceVM(**result.nitrogen),
        phosphorus=PhosphorusBalanceVM(**result.phosphorus),
        carbon=CarbonBalanceVM(**result.carbon),
        carbon_model=result.carbon_model,
        notes=result.notes,
    )


def to_balance_options_vm(
    subbasins: Sequence[BalanceOption], hrus: Sequence[BalanceOption]
) -> BalanceOptionsVM:
    def option(o: BalanceOption) -> BalanceOptionVM:
        return BalanceOptionVM(
            id=o.id,
            label=o.label,
            area_ha=round(o.area_ha, 2),
            hrus=o.hrus,
            land_use=o.land_use,
            subbasin=o.subbasin,
        )

    return BalanceOptionsVM(
        subbasins=tuple(option(o) for o in subbasins), hrus=tuple(option(o) for o in hrus)
    )


__all__ = ["to_balance_options_vm", "to_balance_vm"]
