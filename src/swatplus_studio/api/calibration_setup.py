"""The calibration set up on the Calibration screen (``/api/calibration/setup``).

The screen's first three steps are kept per project in
``swatplus_studio_v1/app/settings/calibration_setup.json``: what each observed station is used
for (the water volume RC, the fit NSE / KGE, the baseflow BFI), which
criteria are on, the period compared and the parameters of each scale.
The stations themselves are the project's observed stations, imported
and paired on Home (``swatplus_studio_v1/observed/streamflow``): the setup keeps their roles
by station code, so a station imported later shows with none and one left
out drops out.

* :func:`setup_view` gives the screen the stations with their channel and
  position, whether the channel is a subbasin outlet (the baseflow index
  needs one) and their observed baseflow index over the period compared,
  with the standard parameters ticked until the user changes them.
* :func:`plan_view` gives the six blocks of a calibration not started yet.
* :func:`build_config` gives the
  :class:`~swatplus_studio.calibration.config.CalibrationConfig` a block runs
  with: three iterations (annual, monthly, daily), each a Morris screening
  and a calibration, with the method values of Settings
  (:mod:`swatplus_studio.api.calibration_options`); :func:`keep_started`
  keeps what the blocks that ran used.

The calibration runs in ``swatplus_studio_v1/runs/calibration/v<N>`` (:func:`app_root`); the
stations' observed BFI is kept in ``swatplus_studio_v1/observed/bfi/bfi_proxy.csv``.
"""

from __future__ import annotations

import functools
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Final, Literal

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from swatplus_studio.api.calibration_options import MethodValues
from swatplus_studio.api.et import read_et_import
from swatplus_studio.api.models import (
    BlockParameterVM,
    CalibrationBlockVM,
    CalibrationGaugesVM,
    CalibrationSettingsVM,
    CalibrationViewVM,
    CalibrationWindowVM,
    SensitivityBlockVM,
    SensitivitySettingsVM,
)
from swatplus_studio.calibration import morris
from swatplus_studio.calibration.config import (
    CalibrationConfig,
    GaugeConfig,
    IterationConfig,
    MorrisSettings,
    ObservedConfig,
    SimulationYears,
    Window,
)
from swatplus_studio.metrics.signatures import observed_bfi
from swatplus_studio.observed.gauges import ChannelPosition, Gauge, GaugeIndex
from swatplus_studio.observed.series import read_observed_series
from swatplus_studio.parser.basin_graph import BasinGraph
from swatplus_studio.parser.txtinout import TxtInOutProject
from swatplus_studio.project_state import (
    project_bfi_dir,
    project_calibration_runs_dir,
    project_settings_dir,
)
from swatplus_studio.runner.calibration_cal import ChangeType
from swatplus_studio.runner.engine import default_workers, next_batch_dir
from swatplus_studio.runner.sampling import ParameterRange

__all__ = [
    "APP_NAME",
    "SCALES",
    "CalibrationSetupView",
    "SetupRequest",
    "StoredSetup",
    "app_root",
    "build_config",
    "build_iterations",
    "keep_started",
    "new_app_root",
    "parameter_catalog",
    "plan_view",
    "read_setup",
    "setup_issues",
    "setup_view",
    "standard_range",
    "used_gauges",
    "write_flow_file",
    "write_setup",
]

Scale = Literal["annual", "monthly", "daily"]
SCALES: Final[tuple[Scale, ...]] = ("annual", "monthly", "daily")
ITERATION: Final[dict[Scale, str]] = {
    "annual": "iteration1",
    "monthly": "iteration2",
    "daily": "iteration3",
}
APP_NAME: Final = "app"
SEED: Final = 123
SETUP_FILE: Final = "calibration_setup.json"
FLOW_FILE: Final = "observed_flow.csv"
ET_FILE: Final = "observed_et.csv"

