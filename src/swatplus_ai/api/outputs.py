"""Model outputs to plot on the Evaluation screen (``/api/outputs``).

:func:`output_files` lists the output files the project's
:class:`~swatplus_ai.parser.outputs.series.SeriesAccessor` reads by day or
month (SWAT-DEG channels, aquifers, HRU plants and weather), with their
variables and units from the file header, and the objects of each from
the project's connection files (``chandeg.con``, ``aquifer.con``,
``hru.con``): those are read already, while the objects of an output file
would need its rows. :func:`output_series` reads one variable of a few
objects from one file, one row per date.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, Final

import pandas as pd

from swatplus_ai.parser.outputs.series import SERIES_NAMES, pivot_objects

if TYPE_CHECKING:
    from swatplus_ai.parser.txtinout import TxtInOutProject

__all__ = ["MAX_OBJECTS", "output_files", "output_series"]

MAX_OBJECTS: Final = 6

# Output file kind -> its label and the connection file naming its objects.
_KINDS: Final[dict[str, tuple[str, str]]] = {
    "channel_sdmorph": ("Channels (SWAT-DEG)", "chandeg_con"),
    "channel_sd": ("Channels (SWAT-DEG), loads and storage", "chandeg_con"),
    "aquifer": ("Aquifers", "aquifer_con"),
    "hru_pw": ("HRUs, plants and weather", "hru_con"),
}
_KEY_COLUMNS: Final = frozenset({"jday", "mon", "day", "yr", "unit", "gis_id", "name", "null"})


def _split(name: str) -> tuple[str, str]:
    kind, _, suffix = name.rpartition("_")
    return kind, "daily" if suffix == "day" else "monthly"


def output_files(project: TxtInOutProject) -> list[dict[str, Any]]:
    """The output files to plot: name, label, step, objects and variables (with units)."""
    accessor = project.series
    files: list[dict[str, Any]] = []
    for name in accessor.available():
        series = accessor.get(name)
        if series is None:
            continue
        kind, step = _split(name)
        label, con = _KINDS[kind]
        connections = getattr(project, con)
        objects = [row.name for row in connections.rows] if connections is not None else []
        files.append(
            {
                "name": name,
                "label": f"{label} · {step}",
                "step": step,
                "objects": objects,
                "variables": [
                    {"name": column, "unit": series.units.get(column)}
                    for column in series.columns
                    if column not in _KEY_COLUMNS
                ],
            }
        )
    # Monthly first (smaller files), in the order of _KINDS.
    order = list(_KINDS)
    files.sort(key=lambda f: (f["step"] != "monthly", order.index(_split(f["name"])[0])))
    return files


def output_series(
    project: TxtInOutProject, file: str, variable: str, objects: Sequence[str]
) -> list[dict[str, Any]]:
    """``variable`` of ``objects`` in output ``file``: ``{"date": ..., <object>: value}`` rows.

    Raises :class:`ValueError` for an unknown file, variable or object,
    no object, or more than :data:`MAX_OBJECTS`.
    """
    if file not in SERIES_NAMES:
        raise ValueError(f"unknown output {file!r}; expected one of {list(SERIES_NAMES)}")
    names = list(dict.fromkeys(o for o in objects if o))
    if not names:
        raise ValueError("ask for at least one object")
    if len(names) > MAX_OBJECTS:
        raise ValueError(f"at most {MAX_OBJECTS} objects per plot, got {len(names)}")
    series = project.series.get(file)
    if series is None:
        raise ValueError(f"the last run printed no {file}")
    if variable in _KEY_COLUMNS:
        raise ValueError(f"{variable!r} is not a variable")
    wide = pivot_objects(series.query(variables=[variable], objects=names), variable)
    rows: list[dict[str, Any]] = []
    for when, values in wide.iterrows():
        row: dict[str, Any] = {"date": pd.Timestamp(when).date().isoformat()}
        for name in names:
            value = values.get(name)
            row[name] = None if value is None or pd.isna(value) else float(value)
        rows.append(row)
    return rows
