"""Evapotranspiration by landscape unit (LSU): the observed ET imported on Home and the comparison.

The observed ET file (:mod:`swatplus_studio.observed.et`, one row per LSU and
month, as the Weather Extractor writes it) is imported into the project's
``swatplus_studio_v1/observed/et/``: ``et_lsu.csv`` keeps the months of one source
(``lsu,date,et_mm``) for the LSUs the project has, and ``et_lsu.json``
what was imported (:class:`EtImportVM`). The Calibration screen's ET
criterion reads that file.

:func:`et_comparison` sets the simulated monthly ET of every LSU
(``lsunit_wb_mon``, the month's total in mm, whose ``gis_id`` is the
LSUID) against the observed one (``GET /api/et``): per LSU the mean
monthly ET of each calendar month, the mean month and the bias of the
simulated mean over the months both series have; the median of the
absolute biases is the calibration's ``e_ET``. When an LSU has no month
in common, each curve is drawn over its own years.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal

import numpy as np
import pandas as pd

from swatplus_studio.api.models import (
    EtComparisonVM,
    EtImportVM,
    EtLsuVM,
    EtPointVM,
    EtSeriesListVM,
    EtSeriesVM,
)
from swatplus_studio.observed.et import et_sources, read_et_lsu
from swatplus_studio.project_state import project_et_dir

if TYPE_CHECKING:
    from swatplus_studio.parser.basin_graph import BasinGraph
    from swatplus_studio.parser.txtinout import TxtInOutProject

ET_FILE: Final = "et_lsu.csv"
ET_RECORD: Final = "et_lsu.json"
_UNMATCHED_SHOWN: Final = 20
Landscape = Literal["floodplain", "upslope", "whole", "unknown"]


def project_lsus(project: TxtInOutProject) -> dict[int, tuple[str, float]]:
    """The project's LSUs: LSUID (``rout_unit.con`` ``gis_id``) -> name and area in ha."""
    con = project.rout_unit_con
    if con is None:
        return {}
    return {row.gis_id: (row.name, row.area) for row in con.rows}