# The standard parameters of each scale (HMSCal's, as in the thesis
# calibration of the Uruguay basin): name, change, starting range, label.
_STANDARD: Final[dict[Scale, tuple[tuple[str, ChangeType, float, float, str | None], ...]]] = {
    "annual": (
        ("cn2", "pctchg", -25, 25, None),
        ("awc", "pctchg", -25, 25, None),
        ("esco", "absval", 0.01, 1, None),
        ("epco", "absval", 0.01, 1, None),
        ("perco", "absval", 0.01, 1, None),
        ("canmx", "absval", 0, 10, None),
        ("latq_co", "absval", 0.01, 1, None),
        ("petco", "absval", 0.8, 1.2, None),
        ("revap_co", "absval", 0.02, 0.2, None),
        ("cn3_swf", "absval", 0, 1, None),
        ("flo_min", "absval", 0, 3, None),
        ("bf_max", "absval", 0.1, 1.5, None),
        ("revap_min", "absval", 0, 2, None),
        ("alpha", "absval", 0.001, 0.3, "alpha_bf"),
    ),
    "monthly": (),
    "daily": (
        ("surlag", "absval", 1, 24, None),
        ("lat_ttime", "absval", 0.5, 180, None),
        ("chn", "absval", 0.02, 0.07, None),
        ("ovn", "pctchg", -50, 50, None),
    ),
}

# Morris class of each Settings narrowing interval.
_NARROWING_GROUP: Final = {
    "high_interaction": morris.HIGH_INTERACTION,
    "high": morris.HIGH,
    "low": morris.LOW,
    "not_screened": morris.NOT_SCREENED,
}


class _Model(BaseModel):
    model_config = ConfigDict(
        frozen=True, extra="ignore", alias_generator=to_camel, populate_by_name=True
    )


class SetupParameter(_Model):
    """A parameter tested at one scale and its starting range."""

    key: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=64)
    obj_type: str = Field(max_length=32)
    change: ChangeType
    min: float
    max: float
    abs_min: float
    abs_max: float
    units: str | None = None
    active: bool = True
    origin: Literal["standard", "added"] = "standard"


class ScaleSetup(_Model):
    """The parameters first tested at a scale, and the carried ones it leaves out."""

    own: tuple[SetupParameter, ...] = ()
    dropped: tuple[str, ...] = ()


class Roles(_Model):
    rc: bool = False
    fit: bool = False
    bfi: bool = False


class SetupCriteria(_Model):
    """The criteria switched on; the water volume (RC) is always scored."""

    fit: bool = True
    bfi: bool = True
    et: bool = False


class Period(_Model):
    start: date
    end: date


class StoredSetup(_Model):
    """What ``calibration_setup.json`` keeps; what is missing takes its default."""

    roles: dict[str, Roles] = Field(default_factory=dict)
    criteria: SetupCriteria = Field(default_factory=SetupCriteria)
    window: Period | None = None
    # The calibration's warm-up years; None: the Run screen's.
    warmup_years: int | None = Field(default=None, ge=0, le=50)
    scales: dict[Scale, ScaleSetup] | None = None
    # The user asked for a new calibration: the screen shows the plan again
    # and the next block starts in a new folder, which resets this.
    new_calibration: bool = False


class SetupStation(_Model):
    code: str
    name: str | None
    channel_id: int
    channel_name: str
    position: ChannelPosition
    area_km2: float | None
    first_date: date
    last_date: date
    subbasin_outlet: bool
    # the model's drainage area at the channel, and the floodplain aquifers
    # draining to it (whose discharge is the simulated baseflow there)
    catchment_km2: float
    aquifers: int
    observed_bfi: float | None
    rc: bool
    fit: bool
    bfi: bool


class EtData(_Model):
    """The observed ET imported on Home: monthly, by landscape unit (LSU)."""

    file: str
    source: str
    lsus: int
    first_date: date
    last_date: date


