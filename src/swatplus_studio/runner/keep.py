"""What every run of a batch keeps of the outputs the Run screen prints (its Keep column).

The Run screen's print.prt table chooses, for each printed object row
(``channel_sd``, ``hru_pw``, ``basin_wb``...), the variables and the
objects to keep: all of them unless the user chose some. Each run of a
sensitivity analysis, a calibration block or a validation prints those
rows at their time steps and keeps the chosen part in its
``runs.sqlite``, one table per file (``out_channel_sdmorph_day``,
``out_basin_wb_aa``...).

* :data:`KEEPABLE`: the rows SWAT+ Studio can keep, the file each one is read
  from and its column table (the ``_aa`` readers' tables, which the
  writers use at every time step). The ``channel_sd`` row is kept from
  its ``channel_sdmorph`` file, the one with the channel's flow balance.
* :class:`KeptOutput`: one kept row (name, time steps, variables and
  objects, ``None`` for all).
* :func:`read_kept`: the kept tables of a finished run's folder. A row
  has ``date`` (``1993-01-31``, ``1993-01``, ``1993``; none for the
  average annual file), the object's ``name`` and the variables.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field

from swatplus_studio.parser.outputs._base import read_aa_output
from swatplus_studio.parser.outputs.aquifer_aa import COLUMNS as AQUIFER_COLUMNS
from swatplus_studio.parser.outputs.basin_ls_aa import COLUMNS as BASIN_LS_COLUMNS
from swatplus_studio.parser.outputs.basin_nb_aa import COLUMNS as BASIN_NB_COLUMNS
from swatplus_studio.parser.outputs.basin_pw_aa import COLUMNS as BASIN_PW_COLUMNS
from swatplus_studio.parser.outputs.basin_wb_aa import COLUMNS as BASIN_WB_COLUMNS
from swatplus_studio.parser.outputs.channel_sdmorph_aa import COLUMNS as CHANNEL_SDMORPH_COLUMNS
from swatplus_studio.parser.outputs.hru_ls_aa import COLUMNS as HRU_LS_COLUMNS
from swatplus_studio.parser.outputs.hru_nb_aa import COLUMNS as HRU_NB_COLUMNS
from swatplus_studio.parser.outputs.hru_pw_aa import COLUMNS as HRU_PW_COLUMNS
from swatplus_studio.parser.outputs.hru_wb_aa import COLUMNS as HRU_WB_COLUMNS
from swatplus_studio.parser.outputs.reservoir_aa import COLUMNS as RESERVOIR_COLUMNS
from swatplus_studio.runner.prints import TimeStep

_log = logging.getLogger(__name__)

# The file suffix of each print.prt time step.
SUFFIX: Final[dict[str, str]] = {"daily": "day", "monthly": "mon", "yearly": "yr", "avann": "aa"}
# The columns that place a row, not variables.
_PLACE: Final = frozenset({"jday", "mon", "day", "yr", "unit", "gis_id", "name"})
_LABELS: Final = ("plant_cov", "mgt_ops")


@dataclass(frozen=True)
class Keepable:
    """A print.prt row SWAT+ Studio can keep: the file it is read from and how."""

    stem: str  # the output file's name before the time step: channel_sdmorph, hru_wb
    columns: tuple[str, ...]
    optional: tuple[str, ...] = ()
    basin_scope: bool = False  # rows stop before the labels of the HRU header they share
    scenario_tail: bool = False  # basin_wb_aa only: rows end with the cal_sim / cal_adj block
    objects: str = (
        "one"  # where the object names come from: one, channel, hru, lsu, aquifer, reservoir
    )

    @property
    def variables(self) -> tuple[str, ...]:
        """The columns a user can keep: every one but those that place a row."""
        return tuple(
            c
            for c in self.columns
            if c not in _PLACE and not c.startswith("null") and c not in self.optional
        )


KEEPABLE: Final[dict[str, Keepable]] = {
    "basin_wb": Keepable("basin_wb", BASIN_WB_COLUMNS, _LABELS, True, True),
    "basin_nb": Keepable("basin_nb", BASIN_NB_COLUMNS, _LABELS, True),
    "basin_ls": Keepable("basin_ls", BASIN_LS_COLUMNS, (*_LABELS, "percn"), True),
    "basin_pw": Keepable("basin_pw", BASIN_PW_COLUMNS, _LABELS, True),
    "lsunit_wb": Keepable("lsunit_wb", HRU_WB_COLUMNS, _LABELS, True, objects="lsu"),
    "lsunit_nb": Keepable("lsunit_nb", HRU_NB_COLUMNS, _LABELS, True, objects="lsu"),
    "lsunit_ls": Keepable("lsunit_ls", HRU_LS_COLUMNS, (*_LABELS, "percn"), True, objects="lsu"),
    "lsunit_pw": Keepable("lsunit_pw", HRU_PW_COLUMNS, _LABELS, True, objects="lsu"),
    "hru_wb": Keepable("hru_wb", HRU_WB_COLUMNS, _LABELS, objects="hru"),
    "hru_nb": Keepable("hru_nb", HRU_NB_COLUMNS, _LABELS, objects="hru"),
    "hru_ls": Keepable("hru_ls", HRU_LS_COLUMNS, (*_LABELS, "percn"), objects="hru"),
    "hru_pw": Keepable("hru_pw", HRU_PW_COLUMNS, _LABELS, objects="hru"),
    "channel_sd": Keepable("channel_sdmorph", CHANNEL_SDMORPH_COLUMNS, objects="channel"),
    "aquifer": Keepable("aquifer", AQUIFER_COLUMNS, objects="aquifer"),
    "reservoir": Keepable("reservoir", RESERVOIR_COLUMNS, objects="reservoir"),
}


class KeptOutput(BaseModel):
    """One print.prt row every run keeps: its time steps, variables and objects (``None``: all)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(min_length=1, max_length=64)
    steps: tuple[TimeStep, ...] = Field(min_length=1)
    variables: tuple[str, ...] | None = None
    objects: tuple[str, ...] | None = None

    def table(self, step: TimeStep) -> str:
        """The output name of one time step in the store (``channel_sdmorph_day``)."""
        return f"{KEEPABLE[self.name].stem}_{SUFFIX[step]}"


