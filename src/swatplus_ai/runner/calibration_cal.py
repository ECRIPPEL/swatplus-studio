"""Write ``calibration.cal``, the file SWAT+ reads parameter changes from.

Layout, as ``cal_parmchg_read.f90`` reads it (tag 61.0.2.61): a title
line, the number of changes, a header line, then one list-directed line
per change: ``name chg_typ val conds lyr1 lyr2 year1 year2 day1 day2
obj_tot``. A change written here has no conditions and zero layer, year
and day limits, and ``obj_tot = 0``, which applies it to every object of
the parameter's type (``cal_parms.cal`` ``obj_typ``). ``chg_typ`` is
``absval`` (replace), ``pctchg`` (percent change) or ``abschg`` (add).
The name must be a ``cal_parms.cal`` parameter; SWAT+ looks it up there.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from swatplus_ai.parser.inputs.cal_parms_cal import CalParmsCal

ChangeType = Literal["absval", "pctchg", "abschg"]

_HEADER = (
    "NAME              CHG_TYP            VAL  CONDS  LYR1  LYR2  YEAR1  YEAR2  DAY1  DAY2  OBJ_TOT"
)


class Parameter(BaseModel):
    """A calibrated parameter: a ``cal_parms.cal`` name and how its value changes it.

    ``label`` names the parameter in parameter sets and results (default:
    ``name``), so one batch can tell apart two uses of the same name.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    change: ChangeType
    label: str | None = None

    @property
    def key(self) -> str:
        return self.label or self.name


class ParameterChange(BaseModel):
    """One parameter change, applied to every object of the parameter's type."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    change: ChangeType
    value: float


def changes_for(
    parameters: Sequence[Parameter], values: Mapping[str, float]
) -> list[ParameterChange]:
    """The changes of one parameter set (``values`` keyed by :attr:`Parameter.key`)."""
    missing = [p.key for p in parameters if p.key not in values]
    extra = sorted(set(values) - {p.key for p in parameters})
    if missing or extra:
        raise ValueError(
            f"parameter set does not match the parameters: missing {missing}, extra {extra}"
        )
    return [ParameterChange(name=p.name, change=p.change, value=values[p.key]) for p in parameters]


def calibration_cal_text(changes: Sequence[ParameterChange], *, title: str) -> str:
    """The text of a ``calibration.cal`` holding ``changes``."""
    lines = [title, str(len(changes)), _HEADER]
    lines.extend(
        f"{c.name:<16}  {c.change:<8}  {c.value:>14.8g}"
        f"  {0:>5}  {0:>4}  {0:>4}  {0:>5}  {0:>5}  {0:>4}  {0:>4}  {0:>7}"
        for c in changes
    )
    return "\n".join(lines) + "\n"


def check_changes(changes: Sequence[ParameterChange], cal_parms: CalParmsCal | None) -> None:
    """Raise :class:`ValueError` for names ``cal_parms.cal`` does not define.

    An ``absval`` outside the parameter's ``abs_min`` / ``abs_max`` is
    refused too: SWAT+ would not run with the value as given. Without a
    ``cal_parms.cal`` only duplicate names are checked.
    """
    names = [c.name for c in changes]
    repeated = sorted({n for n in names if names.count(n) > 1})
    if repeated:
        raise ValueError(f"parameters changed more than once in one run: {repeated}")
    if cal_parms is None:
        return
    unknown = [c.name for c in changes if cal_parms.by_name(c.name) is None]
    if unknown:
        raise ValueError(f"not in cal_parms.cal: {unknown}")
    for change in changes:
        row = cal_parms.by_name(change.name)
        assert row is not None
        if change.change == "absval" and not row.abs_min <= change.value <= row.abs_max:
            raise ValueError(
                f"{change.name} = {change.value:g} is outside cal_parms.cal's "
                f"[{row.abs_min:g}, {row.abs_max:g}]"
            )


def write_calibration_cal(
    path: Path, changes: Sequence[ParameterChange], *, title: str = "calibration.cal: swatplus-ai"
) -> None:
    """Write ``calibration.cal`` at ``path`` (replacing a file or a hardlink there)."""
    path = Path(path)
    path.unlink(missing_ok=True)
    path.write_text(calibration_cal_text(changes, title=title), encoding="utf-8")


__all__ = [
    "ChangeType",
    "Parameter",
    "ParameterChange",
    "calibration_cal_text",
    "changes_for",
    "check_changes",
    "write_calibration_cal",
]