class CalibrationSetupView(_Model):
    """The setup as the screen shows it (``GET /api/calibration/setup``)."""

    stations: tuple[SetupStation, ...]
    criteria: SetupCriteria
    et: EtData | None
    window: Period
    # The days the Run screen's model run prints (time.sim after the warm-up
    # years of print.prt).
    printed: Period | None = None
    # The calibration's warm-up: its runs simulate from that many years before
    # the period compared to its end, inside the Run screen's period (``run``).
    warmup_years: int = 0
    run: Period | None = None
    scales: dict[Scale, ScaleSetup]

    @property
    def simulated(self) -> tuple[int, int]:
        """The first and last year the calibration's runs simulate (the warm-up included)."""
        return self.window.start.year - self.warmup_years, self.window.end.year


class _StationRoles(_Model):
    code: str
    rc: bool = False
    fit: bool = False
    bfi: bool = False


class SetupRequest(_Model):
    """Body of ``POST /api/calibration/setup``: the screen's setup (station details are ignored)."""

    stations: tuple[_StationRoles, ...] = ()
    criteria: SetupCriteria
    window: Period
    warmup_years: int | None = Field(default=None, ge=0, le=50)
    scales: dict[Scale, ScaleSetup]

    def stored(self, *, new_calibration: bool = False) -> StoredSetup:
        return StoredSetup(
            roles={s.code: Roles(rc=s.rc, fit=s.fit, bfi=s.bfi) for s in self.stations},
            criteria=self.criteria,
            window=self.window,
            warmup_years=self.warmup_years,
            scales=self.scales,
            new_calibration=new_calibration,
        )


# --- storage ----------------------------------------------------------------------------


def _setup_file(txtinout: Path) -> Path:
    return project_settings_dir(txtinout) / SETUP_FILE


def read_setup(txtinout: Path) -> StoredSetup:
    """The project's setup; the defaults when none was saved or the file is unreadable."""
    try:
        text = _setup_file(txtinout).read_text(encoding="utf-8")
        return StoredSetup.model_validate(json.loads(text))
    except (OSError, ValueError):  # a pydantic ValidationError is a ValueError
        return StoredSetup()


def write_setup(txtinout: Path, setup: StoredSetup) -> None:
    path = _setup_file(txtinout)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = setup.model_dump_json(by_alias=True, indent=2)
    path.write_text(payload + "\n", encoding="utf-8")


# --- the project's stations ---------------------------------------------------------------


@dataclass(frozen=True)
class _Station:
    gauge: Gauge
    name: str | None
    channel_name: str
    area_km2: float | None
    first_date: date
    last_date: date
    subbasin_outlet: bool
    catchment_ha: float
    aquifers: int


def _float(text: str | None) -> float | None:
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _stations(project: TxtInOutProject, graph: BasinGraph | None) -> list[_Station]:
    """The project's observed stations paired with a channel, with what the setup shows of them."""
    index: GaugeIndex | None = project.observed
    if index is None:
        return []
    rows = []
    for gauge in index.gauges:
        if gauge.extra.get("match") == "excluded":
            continue
        channel = gauge.channel_id
        known = graph is not None and channel in graph.channels
        first, last = gauge.first_date, gauge.last_date
        if first is None or last is None:
            try:
                first, last = _record(gauge)
            except (OSError, ValueError):
                continue  # no readable daily flow: nothing to calibrate against
        area = _float(gauge.extra.get("area_km2"))
        if area is None and gauge.bfi is not None:
            area = gauge.bfi.area_km2
        rows.append(
            _Station(
                gauge=gauge,
                name=gauge.extra.get("station_name") or None,
                channel_name=graph.channels[channel].name
                if graph is not None and known
                else gauge.channel_name,
                area_km2=area,
                first_date=first,
                last_date=last,
                subbasin_outlet=bool(
                    graph is not None and known and graph.is_subbasin_outlet(channel)
                ),
                catchment_ha=graph.catchment(channel).area_ha
                if graph is not None and known
                else 0.0,
                aquifers=len(graph.catchment(channel).floodplain_aquifers)
                if graph is not None and known
                else 0,
            )
        )
    return rows


