"""The average annual balance of a calibrated or validated model: the mean of its runs.

The post-processing of a calibration or a validation writes, in the
project's output cache, the mean over the model's runs of every output
the runs kept (``<file>.<model>.parquet``, with the object's ``name``
and its variables). :func:`model_balance` reads them in place of the
last run's outputs and computes the balance as
:func:`~swatplus_studio.metrics.balance.balance` does:

* with the HRU balances kept (``hru_wb_aa``, ``hru_nb_aa``,
  ``hru_ls_aa``, and ``aquifer_aa`` for the aquifer terms), at every
  scope: the basin, a subbasin, an HRU;
* with only the basin's kept (``basin_wb_aa``, ``basin_nb_aa``,
  ``basin_ls_aa``), at the basin's scope only.

The runs keep no carbon output, so a model's balance has no carbon terms.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Final

import pandas as pd

from swatplus_studio.metrics.balance import Balance, Scope, balance
from swatplus_studio.parser.txtinout import TxtInOutProject

_HRU: Final = (("hru_wb_aa", "hru_wb_aa"), ("hru_nb_aa", "hru_nb_aa"), ("hru_ls_aa", "hru_ls_aa"))
_BASIN: Final = (
    ("hru_wb_aa", "basin_wb_aa"),
    ("hru_nb_aa", "basin_nb_aa"),
    ("hru_ls_aa", "basin_ls_aa"),
)


class ModelBalanceUnavailableError(LookupError):
    """The model's runs kept nothing the balance asked for can be computed from."""


def _kept(cache_dir: Path, stem: str, model: str) -> pd.DataFrame | None:
    path = Path(cache_dir) / f"{stem}.{model}.parquet"
    return pd.read_parquet(path) if path.is_file() else None


def _by_unit(table: pd.DataFrame, ids: dict[str, int]) -> pd.DataFrame:
    """A kept table with the ``unit`` of each named object (unknown names left out)."""
    units = table["name"].astype(str).map(ids)
    out = table[units.notna()].copy()
    out["unit"] = units[units.notna()].astype(int).to_numpy()
    return out


def model_balance(
    project: TxtInOutProject,
    cache_dir: Path,
    model: str,
    label: str,
    runs: int | None,
    scope: Scope,
    ident: str,
) -> Balance:
    """The balance of ``model`` (its mean of ``runs`` runs) at ``scope`` (see the module docstring).

    Raises :class:`ModelBalanceUnavailableError` when its runs did not
    keep the outputs that scope needs, and ``KeyError`` for an unknown
    subbasin or HRU.
    """
    outputs = project.outputs
    if project.hru_con is None:
        raise ModelBalanceUnavailableError("the project has no hru.con: no balance to compute")
    hru_ids = {row.name: row.id for row in project.hru_con.rows}
    tables: dict[str, pd.DataFrame | None] = {}
    hru_kept = _kept(cache_dir, "hru_wb_aa", model) is not None
    if hru_kept:
        for field, stem in _HRU:
            found = _kept(cache_dir, stem, model)
            tables[field] = None if found is None else _by_unit(found, hru_ids)
        aquifer = _kept(cache_dir, "aquifer_aa", model)
        if aquifer is not None and project.aquifer_con is not None:
            aqu_ids = {row.name: row.id for row in project.aquifer_con.rows}
            tables["aquifer_aa"] = _by_unit(aquifer, aqu_ids)
        else:
            tables["aquifer_aa"] = None
        note = "HRU balances kept by the runs"
    else:
        if scope != "basin":
            raise ModelBalanceUnavailableError(
                f"the runs of {label} kept the basin's balance only, not the HRUs': tick the HRU "
                "average annual outputs (hru_wb, hru_nb, hru_ls) on the Run screen before "
                "calibrating or validating to see a subbasin or an HRU"
            )
        if _kept(cache_dir, "basin_wb_aa", model) is None:
            raise ModelBalanceUnavailableError(
                f"the runs of {label} kept no average annual water balance (hru_wb or basin_wb "
                "on the Run screen): no balance to show"
            )
        # The basin's row stands for every HRU: their area-weighted mean is that row.
        for field, stem in _BASIN:
            found = _kept(cache_dir, stem, model)
            if found is None or found.empty:
                tables[field] = None
                continue
            row = found.drop(columns=["name"]).iloc[[0]]
            frame = pd.concat([row] * len(hru_ids), ignore_index=True)
            frame["unit"] = list(hru_ids.values())
            tables[field] = frame
        tables["aquifer_aa"] = None
        note = "the basin's balance kept by the runs (no aquifer terms)"
    swapped = project.model_copy(
        update={
            "outputs": outputs.model_copy(update=tables)
        }  # the model's mean in place of the run's
    )
    result = balance(swapped, scope, ident, carbon_tables={})
    mean = "its run" if runs is None else f"the mean of its {runs} runs"
    return replace(
        result,
        notes=(
            f"{label}: {mean}, from {note}. The runs keep no carbon output.",
            *result.notes,
        ),
    )


__all__ = ["ModelBalanceUnavailableError", "model_balance"]
