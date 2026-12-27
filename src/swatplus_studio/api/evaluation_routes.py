"""The Evaluation's routes of a project app: the fit at the gauges, balances, outputs, LAI, ET.

The metrics, a calibrated model's band factors and the hydrograph's calendar
are computed here, in Python; the UI only shows them. Each route reads the
project's outputs once and keeps the result as long as the project app lives.
"""

from __future__ import annotations

import functools
import threading
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import pandas as pd
from fastapi import FastAPI
from fastapi.responses import JSONResponse

from swatplus_studio.api.adapters import (
    to_gauge_fit_vms,
    to_hydrograph_points,
    to_simulated_points,
)
from swatplus_studio.api.balance import to_balance_options_vm, to_balance_vm
from swatplus_studio.api.common import (
    no_observed,
)
from swatplus_studio.api.et import (
    et_comparison,
    et_series,
    project_lsus,
    read_et_import,
    read_observed_et,
    simulated_et,
)
from swatplus_studio.api.lai import to_lai_curves_vm
from swatplus_studio.api.models import (
    BalanceOptionsVM,
    BalanceViewVM,
    GaugeFitVM,
    LaiCurvesVM,
)
from swatplus_studio.api.outputs import output_files, output_series
from swatplus_studio.calibration.postprocess import (
    read_band,
    read_models,
)
from swatplus_studio.metrics import balance as metrics_balance
from swatplus_studio.metrics import band_factors
from swatplus_studio.metrics.model_balance import ModelBalanceUnavailableError, model_balance
from swatplus_studio.metrics.vegetation import lai_curves
from swatplus_studio.observed import (
    AlignedPairs,
    Gauge,
    GaugeIndex,
    Timestep,
    check_channels,
    project_gauge_fits,
    project_gauge_pairs,
    project_gauge_simulated,
)
from swatplus_studio.observed.align import align_series
from swatplus_studio.observed.evaluate import gauge_fits as score_gauges
from swatplus_studio.parser.basin_graph import BasinGraph
from swatplus_studio.parser.outputs.series import series_cache_dir
from swatplus_studio.parser.txtinout import TxtInOutProject
from swatplus_studio.validation import VALIDATED_PREFIX, labelled

if TYPE_CHECKING:
    import pandas as pd


_TIMESTEPS: tuple[Literal["daily", "monthly"], ...] = ("daily", "monthly")