def _record(gauge: Gauge) -> tuple[date, date]:
    """First and last day with a flow in the gauge's daily file."""
    flow = _daily(gauge).dropna()
    if flow.empty:
        raise ValueError(f"station {gauge.code} has no observed daily flow")
    return flow.index[0].date(), flow.index[-1].date()


def _daily(gauge: Gauge) -> pd.Series:
    path = gauge.file_for("daily")
    if path is None:
        raise ValueError(f"station {gauge.code} has no daily file")
    return _read_daily(str(path), path.stat().st_mtime_ns)


@functools.lru_cache(maxsize=64)
def _read_daily(path: str, mtime_ns: int) -> pd.Series:
    del mtime_ns  # part of the cache key: a new import is read again
    return read_observed_series(Path(path), "daily").flow


@functools.lru_cache(maxsize=256)
def _bfi(path: str, mtime_ns: int, start: date, end: date) -> float | None:
    flow = _read_daily(path, mtime_ns)
    try:
        return round(
            observed_bfi(flow.loc[pd.Timestamp(start) : pd.Timestamp(end)].to_numpy()).bfi, 4
        )
    except ValueError:  # too few days, or no flow, in the period
        return None


def _observed_bfi(station: _Station, window: Period) -> float | None:
    path = station.gauge.file_for("daily")
    if not station.subbasin_outlet or path is None:
        return None
    try:
        return _bfi(str(path), path.stat().st_mtime_ns, window.start, window.end)
    except (OSError, ValueError):
        return None


def _default_roles(stations: Sequence[_Station]) -> dict[str, Roles]:
    """RC and fit at the station draining the most, BFI at the others on subbasin outlets."""
    if not stations:
        return {}
    main = max(stations, key=lambda s: (s.catchment_ha, s.area_km2 or 0.0))
    alone = len(stations) == 1
    return {
        s.gauge.code: Roles(
            rc=s is main,
            fit=s is main,
            bfi=s.subbasin_outlet and (alone or s is not main),
        )
        for s in stations
    }


def _printed_period(txtinout: Path) -> Period | None:
    """The days the model simulates and prints: ``time.sim`` after the warm-up of ``print.prt``."""
    from swatplus_studio.runner.project_run import read_run_setup

    try:
        run = read_run_setup(txtinout)
    except (OSError, ValueError):
        return None
    start = date(run.start.year + run.warmup_years, 1, 1) if run.warmup_years else run.start
    return Period(start=start, end=run.end) if start < run.end else None


def _run_period(txtinout: Path) -> tuple[Period | None, int]:
    """The Run screen's period (``time.sim``) and its warm-up years (``print.prt``)."""
    from swatplus_studio.runner.project_run import read_run_setup

    try:
        run = read_run_setup(txtinout)
    except (OSError, ValueError):
        return None, 0
    period = Period(start=run.start, end=run.end) if run.start < run.end else None
    return period, run.warmup_years


def _default_window(printed: Period | None, stations: Sequence[_Station]) -> Period:
    """The printed days the stations all have a record for; else the printed days, else the record."""
    record = None
    if stations:
        first, last = max(s.first_date for s in stations), min(s.last_date for s in stations)
        record = Period(start=first, end=last) if first < last else None
    if printed is not None and record is not None:
        start, end = max(printed.start, record.start), min(printed.end, record.end)
        if start < end:
            return Period(start=start, end=end)
    return printed or record or Period(start=date(2000, 1, 1), end=date(2009, 12, 31))


# --- parameters ---------------------------------------------------------------------------


def parameter_catalog(project: TxtInOutProject) -> list[dict[str, object]]:
    """The parameters SWAT+ can calibrate in the project (its ``cal_parms.cal``)."""
    table = project.cal_parms_cal
    if table is None:
        return []
    return [
        {
            "name": r.name,
            "objType": r.obj_typ,
            "absMin": r.abs_min,
            "absMax": r.abs_max,
            "units": r.units,
        }
        for r in table.rows
    ]


