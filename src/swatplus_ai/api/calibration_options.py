"""The advanced calibration options of a project (Settings screen, ``/api/calibration/options``).

A project keeps, in ``swatplusai/calibration_options.json``, whether it
uses the standard method and the user's own values for the options a
calibration otherwise takes as given:

* the runs of each calibration block and how their parameter sets are
  drawn (Latin hypercube or simple random);
* the Morris screening: trajectories and step;
* the quantile interval of the accepted sets that becomes a parameter's
  next range, by Morris class.

The standard values are read from the calibration code itself
(:func:`standard_values`), so the screen cannot drift from what a
calibration does. The user's own values are kept while the standard
method is on, and come back when it is switched off again.

These options are stored only: a calibration started from the command
line reads its YAML file, and the narrowing quantiles are constants of
:mod:`swatplus_ai.calibration.morris` until a calibration can be set up
in the app.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Final, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.alias_generators import to_camel

from swatplus_ai.calibration import morris
from swatplus_ai.calibration.config import CalibrationConfig, IterationConfig, MorrisSettings
from swatplus_ai.project_state import project_state_dir
from swatplus_ai.runner.sampling import SamplingMethod

__all__ = [
    "CalibrationOptions",
    "MethodValues",
    "QuantileInterval",
    "options_file",
    "options_view",
    "read_options",
    "standard_values",
    "write_options",
]

OPTIONS_FILE: Final = "calibration_options.json"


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


class MethodValues(_Model):
    runs: int = Field(ge=2, le=100_000)
    sampling: SamplingMethod
    trajectories: int = Field(ge=2, le=1_000)
    delta: float = Field(gt=0, lt=1)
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
    return project_state_dir(project) / OPTIONS_FILE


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