def register_evaluation_routes(
    app: FastAPI,
    *,
    project: TxtInOutProject,
    project_path: Path,
    series_lock: threading.Lock,
    basin_graph: Callable[[], BasinGraph | None],
) -> None:
    """Add the Evaluation's routes to a project's ``app``.

    ``series_lock`` keeps two requests from converting the same output to
    parquet at once; ``basin_graph`` is the project's (cached by its app).
    """

    @functools.cache
    def gauge_fits() -> list[GaugeFitVM]:
        return to_gauge_fit_vms(
            project_gauge_fits(project, project.observed, timestep=step) for step in _TIMESTEPS
        )

    def model_flow(model: str, timestep: str) -> pd.DataFrame | None:
        """A calibrated model's band at ``timestep``, or None when it has none."""
        return read_band(series_cache_dir(project_path), model, timestep)

    def banded_pairs(
        gauge: Gauge, band: pd.DataFrame, names: Mapping[str, str], timestep: Timestep
    ) -> tuple[AlignedPairs, pd.DataFrame] | None:
        """A gauge paired with a calibrated model's mean flow, and the model's rows at it.

        None when the model has no flow at the gauge's channel or the gauge
        no file at ``timestep``, or when the two do not overlap.
        """
        rows = band[band["name"] == names.get(gauge.code)].set_index("date")
        has_file = gauge.daily_file if timestep == "daily" else gauge.monthly_file
        if rows.empty or has_file is None:
            return None
        try:
            paired = align_series(gauge.read_series(timestep), rows["flo_out"], timestep=timestep)
        except ValueError:
            return None
        return paired, rows

    def band_fields(
        gauge: Gauge | None, band: pd.DataFrame | None, names: Mapping[str, str], step: Timestep
    ) -> dict[str, Any]:
        """The p-factor and r-factor of a calibrated model at a gauge, over its common window."""
        if band is None:
            return {"band_note": f"the calibrated model has no {step} flow"}
        paired = None if gauge is None else banded_pairs(gauge, band, names, step)
        if paired is None:
            return {"band_note": "the calibrated model has no band at this gauge"}
        pairs, rows = paired
        when = pairs.pairs.index
        factors = band_factors(
            pairs.pairs["obs"],
            rows["flo_out_p025"].reindex(when),
            rows["flo_out_p975"].reindex(when),
        )
        return {
            "p_factor": factors.p_factor,
            "r_factor": factors.r_factor,
            "band_note": factors.note,
        }

    def model_fits(model: str) -> list[GaugeFitVM]:
        """The gauges scored against a calibrated model's mean flow (the accepted sets' mean).

        Each row adds the band's p-factor and r-factor, computed here once
        over the gauge's common window (the screen no longer computes them).
        """
        index: GaugeIndex = project.observed
        channels = check_channels(index.gauges, project)
        bands = {step: model_flow(model, step) for step in _TIMESTEPS}
        reports = []
        for step in _TIMESTEPS:
            band = bands[step]
            simulated = (
                pd.DataFrame(index=pd.DatetimeIndex([], name="date"))
                if band is None
                else band.pivot_table(index="date", columns="name", values="flo_out")
            )
            reports.append(
                score_gauges(index, channels, simulated, timestep=step, simulated_source=model)
            )
        by_code = {g.code: g for g in index.gauges}
        return [
            vm.model_copy(
                update=band_fields(
                    by_code.get(vm.code), bands[vm.timestep], channels.names, vm.timestep
                )
            )
            for vm in to_gauge_fit_vms(reports)
        ]

    @app.get("/api/gauges")
    def _gauges(source: str = "last") -> JSONResponse:
        if project.observed is None:
            return no_observed("/api/gauges")
        with series_lock:
            fits = gauge_fits() if source == "last" else model_fits(source)
        return JSONResponse(content=[vm.model_dump(by_alias=True) for vm in fits])

    @app.get("/api/hydrograph")
    def _hydrograph(
        gauge: str | None = None,
        timestep: Literal["daily", "monthly"] = "monthly",
        source: str = "last",
    ) -> JSONResponse:
        """Observed and simulated flow of a gauge; a calibrated model adds its 95 % band."""
        if project.observed is None:
            return no_observed("/api/hydrograph")
        index: GaugeIndex = project.observed
        candidates = [g for g in index.gauges if gauge is None or g.code == gauge]
        if not candidates:
            return JSONResponse(status_code=404, content={"detail": f"unknown gauge {gauge!r}"})
        if source != "last":
            band = model_flow(source, timestep)
            if band is None:
                detail = f"no calibrated model {source!r} with {timestep} flow"
                return JSONResponse(status_code=404, content={"detail": detail})
            names = check_channels(candidates, project).names
            for candidate in candidates:
                paired = banded_pairs(candidate, band, names, timestep)
                if paired is None:
                    continue
                model_pairs, rows = paired
                points = to_hydrograph_points(
                    model_pairs, low=rows["flo_out_p025"], high=rows["flo_out_p975"]
                )
                return JSONResponse(content=points)
        with series_lock:
            for candidate in candidates if source == "last" else ():
                pairs = project_gauge_pairs(project, candidate, timestep=timestep)
                if pairs is not None:
                    return JSONResponse(content=to_hydrograph_points(pairs))
            # A named gauge with no observed value in the run's period: its
            # channel's simulated flow alone, every observed value null.
            if source == "last" and gauge is not None:
                flow = project_gauge_simulated(project, candidates[0], timestep=timestep)
                if flow is not None:
                    return JSONResponse(content=to_simulated_points(flow))
        which = "any gauge" if gauge is None else f"gauge {gauge}"
        return JSONResponse(
            status_code=404,
            content={"detail": f"no {timestep} observed and simulated flow to pair for {which}"},
        )

    def model_metas() -> list[dict[str, Any]]:
        """The calibrated models, then the validated ones, newest first (their ``.json``)."""
        cache = series_cache_dir(project_path)
        return read_models(cache) + labelled(read_models(cache, VALIDATED_PREFIX))

    @app.get("/api/evaluation/sources")
    def _evaluation_sources() -> JSONResponse:
        """What the Evaluation can show: the last run, each calibrated and each validated model."""
        return JSONResponse(
            content=[{"id": "last", "label": "Last run (Run SWAT+)", "accepted": None}]
            + [
                {"id": m["id"], "label": m["label"], "accepted": m.get("accepted")}
                for m in model_metas()
            ]
        )

    def _no_hru_outputs(path: str) -> JSONResponse | None:
        if project.outputs.hru_wb_aa is None:
            detail = f"{path} needs the HRU average annual outputs of a run (hru_wb_aa.txt)."
            return JSONResponse(status_code=501, content={"detail": detail})
        return None

    @functools.cache
    def balance_options() -> BalanceOptionsVM:
        return to_balance_options_vm(*metrics_balance.balance_options(project))

    @functools.cache
    def carbon_tables() -> dict[str, Any]:
        return metrics_balance.read_hru_carbon(Path(project.outputs.folder))

    @functools.lru_cache(maxsize=64)
    def balance_view(scope: Literal["basin", "subbasin", "hru"], ident: str) -> BalanceViewVM:
        result = metrics_balance.balance(project, scope, ident, carbon_tables=carbon_tables())
        return to_balance_vm(result)

    @app.get("/api/balance/options")
    def _balance_options() -> JSONResponse:
        missing = _no_hru_outputs("/api/balance/options")
        if missing is not None:
            return missing
        return JSONResponse(content=balance_options().model_dump(by_alias=True))

    @app.get("/api/balance")
    def _balance(
        scope: Literal["basin", "subbasin", "hru"] = "basin",
        id: str = "basin",
        source: str = "last",
    ) -> JSONResponse:
        if source != "last":
            meta = next((m for m in model_metas() if m["id"] == source), None)
            if meta is None:
                return JSONResponse(
                    status_code=404,
                    content={"detail": f"no calibrated or validated model {source!r}"},
                )
            try:
                result = model_balance(
                    project,
                    series_cache_dir(project_path),
                    source,
                    str(meta.get("label", source)),
                    meta.get("accepted"),
                    scope,
                    id,
                )
            except ModelBalanceUnavailableError as exc:
                return JSONResponse(status_code=501, content={"detail": str(exc)})
            except (KeyError, ValueError) as exc:
                return JSONResponse(status_code=404, content={"detail": str(exc).strip("'\"")})
            return JSONResponse(content=to_balance_vm(result).model_dump(by_alias=True))
        missing = _no_hru_outputs("/api/balance")
        if missing is not None:
            return missing
        try:
            view = balance_view(scope, id)
        except (KeyError, ValueError) as exc:
            return JSONResponse(status_code=404, content={"detail": str(exc).strip("'\"")})
        return JSONResponse(content=view.model_dump(by_alias=True))

    @functools.cache
    def lai_view() -> LaiCurvesVM | None:
        curves = lai_curves(project)
        return None if curves is None else to_lai_curves_vm(curves)

    @app.get("/api/outputs")
    def _outputs() -> JSONResponse:
        """The output files to plot, with their variables and objects."""
        return JSONResponse(content=output_files(project))

    @app.get("/api/outputs/series")
    def _output_series(file: str, variable: str, objects: str) -> JSONResponse:
        """One variable of some objects (comma-separated) of one output file."""
        try:
            with series_lock:  # the first request of a file converts it to parquet
                rows = output_series(project, file, variable, objects.split(","))
        except ValueError as exc:
            return JSONResponse(status_code=422, content={"detail": str(exc)})
        return JSONResponse(content=rows)

    @app.get("/api/lai")
    def _lai() -> JSONResponse:
        with series_lock:  # the first request converts hru_pw_mon to parquet
            view = lai_view()
        if view is None:
            detail = (
                "/api/lai needs the HRU plant outputs by month (hru_pw_mon.txt) or by day: "
                "set the print.prt hru_pw monthly flag and run SWAT+ again."
            )
            return JSONResponse(status_code=501, content={"detail": detail})
        return JSONResponse(content=view.model_dump(by_alias=True))

    @functools.cache
    def lsu_et() -> tuple[pd.DataFrame, bool | None] | None:
        return simulated_et(project)

    def _no_lsu_outputs(path: str) -> JSONResponse:
        detail = (
            f"{path} needs the landscape unit water balance by month (lsunit_wb_mon.txt): "
            "set the print.prt lsunit_wb monthly flag and run SWAT+ again."
        )
        return JSONResponse(status_code=501, content={"detail": detail})

    @app.get("/api/et")
    def _et() -> JSONResponse:
        """Simulated against observed monthly ET by landscape unit (LSU)."""
        with series_lock:  # the first request converts lsunit_wb_mon to parquet
            simulated = lsu_et()
        if simulated is None:
            return _no_lsu_outputs("/api/et")
        table, listed = simulated
        view = et_comparison(
            table,
            read_observed_et(project_path),
            record=read_et_import(project_path),
            listed_in_files_out=listed,
            lsus=project_lsus(project),
            graph=basin_graph(),
        )
        return JSONResponse(content=view.model_dump(by_alias=True))

    @app.get("/api/et/series")
    def _et_series(lsus: str) -> JSONResponse:
        """Month by month, the simulated and observed ET of some LSUs (``lsus=11,12``)."""
        try:
            wanted = [int(t) for t in lsus.split(",") if t.strip()]
        except ValueError:
            return JSONResponse(status_code=422, content={"detail": "lsus: LSUIDs, as in 11,12"})
        if not wanted or len(wanted) > 12:
            return JSONResponse(status_code=422, content={"detail": "lsus: 1 to 12 LSUIDs"})
        with series_lock:
            simulated = lsu_et()
        if simulated is None:
            return _no_lsu_outputs("/api/et/series")
        try:
            view = et_series(simulated[0], read_observed_et(project_path), wanted)
        except KeyError as exc:
            return JSONResponse(status_code=404, content={"detail": str(exc).strip("'\"")})
        return JSONResponse(content=view.model_dump(by_alias=True))
