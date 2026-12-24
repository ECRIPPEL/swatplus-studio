"""The advanced calibration options of a project (Settings screen, ``/api/calibration/options``).

A project keeps, in ``swatplus_studio_v1/app/settings/calibration_options.json``, whether it
uses the standard method and the user's own values for the options a
calibration otherwise takes as given:

* the runs of each calibration block and how their parameter sets are
  drawn (Latin hypercube or simple random);
* the Morris screening: trajectories and step;
* when a run is accepted: the tolerance on each water balance target
  (runoff coefficient, baseflow index, ET) and the smallest NSE and KGE
  at the monthly and daily scales;
* the quantile interval of the accepted sets that becomes a parameter's
  next range, by Morris class.

The standard values are read from the calibration code itself
(:func:`standard_values`), so the screen cannot drift from what a
calibration does; the NSE and KGE limits, which the code leaves to each
calibration's YAML, are HMSCal's published ones. The user's own values
are kept while the standard method is on, and come back when it is
switched off again.

The calibration set up on the Calibration screen runs with these values
(:mod:`swatplus_studio.api.calibration_setup`): each block takes them as they
are when it starts, except the sampling method and the narrowing
quantiles, which stay as they were when the calibration's first block
started. A calibration started from the command line reads its YAML file.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Final, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.alias_generators import to_camel

from swatplus_studio.calibration import morris
from swatplus_studio.calibration.config import CalibrationConfig, IterationConfig, MorrisSettings
from swatplus_studio.project_state import project_settings_dir
from swatplus_studio.runner.sampling import SamplingMethod

__all__ = [
    "CalibrationOptions",
    "FitLimits",
    "MethodValues",
    "QuantileInterval",
    "options_file",
    "options_view",
    "read_options",
    "standard_values",
    "write_options",
]

OPTIONS_FILE: Final = "calibration_options.json"
# Smallest accepted (NSE, KGE) by scale in HMSCal's published configuration;
# the annual scale has neither.
STANDARD_FIT: Final = {"monthly": (0.70, 0.70), "daily": (0.50, 0.50)}


class _Model(BaseModel):
    model_config = ConfigDict(
        frozen=True, extra="forbid", alias_generator=to_camel, populate_by_name=True
    )


class QuantileInterval(_Model):
    """The share of the accepted sets' values kept as the next range, in percent."""

    low: float = Field(ge=0, le=100)
    high: float = Field(ge=0, le=100)

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if not self.low < self.high:
            raise ValueError(f"the lower quantile ({self.low:g}) must be below the upper one")
        return self


class Narrowing(_Model):
    """One quantile interval per Morris class."""

    high_interaction: QuantileInterval
    high: QuantileInterval
    low: QuantileInterval
    not_screened: QuantileInterval


class Tolerances(_Model):
    """The largest accepted relative error of each water balance target, in percent."""

    rc: float = Field(gt=0, le=1_000)
    bfi: float = Field(gt=0, le=1_000)
    et: float = Field(gt=0, le=1_000)


class FitLimits(_Model):
    """The smallest accepted NSE and KGE at one scale."""

    nse: float = Field(ge=0, le=1)
    kge: float = Field(ge=0, le=1)


class Fit(_Model):
    monthly: FitLimits
    daily: FitLimits


def _standard_tolerances() -> Tolerances:
    fields = IterationConfig.model_fields
    return Tolerances(
        rc=fields["rc_tolerance_pct"].default,
        bfi=fields["bfi_tolerance_pct"].default,
        et=fields["et_tolerance_pct"].default,
    )


def _standard_fit() -> Fit:
    monthly, daily = STANDARD_FIT["monthly"], STANDARD_FIT["daily"]
    return Fit(
        monthly=FitLimits(nse=monthly[0], kge=monthly[1]),
        daily=FitLimits(nse=daily[0], kge=daily[1]),
    )


class MethodValues(_Model):
    runs: int = Field(ge=2, le=100_000)
    sampling: SamplingMethod
    trajectories: int = Field(ge=2, le=1_000)
    delta: float = Field(gt=0, lt=1)
    # Defaults, so options saved before these two existed still load.
    tolerances: Tolerances = Field(default_factory=_standard_tolerances)
    fit: Fit = Field(default_factory=_standard_fit)
    narrowing: Narrowing


def _percent(group: str) -> QuantileInterval:
    low, high = morris.QUANTILES[group]
    return QuantileInterval(low=round(low * 100, 6), high=round(high * 100, 6))


def standard_values() -> MethodValues:
    """The values a calibration uses when nothing says otherwise, from the calibration code."""
    screening = MorrisSettings()
    return MethodValues(
        runs=IterationConfig.model_fields["runs"].default,
        sampling=CalibrationConfig.model_fields["sampling"].default,
        trajectories=screening.trajectories,
        delta=screening.delta,
        narrowing=Narrowing(
            high_interaction=_percent(morris.HIGH_INTERACTION),
            high=_percent(morris.HIGH),
            low=_percent(morris.LOW),
            not_screened=_percent(morris.NOT_SCREENED),
        ),
    )


class CalibrationOptions(_Model):
    """What a project keeps: the standard method or not, and the user's own values."""

    standard: bool = True
    values: MethodValues = Field(default_factory=standard_values)

    @property
    def effective(self) -> MethodValues:
        """The values in use: the standard ones, or the user's own."""
        return standard_values() if self.standard else self.values


def options_file(project: Path) -> Path:
    return project_settings_dir(project) / OPTIONS_FILE


def read_options(project: Path) -> CalibrationOptions:
    """The project's options; the standard method when none were saved or the file is unreadable."""
    path = options_file(project)
    try:
        return CalibrationOptions.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):  # a pydantic ValidationError is a ValueError
        return CalibrationOptions()


def write_options(project: Path, options: CalibrationOptions) -> None:
    path = options_file(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(options.model_dump_json(by_alias=True, indent=2) + "\n", encoding="utf-8")


def options_view(options: CalibrationOptions) -> dict[str, object]:
    """The options with the standard values beside them, as the screen shows them."""
    return {
        **options.model_dump(by_alias=True),
        "defaults": standard_values().model_dump(by_alias=True),
    }