def standard_range(name: str) -> tuple[ChangeType, float, float, str | None] | None:
    """How a standard parameter of any scale changes, its starting range and label; else None."""
    for rows in _STANDARD.values():
        for row_name, change, low, high, label in rows:
            if row_name == name:
                return change, low, high, label
    return None


def _standard_scales(project: TxtInOutProject) -> dict[Scale, ScaleSetup]:
    """The standard set of each scale, with the legal ranges of the project's ``cal_parms.cal``."""
    rows = {r.name: r for r in project.cal_parms_cal.rows} if project.cal_parms_cal else {}
    scales: dict[Scale, ScaleSetup] = {}
    for scale in SCALES:
        own = []
        for name, change, low, high, label in _STANDARD[scale]:
            row = rows.get(name)
            if rows and row is None:
                continue  # the project's cal_parms.cal does not have it
            own.append(
                SetupParameter(
                    key=label or name,
                    name=name,
                    obj_type=row.obj_typ if row else "hru",
                    change=change,
                    min=low,
                    max=high,
                    abs_min=row.abs_min if row else low,
                    abs_max=row.abs_max if row else high,
                    units=row.units if row else None,
                )
            )
        scales[scale] = ScaleSetup(own=tuple(own))
    return scales


def scale_parameters(
    scales: dict[Scale, ScaleSetup], scale: Scale
) -> list[tuple[SetupParameter, bool]]:
    """The parameters switched on at ``scale``: carried from the scale before (True), then its own."""
    own = [(p, False) for p in scales[scale].own if p.active]
    index = SCALES.index(scale)
    if index == 0:
        return own
    dropped = set(scales[scale].dropped)
    carried = [
        (p, True) for p, _ in scale_parameters(scales, SCALES[index - 1]) if p.key not in dropped
    ]
    return carried + own


# --- the view -----------------------------------------------------------------------------


def setup_view(
    project: TxtInOutProject,
    txtinout: Path,
    stored: StoredSetup,
    *,
    graph: BasinGraph | None = None,
) -> CalibrationSetupView:
    """The setup of the project's calibration, with its stations as they are now.

    ``graph`` is the project's basin graph when the caller has it already
    (None: it is built here; an unusual layout the graph cannot read still
    shows the stations, without subbasin outlets).
    """
    if graph is None:
        try:
            graph = project.topology.graph()
        except Exception:
            graph = None
    stations = _stations(project, graph)
    printed = _printed_period(txtinout)
    run, run_warmup = _run_period(txtinout)
    window = stored.window or _default_window(printed, stations)
    known = {s.gauge.code for s in stations} & set(stored.roles)
    roles = stored.roles if known else _default_roles(stations)
    view = CalibrationSetupView(
        stations=tuple(
            SetupStation(
                code=s.gauge.code,
                name=s.name,
                channel_id=s.gauge.channel_id,
                channel_name=s.channel_name,
                position=s.gauge.position,
                area_km2=s.area_km2,
                first_date=s.first_date,
                last_date=s.last_date,
                subbasin_outlet=s.subbasin_outlet,
                catchment_km2=round(s.catchment_ha / 100, 1),
                aquifers=s.aquifers,
                observed_bfi=_observed_bfi(s, window),
                **roles.get(s.gauge.code, Roles()).model_dump(),
            )
            for s in stations
        ),
        criteria=stored.criteria,
        et=_et_data(txtinout),
        window=window,
        printed=printed,
        warmup_years=run_warmup if stored.warmup_years is None else stored.warmup_years,
        run=run,
        scales=stored.scales or _standard_scales(project),
    )
    _keep_bfi_proxy(txtinout, view)
    return view


BFI_PROXY_FILE: Final = "bfi_proxy.csv"