def import_et(
    txtinout: Path, path: Path, lsus: Collection[int], *, source: str | None = None
) -> EtImportVM:
    """Read an observed ET file and keep, in the project, the months of one source for its LSUs.

    ``source`` names the dataset (``modis``, ``openet``, ``et``); without it
    the file's first one is taken. Raises ``ValueError`` (or
    :class:`~swatplus_studio.observed.ObservedDataError`) when the file has no
    such source or none of its LSUs is one of ``lsus``.
    """
    path = Path(path)
    sources = et_sources(path)
    names = [s.name for s in sources]
    chosen = sources[0] if source is None else next((s for s in sources if s.name == source), None)
    if chosen is None:
        raise ValueError(f"{path} has no {source!r} ET; it has {', '.join(names)}")
    table = read_et_lsu(path, value=chosen.value, coverage=chosen.coverage)
    known = set(lsus)
    found = set(int(u) for u in table["lsu"].unique())
    unmatched = sorted(found - known)
    kept = table[table["lsu"].isin(known)]
    if kept.empty:
        some = ", ".join(str(u) for u in unmatched[:5])
        raise ValueError(
            f"none of the {len(found)} LSUs of {path.name} (such as {some}) is an LSU of this "
            "project: the lsu column must hold the LSUID of the QSWAT+ LSU shapefile, the "
            "rout_unit.con gis_id"
        )
    folder = project_et_dir(txtinout)
    folder.mkdir(parents=True, exist_ok=True)
    out = kept.sort_values(["lsu", "month"])
    pd.DataFrame(
        {"lsu": out["lsu"], "date": out["month"].dt.strftime("%Y-%m-%d"), "et_mm": out["et_mm"]}
    ).to_csv(folder / ET_FILE, index=False)
    record = EtImportVM(
        file=str(path),
        source=chosen.name,
        value_column=chosen.value,
        coverage_column=chosen.coverage,
        sources=tuple(names),
        lsus=int(kept["lsu"].nunique()),
        project_lsus=len(known),
        unmatched=tuple(unmatched[:_UNMATCHED_SHOWN]),
        unmatched_count=len(unmatched),
        months=len(kept),
        first_month=kept["month"].min().date().isoformat(),
        last_month=kept["month"].max().date().isoformat(),
        imported=datetime.now(UTC).isoformat(timespec="seconds"),
    )
    (folder / ET_RECORD).write_text(record.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return record


def read_et_import(txtinout: Path) -> EtImportVM | None:
    """What the project's observed ET holds, or None when none was imported."""
    folder = project_et_dir(txtinout)
    if not (folder / ET_FILE).is_file() or not (folder / ET_RECORD).is_file():
        return None
    try:
        return EtImportVM.model_validate_json((folder / ET_RECORD).read_text(encoding="utf-8"))
    except ValueError:
        return None


def observed_et_file(txtinout: Path) -> Path | None:
    """The project's observed ET (``lsu,date,et_mm``), or None."""
    return project_et_dir(txtinout) / ET_FILE if read_et_import(txtinout) else None


def clear_et(txtinout: Path) -> None:
    """Remove the project's observed ET."""
    folder = project_et_dir(txtinout)
    for name in (ET_FILE, ET_RECORD):
        (folder / name).unlink(missing_ok=True)


def simulated_et(project: TxtInOutProject) -> tuple[pd.DataFrame, bool | None] | None:
    """Monthly ET of every LSU (``lsu``, ``month`` first day, ``et_mm``), or None without the file."""
    series = project.series.get("lsunit_wb_mon")
    if series is None or "et" not in series.columns:
        return None
    rows = series.query(variables=["et"], objects=series.objects_present())
    month = rows["date"].dt.to_period("M").dt.to_timestamp()
    table = pd.DataFrame(
        {"lsu": rows["gis_id"].astype(int), "month": month, "et_mm": rows["et"].astype(float)}
    )
    return table, series.listed_in_files_out


def read_observed_et(txtinout: Path) -> pd.DataFrame | None:
    """The project's observed ET as ``lsu``, ``month``, ``et_mm``, or None."""
    path = observed_et_file(txtinout)
    if path is None:
        return None
    table = pd.read_csv(path, dtype={"lsu": int, "et_mm": float})
    return pd.DataFrame(
        {"lsu": table["lsu"], "month": pd.to_datetime(table["date"]), "et_mm": table["et_mm"]}
    )


def et_comparison(
    simulated: pd.DataFrame,
    observed: pd.DataFrame | None,
    *,
    record: EtImportVM | None,
    listed_in_files_out: bool | None,
    lsus: dict[int, tuple[str, float]],
    graph: BasinGraph | None = None,
) -> EtComparisonVM:
    """The simulated against the observed ET of every LSU (see the module docstring)."""
    units = {u.gis_id: u for u in graph.routing_units.values()} if graph is not None else {}
    obs_by = dict(tuple(observed.groupby("lsu"))) if observed is not None else {}
    rows = []
    for lsu, sim in simulated.groupby("lsu"):
        lsu = int(lsu)
        sim_s = sim.set_index("month")["et_mm"]
        obs = obs_by.get(lsu)
        obs_s = None if obs is None else obs.set_index("month")["et_mm"]
        both = (
            pd.concat({"sim": sim_s, "obs": obs_s}, axis=1, join="inner").dropna()
            if obs_s is not None
            else None
        )
        paired = 0 if both is None else len(both)
        if paired:
            assert both is not None
            sim_basis, obs_basis = both["sim"], both["obs"]
        else:
            sim_basis, obs_basis = sim_s, obs_s
        mean_obs = None if obs_basis is None else float(obs_basis.mean())
        bias = None
        if paired and mean_obs:
            bias = round((float(sim_basis.mean()) - mean_obs) / mean_obs, 4)
        name, area_ha = lsus.get(lsu, (f"lsu {lsu}", float("nan")))
        unit = units.get(lsu)
        rows.append(
            EtLsuVM(
                lsu=lsu,
                name=name,
                channel=None if unit is None else unit.channel,
                subbasin=None if unit is None else unit.subbasin,
                landscape=_landscape(lsu),
                area_km2=None if np.isnan(area_ha) else round(area_ha / 100, 3),
                seasonal_sim=_seasonal(sim_basis),
                seasonal_obs=None if obs_basis is None else _seasonal(obs_basis),
                mean_sim=_round(float(sim_basis.mean())),
                mean_obs=_round(mean_obs),
                paired_months=paired,
                bias=bias,
            )
        )
    rows.sort(key=lambda r: (r.mean_obs is None, -(r.area_km2 or 0), r.lsu))
    biases = [abs(r.bias) for r in rows if r.bias is not None]
    months = simulated["month"]
    common = sorted(set(months) & set(observed["month"])) if observed is not None else []
    return EtComparisonVM(
        source="lsunit_wb_mon",
        listed_in_files_out=listed_in_files_out,
        sim_first_month=months.min().date().isoformat(),
        sim_last_month=months.max().date().isoformat(),
        observed=record,
        common_first_month=common[0].date().isoformat() if common else None,
        common_last_month=common[-1].date().isoformat() if common else None,
        median_abs_bias=round(float(np.median(biases)), 4) if biases else None,
        lsus=tuple(rows),
    )


def et_series(
    simulated: pd.DataFrame, observed: pd.DataFrame | None, lsus: Sequence[int]
) -> EtSeriesListVM:
    """Month by month, the simulated and observed ET of some LSUs (``GET /api/et/series``)."""
    out = []
    for lsu in lsus:
        sim = simulated[simulated["lsu"] == lsu].set_index("month")["et_mm"]
        obs = (
            observed[observed["lsu"] == lsu].set_index("month")["et_mm"]
            if observed is not None
            else pd.Series(dtype=float)
        )
        if sim.empty and obs.empty:
            raise KeyError(f"no LSU {lsu} in the outputs or the observed ET")
        both = pd.concat({"sim": sim, "obs": obs}, axis=1).sort_index()
        out.append(
            EtSeriesVM(
                lsu=int(lsu),
                points=tuple(
                    EtPointVM(date=m.date().isoformat(), sim=_round(s), obs=_round(o))
                    for m, s, o in zip(both.index, both["sim"], both["obs"], strict=True)
                ),
            )
        )
    return EtSeriesListVM(series=tuple(out))


def _seasonal(values: pd.Series) -> tuple[float | None, ...]:
    by_month = values.groupby(pd.DatetimeIndex(values.index).month).mean()
    return tuple(_round(by_month.get(m)) for m in range(1, 13))


def _landscape(lsu: int) -> Landscape:
    """QSWAT+ numbers an LSU ``channel * 10 + 1`` (floodplain), ``+ 2`` (upslope), ``+ 0`` (whole)."""
    return {0: "whole", 1: "floodplain", 2: "upslope"}.get(lsu % 10, "unknown")  # type: ignore[return-value]


def _round(value: float | None) -> float | None:
    if value is None or not np.isfinite(value):
        return None
    return round(float(value), 2)


__all__ = [
    "ET_FILE",
    "ET_RECORD",
    "clear_et",
    "et_comparison",
    "et_series",
    "import_et",
    "observed_et_file",
    "project_lsus",
    "read_et_import",
    "read_observed_et",
    "simulated_et",
]