def check_kept(kept: Sequence[KeptOutput]) -> None:
    """Refuse rows SWAT+ Studio cannot keep, unknown variables and repeated rows."""
    names = [k.name for k in kept]
    repeated = sorted({n for n in names if names.count(n) > 1})
    if repeated:
        raise ValueError(f"outputs kept twice: {repeated}")
    for k in kept:
        spec = KEEPABLE.get(k.name)
        if spec is None:
            raise ValueError(
                f"SWAT+ Studio cannot keep the {k.name} output; keep one of {sorted(KEEPABLE)}"
            )
        unknown = sorted(set(k.variables or ()) - set(spec.variables))
        if unknown:
            raise ValueError(f"{k.name}: no variables {unknown}")


def read_kept(folder: Path, kept: Sequence[KeptOutput]) -> dict[str, pd.DataFrame]:
    """The kept tables of the run in ``folder``, by output name (see the module docstring).

    A kept file the run did not write, or that cannot be read, is left out
    (and logged): what a run keeps is extra, the run's criteria do not
    depend on it, so it never fails the run.
    """
    tables: dict[str, pd.DataFrame] = {}
    for k in kept:
        spec = KEEPABLE[k.name]
        for step in k.steps:
            path = Path(folder) / f"{spec.stem}_{SUFFIX[step]}.txt"
            try:
                frame = read_aa_output(
                    path,
                    columns=spec.columns,
                    optional_columns=spec.optional,
                    basin_scope=spec.basin_scope,
                    scenario_tail=spec.scenario_tail and step == "avann",
                )
            except (OSError, ValueError) as exc:
                _log.warning("kept output %s not read: %s", path.name, exc)
                continue
            if k.objects is not None:
                frame = frame[frame["name"].astype(str).isin(k.objects)]
            variables = list(k.variables if k.variables is not None else spec.variables)
            placed = pd.DataFrame({"name": frame["name"].astype(str).to_numpy()})
            if step != "avann":
                placed.insert(0, "date", _dates(frame, step))
            values = frame[variables].reset_index(drop=True).astype(float)
            tables[k.table(step)] = pd.concat([placed, values], axis=1)
    return tables


def _dates(frame: pd.DataFrame, step: TimeStep) -> list[str]:
    years = frame["yr"].astype(int).to_numpy()
    if step == "yearly":
        return [f"{y:04d}" for y in years]
    months = frame["mon"].astype(int).to_numpy()
    if step == "monthly":
        return [f"{y:04d}-{m:02d}" for y, m in zip(years, months, strict=True)]
    days = frame["day"].astype(int).to_numpy()
    return [f"{y:04d}-{m:02d}-{d:02d}" for y, m, d in zip(years, months, days, strict=True)]


__all__ = ["KEEPABLE", "SUFFIX", "Keepable", "KeptOutput", "check_kept", "read_kept"]