def _keep_bfi_proxy(txtinout: Path, view: CalibrationSetupView) -> None:
    """Keep the stations' observed BFI in ``observed/bfi/bfi_proxy.csv``, as the calibration uses it.

    One row per station on a subbasin outlet with a BFI over the
    calibration period (Eckhardt's filter as HMSCal applies it,
    :func:`~swatplus_studio.metrics.signatures.observed_bfi`). Written only
    when it changes; a read-only project keeps none.
    """
    rows = [
        f"{s.channel_id},{s.code},{view.window.start},{view.window.end},{s.observed_bfi}"
        for s in view.stations
        if s.observed_bfi is not None
    ]
    text = "channel,code,start,end,bfi\n" + "".join(f"{row}\n" for row in rows)
    path = project_bfi_dir(txtinout) / BFI_PROXY_FILE
    try:
        if not rows or (path.is_file() and path.read_text(encoding="utf-8") == text):
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    except OSError:
        pass


def _et_data(txtinout: Path) -> EtData | None:
    record = read_et_import(txtinout)
    if record is None:
        return None
    return EtData(
        file=record.file,
        source=record.source,
        lsus=record.lsus,
        first_date=date.fromisoformat(record.first_month),
        last_date=_month_end(date.fromisoformat(record.last_month)),
    )


