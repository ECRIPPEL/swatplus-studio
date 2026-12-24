"""The Keep column of the Run screen: what every run of a batch keeps of the printed outputs.

* ``swatplus_studio_v1/app/settings/run_keep.json`` holds the user's choice per
  print.prt row, ``{"channel_sd": {"variables": ["flo_out"], "objects":
  "all", "kept": true}}``; a row it does not name keeps everything (the
  default), and ``"kept": false`` leaves a row to Run SWAT+ alone.
* :func:`keep_options`: per row SWAT+ Studio can keep, the variables and the
  objects the screen offers (object names from the project's
  connection files; a basin row has a single object, so none).
* :func:`kept_outputs`: the rows a sensitivity analysis or a calibration
  started now keeps: those printed at some time step on the Run screen
  (its draft, else ``print.prt``) that SWAT+ Studio can keep, with the
  user's choice.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, Final

from swatplus_studio.parser.basin_graph import BasinGraph
from swatplus_studio.parser.txtinout import TxtInOutProject
from swatplus_studio.project_state import project_settings_dir
from swatplus_studio.runner.keep import KEEPABLE, KeptOutput
from swatplus_studio.runner.prints import TimeStep

KEEP_FILE: Final = "run_keep.json"
_STEPS: Final[tuple[TimeStep, ...]] = ("daily", "monthly", "yearly", "avann")


def _path(txtinout: Path) -> Path:
    return project_settings_dir(txtinout) / KEEP_FILE


def read_run_keep(txtinout: Path) -> dict[str, dict[str, Any]]:
    """The kept choice of each row the user changed (``{}`` when none or unreadable)."""
    try:
        kept = json.loads(_path(txtinout).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(kept, dict):
        return {}
    return {str(k): _choice(v) for k, v in kept.items() if isinstance(v, dict)}


def write_run_keep(txtinout: Path, rows: Iterable[Mapping[str, Any]]) -> None:
    """Keep the Keep choice of the screen's rows (``name`` and ``keep``); All rows are left out."""
    kept = {}
    for row in rows:
        choice = _choice(row.get("keep") or {})
        if choice != _ALL:
            kept[str(row["name"])] = choice
    path = _path(txtinout)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(kept, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def keep_options(project: TxtInOutProject, graph: BasinGraph | None) -> dict[str, dict[str, Any]]:
    """Per row SWAT+ Studio can keep: its ``variables`` and ``objects`` (``[]``: a single object)."""
    names = _object_names(project, graph)
    return {
        row: {"variables": list(spec.variables), "objects": names.get(spec.objects, [])}
        for row, spec in KEEPABLE.items()
    }


def kept_outputs(
    rows: Iterable[Mapping[str, Any]], choices: Mapping[str, Mapping[str, Any]]
) -> tuple[KeptOutput, ...]:
    """The rows a batch keeps: printed at some step, keepable, with the user's choice."""
    kept = []
    for row in rows:
        name = str(row["name"])
        spec = KEEPABLE.get(name)
        steps = tuple(s for s in _STEPS if row.get(s))
        if spec is None or not steps:
            continue
        choice = _choice(choices.get(name, {}))
        if not choice["kept"]:
            continue
        variables = choice["variables"]
        if variables != "all":
            variables = tuple(v for v in variables if v in spec.variables) or None
        objects = choice["objects"]
        kept.append(
            KeptOutput(
                name=name,
                steps=steps,
                variables=None if variables == "all" else variables,
                objects=None if objects == "all" else tuple(objects),
            )
        )
    return tuple(kept)


_ALL: Final = {"variables": "all", "objects": "all", "kept": True}


def _choice(raw: Mapping[str, Any]) -> dict[str, Any]:
    """``{"variables": "all" | [names], "objects": "all" | [names], "kept": bool}``; else all."""

    def one(value: Any) -> Any:
        if isinstance(value, list) and value and all(isinstance(v, str) for v in value):
            return list(value)
        return "all"

    return {
        "variables": one(raw.get("variables")),
        "objects": one(raw.get("objects")),
        "kept": raw.get("kept") is not False,
    }


def _object_names(project: TxtInOutProject, graph: BasinGraph | None) -> dict[str, list[str]]:
    names: dict[str, list[str]] = {"one": []}
    if graph is not None:
        names["channel"] = [c.name for c in sorted(graph.channels.values(), key=lambda c: c.id)]
        names["aquifer"] = [a.name for a in sorted(graph.aquifers.values(), key=lambda a: a.id)]
        names["reservoir"] = [r.name for r in sorted(graph.reservoirs.values(), key=lambda r: r.id)]
        names["lsu"] = [u.name for u in sorted(graph.routing_units.values(), key=lambda u: u.id)]
    if project.hru_con is not None:
        names["hru"] = [r.name for r in project.hru_con.rows]
    return names


__all__ = ["KEEP_FILE", "keep_options", "kept_outputs", "read_run_keep", "write_run_keep"]
