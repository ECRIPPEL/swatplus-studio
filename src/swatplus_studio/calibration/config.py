"""The calibration configuration: one YAML file for the whole hierarchical calibration.

Example (the HMSCal sequence on URU, shortened)::

    name: uru
    project: C:/SWAT/URU
    executable: C:/SWAT/URU/swatplus-61.0.2.61-ifx-win_amd64-Rel.exe
    seed: 123
    sampling: lhs              # lhs | random
    window: {start: 1980-01-01, end: 1989-12-31}
    observed:
      flow: obs/flow.csv       # channel,date,flow
      et: obs/et.csv           # lsu,date,et_mm monthly, by LSUID (optional)
    gauges:
      rc: [33]                 # runoff-coefficient gauges (the outfall)
      fit: [33]                # NSE / KGE gauges (default: the rc gauges)
      bfi: [73, 79, 194]       # subbasin outlets with observed flow
      positions: {79: inlet}   # inlet | middle | outlet along the channel (default outlet)
    parameters:
      - {name: cn2, change: pctchg, min: -25, max: 25}
      - {name: alpha, change: absval, min: 0.001, max: 0.3, label: alpha_bf}
    iterations:
      - {name: iteration1, step: annual, morris: {trajectories: 15}, runs: 250}
      - {name: iteration2, step: monthly, runs: 250, nse_min: 0.7, kge_min: 0.7}
      - name: iteration3
        step: daily
        add_parameters: [{name: surlag, change: absval, min: 0.05, max: 24}]
      - {name: iteration4, step: daily, morris: null}   # reuse iteration 3's classes
    validation: {first_year: 1986, last_year: 1999, warmup_years: 4}   # optional
    narrowing: {"Low importance": [0.20, 0.80]}   # optional, by Morris class

Each iteration screens its parameters with Morris (unless ``morris`` is
``null``, which reuses the previous classes), draws ``runs`` sets from its
ranges, accepts runs within its tolerances (20 % by default) and narrows
the ranges for the next iteration. Relative paths are read from the YAML
file's folder. ``gauges.positions`` places a gauge along its channel as
the Evaluation screen does: its inflow at the start (``inlet``), the mean
of inflow and outflow in the ``middle``, its outflow at the end (``outlet``).
``narrowing`` replaces the quantile interval of the accepted sets that
becomes a parameter's next range for some Morris classes (fractions; the
others keep :data:`~swatplus_studio.calibration.morris.QUANTILES`).
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from swatplus_studio.calibration.criteria import Criteria, Step
from swatplus_studio.calibration.morris import GROUPS
from swatplus_studio.observed.gauges import ChannelPosition
from swatplus_studio.runner.keep import KeptOutput, check_kept
from swatplus_studio.runner.sampling import ParameterRange, SamplingMethod

_NAME = r"^[A-Za-z0-9][A-Za-z0-9_.-]*$"


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class MorrisSettings(_Model):
    trajectories: int = Field(default=15, ge=2)
    delta: float = Field(default=0.2, gt=0, lt=1)


class IterationConfig(_Model):
    name: str = Field(pattern=_NAME)
    step: Step = "annual"
    morris: MorrisSettings | None = MorrisSettings()
    runs: int = Field(default=250, ge=2)
    rc_tolerance_pct: float = Field(default=20.0, gt=0)
    bfi_tolerance_pct: float = Field(default=20.0, gt=0)
    et_tolerance_pct: float = Field(default=20.0, gt=0)
    nse_min: float | None = None
    kge_min: float | None = None
    add_parameters: tuple[ParameterRange, ...] = ()
    drop: tuple[str, ...] = ()
    auto_drop_threshold: float | None = None
    auto_drop_protect: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.step == "annual" and (self.nse_min is not None or self.kge_min is not None):
            raise ValueError(f"{self.name}: NSE and KGE are only scored at a monthly or daily step")
        if self.morris is None and self.auto_drop_threshold is not None:
            raise ValueError(
                f"{self.name}: auto_drop_threshold needs this iteration's own Morris screening"
            )
        return self

    def criteria(self) -> Criteria:
        return Criteria(
            step=self.step,
            rc_tolerance_pct=self.rc_tolerance_pct,
            bfi_tolerance_pct=self.bfi_tolerance_pct,
            et_tolerance_pct=self.et_tolerance_pct,
            nse_min=self.nse_min,
            kge_min=self.kge_min,
        )


class ObservedConfig(_Model):
    flow: Path
    et: Path | None = None
    et_value: str = "et_mm"
    et_coverage: str | None = None


class GaugeConfig(_Model):
    rc: tuple[int, ...] = Field(min_length=1)
    fit: tuple[int, ...] = ()
    bfi: tuple[int, ...] = ()
    positions: dict[int, ChannelPosition] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _known_positions(self) -> Self:
        unknown = sorted(set(self.positions) - set(self.all))
        if unknown:
            raise ValueError(f"positions of channels that are not gauges: {unknown}")
        return self

    @property
    def fit_gauges(self) -> tuple[int, ...]:
        return self.fit or self.rc

    @property
    def all(self) -> tuple[int, ...]:
        return tuple(sorted({*self.rc, *self.fit_gauges, *self.bfi}))


class Window(_Model):
    start: date | None = None
    end: date | None = None


class SimulationYears(_Model):
    """The years every run of the calibration simulates, its own warm-up first.

    The runs simulate ``first_year`` to ``last_year`` (``time.sim``) and
    print after ``warmup_years`` (``print.prt`` ``nyskip``), whatever the
    project's own period; without it they keep the project's period.
    """

    first_year: int
    last_year: int
    warmup_years: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if not self.first_year + self.warmup_years <= self.last_year:
            raise ValueError(
                f"simulation {self.first_year}-{self.last_year} with {self.warmup_years} warm-up "
                "years prints nothing"
            )
        return self


class ValidationConfig(_Model):
    """Split-sample validation: the last iteration's accepted sets run over other years.

    The runs simulate ``first_year`` to ``last_year`` (``time.sim``) and
    print after ``warmup_years`` (``print.prt`` ``nyskip``); the observed
    targets (BFI included) are taken over the printed years, and the runs
    are judged with the last iteration's criteria.
    """

    first_year: int
    last_year: int
    warmup_years: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if not self.first_year + self.warmup_years <= self.last_year:
            raise ValueError(
                f"validation {self.first_year}-{self.last_year} with {self.warmup_years} warm-up "
                "years prints nothing"
            )
        return self

    @property
    def window(self) -> Window:
        return Window(
            start=date(self.first_year + self.warmup_years, 1, 1), end=date(self.last_year, 12, 31)
        )


class CalibrationConfig(_Model):
    name: str = Field(default="calibration", pattern=_NAME)
    project: Path
    executable: Path | tuple[str, ...]  # the SWAT+ executable, or a program and its arguments
    seed: int
    sampling: SamplingMethod = "lhs"
    workers: int | None = Field(default=None, ge=1)
    timeout_s: float | None = Field(default=None, gt=0)
    runs_dir: Path | None = None
    window: Window = Window()
    # The years the runs simulate, with their warm-up (the Calibration
    # screen sets it); None: the project's period (time.sim, print.prt).
    simulation: SimulationYears | None = None
    observed: ObservedConfig
    gauges: GaugeConfig
    et_lsus: tuple[int, ...] | None = None  # LSUIDs (rout_unit.con gis_id); default: the file's
    parameters: tuple[ParameterRange, ...] = Field(min_length=1)
    iterations: tuple[IterationConfig, ...] = Field(min_length=1)
    validation: ValidationConfig | None = None
    narrowing: dict[str, tuple[float, float]] | None = None
    keep: tuple[KeptOutput, ...] = ()  # what every run keeps (the Run screen's Keep column)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        check_kept(self.keep)
        for group, (low, high) in (self.narrowing or {}).items():
            if group not in GROUPS:
                raise ValueError(f"narrowing: unknown Morris class {group!r}; use one of {GROUPS}")
            if not 0 <= low < high <= 1:
                raise ValueError(
                    f"narrowing {group!r}: need 0 <= low < high <= 1, got {low:g} and {high:g}"
                )
        if self.et_lsus is not None and self.observed.et is None:
            raise ValueError("et_lsus needs observed ET (observed.et)")
        names = [i.name for i in self.iterations]
        if len(set(names)) != len(names):
            raise ValueError(f"iteration names must be distinct: {names}")
        if self.iterations[0].morris is None:
            raise ValueError(
                "the first iteration needs a Morris screening (morris: null reuses a previous one)"
            )
        keys = [p.key for p in self.parameters]
        if len(set(keys)) != len(keys):
            raise ValueError(f"parameter keys must be distinct: {keys}")
        return self


def load_config(path: Path) -> CalibrationConfig:
    """Read a calibration YAML; relative paths are taken from the file's folder."""
    path = Path(path)
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a mapping at the top level")
    base = path.resolve().parent

    def absolute(value: object) -> object:
        if not isinstance(value, str) or Path(value).is_absolute():
            return value
        return str(base / value)

    for key in ("project", "executable", "runs_dir"):
        if key in data:
            data[key] = absolute(data[key])
    command = data.get("executable")
    if isinstance(command, list) and command and isinstance(command[0], str):
        program = Path(command[0])  # a relative program next to the YAML; else found on PATH
        if not program.is_absolute() and (base / program).is_file():
            data["executable"] = [str(base / program), *command[1:]]
    observed = data.get("observed")
    if isinstance(observed, dict):
        for key in ("flow", "et"):
            if key in observed:
                observed[key] = absolute(observed[key])
    return CalibrationConfig.model_validate(data)


__all__ = [
    "CalibrationConfig",
    "GaugeConfig",
    "IterationConfig",
    "MorrisSettings",
    "ObservedConfig",
    "ValidationConfig",
    "Window",
    "load_config",
]