def _month_end(day: date) -> date:
    following = date(day.year + day.month // 12, day.month % 12 + 1, 1)
    return following - timedelta(days=1)


def setup_issues(view: CalibrationSetupView, scale: Scale | None = None) -> list[str]:
    """What must change before block 1 (``scale`` None) or a scale's sensitivity analysis can run."""
    issues: list[str] = []
    if scale is None:
        stations = view.stations
        if not stations:
            issues.append("Import the observed streamflow on Home.")
        if not view.window.start < view.window.end:
            issues.append("The period compared must end after it starts.")
        run = view.run
        first, _ = view.simulated
        if run and (first < run.start.year or view.window.end > run.end):
            issues.append(
                f"The period compared, with its {view.warmup_years} warm-up years before it, must "
                f"lie inside the Run screen's period, {run.start} to {run.end}: change it or the "
                "warm-up, or the run period on the Run screen."
            )
        if stations and not any(s.rc for s in stations):
            issues.append("Tick a station for the water volume (RC).")
        if stations and view.criteria.fit and not any(s.fit for s in stations):
            issues.append("Tick a station for the fit (NSE, KGE), or turn the fit off.")
        if stations and view.criteria.bfi and not any(s.bfi for s in stations):
            issues.append("Tick a station for the baseflow (BFI), or turn the baseflow off.")
        for s in used_gauges(view):
            if s.first_date > view.window.end or s.last_date < view.window.start:
                issues.append(f"Station {s.code} has no observed days in the period compared.")
        if view.criteria.et and view.et is None:
            issues.append("Import the observed ET on Home, or turn ET off.")
        elif (
            view.criteria.et
            and view.et is not None
            and (view.et.first_date > view.window.end or view.et.last_date < view.window.start)
        ):
            issues.append(
                "The observed ET has no months in the period compared: change the period or "
                "turn ET off."
            )
        scale = "annual"
    active = scale_parameters(view.scales, scale)
    if not active:
        issues.append(f"{scale}: switch on at least one parameter.")
    for p, carried in active:
        if not carried and not p.min < p.max:
            issues.append(f"{scale}: {p.key}: the range must go from a smaller to a larger value.")
    return issues


def used_gauges(view: CalibrationSetupView) -> list[SetupStation]:
    """The stations some criterion that is on uses."""
    on = view.criteria
    return [s for s in view.stations if s.rc or (s.fit and on.fit) or (s.bfi and on.bfi)]


def _block_parameter(p: SetupParameter, carried: bool) -> BlockParameterVM:
    return BlockParameterVM(
        key=p.key,
        name=p.name,
        change=p.change,
        active=True,
        min=p.min,
        max=p.max,
        range_from="previous" if carried else "initial",
        mu_star=None,
        sigma=None,
        group=None,
        new_min=None,
        new_max=None,
    )


def plan_view(view: CalibrationSetupView, method: MethodValues) -> CalibrationViewVM:
    """The six blocks of a calibration not started yet, every one waiting."""
    blocks: list[SensitivityBlockVM | CalibrationBlockVM] = []
    for scale in SCALES:
        parameters = tuple(_block_parameter(p, c) for p, c in scale_parameters(view.scales, scale))
        fit = None if scale == "annual" or not view.criteria.fit else getattr(method.fit, scale)
        iteration = ITERATION[scale]
        blocks.append(
            SensitivityBlockVM(
                id=f"{iteration}/morris",
                kind="sensitivity",
                scale=scale,
                status="waiting",
                progress=None,
                parameters=parameters,
                settings=SensitivitySettingsVM(
                    trajectories=method.trajectories, delta=method.delta
                ),
            )
        )
        blocks.append(
            CalibrationBlockVM(
                id=f"{iteration}/runs",
                kind="calibration",
                scale=scale,
                status="waiting",
                progress=None,
                parameters=parameters,
                settings=CalibrationSettingsVM(
                    runs=method.runs,
                    rc_pct=method.tolerances.rc,
                    bfi_pct=method.tolerances.bfi,
                    et_pct=method.tolerances.et,
                    nse_min=None if fit is None else fit.nse,
                    kge_min=None if fit is None else fit.kge,
                ),
                accepted=None,
                best=None,
            )
        )
    on = view.criteria
    return CalibrationViewVM(
        name=APP_NAME,
        folder="not started",
        root="",
        seed=SEED,
        sampling=method.sampling,
        workers=default_workers(),
        window=CalibrationWindowVM(
            start=view.window.start.isoformat(), end=view.window.end.isoformat()
        ),
        gauges=CalibrationGaugesVM(
            rc=tuple(s.channel_name for s in view.stations if s.rc),
            fit=tuple(s.channel_name for s in view.stations if s.fit and on.fit),
            bfi=tuple(s.channel_name for s in view.stations if s.bfi and on.bfi),
        ),
        blocks=tuple(blocks),
        validation=None,
    )


# --- the configuration a block runs with ---------------------------------------------------


def _range(p: SetupParameter) -> ParameterRange:
    return ParameterRange(
        name=p.name, change=p.change, min=p.min, max=p.max, label=None if p.key == p.name else p.key
    )


def build_config(
    view: CalibrationSetupView,
    method: MethodValues,
    *,
    txtinout: Path,
    executable: Path | tuple[str, ...],
    flow_file: Path,
    et_file: Path | None = None,
) -> CalibrationConfig:
    """The calibration the setup describes: three iterations, Morris then runs at each scale.

    With the ET criterion on, ``et_file`` is where the observed ET by LSU
    is kept for the calibration (``lsu,date,et_mm``, written by the caller).
    Raises ``ValueError`` when the setup is not complete (see :func:`setup_issues`).
    """
    issues = setup_issues(view)
    if issues:
        raise ValueError(" ".join(issues))
    on = view.criteria
    used = used_gauges(view)
    narrowing = {
        _NARROWING_GROUP[field]: (interval.low / 100, interval.high / 100)
        for field, interval in (
            ("high_interaction", method.narrowing.high_interaction),
            ("high", method.narrowing.high),
            ("low", method.narrowing.low),
            ("not_screened", method.narrowing.not_screened),
        )
    }
    return CalibrationConfig(
        name=APP_NAME,
        project=txtinout,
        executable=executable,
        seed=SEED,
        sampling=method.sampling,
        window=Window(start=view.window.start, end=view.window.end),
        simulation=SimulationYears(
            first_year=view.simulated[0],
            last_year=view.simulated[1],
            warmup_years=view.warmup_years,
        ),
        observed=ObservedConfig(
            flow=flow_file, et=et_file if on.et and view.et is not None else None
        ),
        gauges=GaugeConfig(
            rc=tuple(s.channel_id for s in view.stations if s.rc),
            fit=tuple(s.channel_id for s in view.stations if s.fit and on.fit),
            bfi=tuple(s.channel_id for s in view.stations if s.bfi and on.bfi),
            positions={s.channel_id: s.position for s in used if s.position != "outlet"},
        ),
        parameters=tuple(_range(p) for p in view.scales["annual"].own if p.active),
        iterations=build_iterations(view, method),
        narrowing=narrowing,
    )


def build_iterations(
    view: CalibrationSetupView, method: MethodValues
) -> tuple[IterationConfig, ...]:
    """One iteration per scale, with the setup's parameters and the method values of Settings."""
    on = view.criteria
    iterations = []
    for index, scale in enumerate(SCALES):
        fit = None if scale == "annual" or not on.fit else getattr(method.fit, scale)
        own = tuple(_range(p) for p in view.scales[scale].own if p.active)
        carried = (
            {p.key for p, _ in scale_parameters(view.scales, SCALES[index - 1])} if index else set()
        )
        iterations.append(
            IterationConfig(
                name=ITERATION[scale],
                step=scale,
                morris=MorrisSettings(trajectories=method.trajectories, delta=method.delta),
                runs=method.runs,
                rc_tolerance_pct=method.tolerances.rc,
                bfi_tolerance_pct=method.tolerances.bfi,
                et_tolerance_pct=method.tolerances.et,
                nse_min=None if fit is None else fit.nse,
                kge_min=None if fit is None else fit.kge,
                add_parameters=() if index == 0 else own,
                drop=tuple(k for k in view.scales[scale].dropped if k in carried),
            )
        )
    return tuple(iterations)


def keep_started(
    stored: CalibrationConfig, iterations: Sequence[IterationConfig], started: set[str]
) -> CalibrationConfig:
    """``stored`` with the new ``iterations``, keeping what the steps that already ran used.

    A step that ran is run again (it resumes, or returns at once) each time
    a later one starts, so it must see the same parameter sets and outputs:
    once any step has run, the stored top-level settings (project,
    executable, gauges, period, observed flow, sampling, seed, narrowing)
    stay; an iteration whose Morris step ran keeps its parameters and
    screening, and one whose runs ran stays whole. The iterations not
    started yet take the setup and Settings as they are now.
    """
    old = {i.name: i for i in stored.iterations}
    kept = []
    for new in iterations:
        before = old.get(new.name)
        if before is None:
            kept.append(new)
        elif f"{new.name}/runs" in started:
            kept.append(before)
        elif f"{new.name}/morris" in started:
            kept.append(
                new.model_copy(
                    update={
                        "morris": before.morris,
                        "add_parameters": before.add_parameters,
                        "drop": before.drop,
                    }
                )
            )
        else:
            kept.append(new)
    return stored.model_copy(update={"iterations": tuple(kept)})


def write_flow_file(index: GaugeIndex, channels: Sequence[int], path: Path) -> Path:
    """The daily observed flow of the gauges on ``channels``, as ``channel,date,flow`` (the config's)."""
    frames = []
    for gauge in index.gauges:
        if gauge.channel_id in channels and gauge.extra.get("match") != "excluded":
            flow = _daily(gauge)
            frames.append(
                pd.DataFrame(
                    {
                        "channel": gauge.channel_id,
                        "date": flow.index.strftime("%Y-%m-%d"),
                        "flow": flow.to_numpy(),
                    }
                )
            )
    if not frames:
        raise ValueError("no observed daily flow for the calibration's stations")
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.concat(frames).to_csv(path, index=False)
    return path


def app_root(txtinout: Path) -> Path | None:
    """The newest calibration started on the screen (``swatplus_studio_v1/runs/calibration/v<N>``), or None."""
    parent = project_calibration_runs_dir(txtinout)
    versions = []
    for folder in parent.glob("v*"):
        suffix = folder.name[1:]
        if suffix.isdigit() and (folder / "calibration.json").is_file():
            versions.append((int(suffix), folder))
    return max(versions)[1] if versions else None


def new_app_root(txtinout: Path) -> Path:
    """The folder of a new calibration started on the screen (not created)."""
    return next_batch_dir(project_calibration_runs_dir(txtinout))
