"""The calibrated model: what a finished calibration gives, ready for the Evaluation.

Run when the calibration's last block ends, and again from the
Calibration screen. From the last block's accepted sets:

* ``final_ranges.csv`` in the calibration folder: per parameter of the
  last block, its change type, the range it started from
  (``initial_min``, ``initial_max``) and the range of the accepted sets
  (``final_min``, ``final_max``).
* In the project's output cache (``swatplus_studio_v1/app/cache/outputs/TxtInOut/``),
  beside the parquet copies of the last run's outputs that the
  Evaluation reads, the calibrated model ``v<N>``:

  * ``channel_sdmorph_day.calibrated-v<N>.parquet`` and ``..._mon...``:
    per gauge channel and date, the mean flow of the accepted sets
    (``flo_out``) and their 2.5 and 97.5 percentiles (``flo_out_p025``,
    ``flo_out_p975``, the 95PPU band); the monthly values come from each
    set's means of complete months;
  * ``<file>.calibrated-v<N>.parquet`` for each output the runs kept
    (the Run screen's Keep column): the mean of the accepted sets per
    date and object;
  * ``calibrated-v<N>.json``: its label ("Calibrated model v1 (73
    accepted runs)"), the calibration, the accepted sets and the window.

* The calibration's worker copies go.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import numpy as np
import pandas as pd

from swatplus_studio.calibration.config import CalibrationConfig, Window
from swatplus_studio.runner.sampling import DECIMALS, ParameterRange
from swatplus_studio.runner.store import STORE_NAME, RunStore

FINAL_RANGES: Final = "final_ranges.csv"
BAND: Final = (2.5, 97.5)  # the percentiles of the accepted sets around their mean
MODEL_PREFIX: Final = "calibrated-"
SCORES: Final = "scores.csv"


@dataclass(frozen=True)
class CalibratedModel:
    """What :func:`postprocess` wrote."""

    id: str  # calibrated-v1
    label: str  # Calibrated model v1 (73 accepted runs)
    accepted: int
    final_ranges: pd.DataFrame
    files: tuple[Path, ...]


def last_step(config: CalibrationConfig) -> str:
    """The calibration's last block, after which it is post-processed."""
    return f"{config.iterations[-1].name}/runs"


def model_id(root: Path) -> str:
    """``calibrated-v1`` for the calibration in ``.../v1``."""
    return f"{MODEL_PREFIX}{Path(root).name}"


def model_label(root: Path, accepted: int) -> str:
    """``Calibrated model v1 (73 accepted runs)``."""
    runs = "run" if accepted == 1 else "runs"
    return f"Calibrated model {Path(root).name} ({accepted} accepted {runs})"


def postprocess(
    config: CalibrationConfig,
    root: Path,
    *,
    cache_dir: Path,
    channel_names: dict[int, str],
    workers_dir: Path | None = None,
) -> CalibratedModel:
    """Write the calibrated model of the calibration at ``root`` (see the module docstring).

    ``cache_dir`` is the project's output cache, ``channel_names`` the
    channels' names in ``chandeg.con`` by id (the names the Evaluation
    pairs the stations with). Raises ``ValueError`` when the last block
    has not finished or accepted no set.
    """
    root = Path(root)
    folder = root / config.iterations[-1].name / "runs"
    if not (folder / SCORES).is_file():
        raise ValueError(f"{last_step(config)} has not finished: nothing to post-process")
    scores = pd.read_csv(folder / SCORES)
    accepted = scores[scores["accepted"].astype(bool)]
    if accepted.empty:
        raise ValueError(f"{last_step(config)} accepted no parameter set: nothing to post-process")
    ids = [int(r) for r in accepted["run_id"]]
    ranges = final_ranges(config, accepted)
    ranges.to_csv(root / FINAL_RANGES, index=False)

    store = RunStore(folder / STORE_NAME)
    model = model_id(root)
    cache_dir.mkdir(parents=True, exist_ok=True)
    for old in cache_dir.glob(f"*.{model}.parquet"):
        old.unlink()
    files = list(flow_bands(store, ids, config.window, cache_dir, model, channel_names))
    for kept in config.keep:
        for step in kept.steps:
            name = kept.table(step)
            try:
                table = store.load(name, ids)
            except KeyError:
                continue
            path = cache_dir / f"{name}.{model}.parquet"
            mean_of_runs(table).to_parquet(path, index=False)
            files.append(path)
    label = model_label(root, len(ids))
    meta = {
        "id": model,
        "label": label,
        "calibration": root.name,
        "folder": root.as_posix(),
        "accepted": len(ids),
        "band": list(BAND),
        "window": {
            "start": None if config.window.start is None else config.window.start.isoformat(),
            "end": None if config.window.end is None else config.window.end.isoformat(),
        },
        "files": [p.name for p in files],
        "made_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    (cache_dir / f"{model}.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    if workers_dir is not None:
        shutil.rmtree(workers_dir, ignore_errors=True)
    return CalibratedModel(
        id=model, label=label, accepted=len(ids), final_ranges=ranges, files=tuple(files)
    )


def final_ranges(config: CalibrationConfig, accepted: pd.DataFrame) -> pd.DataFrame:
    """Per parameter of the last block: change type, initial range, range of the accepted sets."""
    initial: dict[str, ParameterRange] = {p.key: p for p in config.parameters}
    for iteration in config.iterations:
        for added in iteration.add_parameters:
            initial.setdefault(added.key, added)
    rows = []
    for key, start in initial.items():
        if key not in accepted.columns:
            continue  # dropped before the last block
        values = accepted[key].astype(float)
        rows.append(
            {
                "parameter": key,
                "change": start.change,
                "initial_min": start.min,
                "initial_max": start.max,
                "final_min": round(float(values.min()), DECIMALS),
                "final_max": round(float(values.max()), DECIMALS),
            }
        )
    return pd.DataFrame(
        rows,
        columns=["parameter", "change", "initial_min", "initial_max", "final_min", "final_max"],
    )


def read_models(cache_dir: Path, prefix: str = MODEL_PREFIX) -> list[dict[str, Any]]:
    """The models in ``cache_dir`` whose id starts with ``prefix``, newest first (their ``.json``).

    The calibrated models by default; the validations with ``validated-``.
    """
    models = []
    for path in Path(cache_dir).glob(f"{prefix}*.json"):
        try:
            meta = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(meta, dict) and meta.get("id") == path.stem:
            models.append(meta)
    return sorted(
        models, key=lambda m: _version(str(m.get("calibration") or m.get("id", ""))), reverse=True
    )


def read_band(cache_dir: Path, model: str, timestep: str) -> pd.DataFrame | None:
    """A model's flow band at ``timestep`` (``date, unit, name, flo_out, ..._p025, ..._p975``)."""
    step = "day" if timestep == "daily" else "mon"
    path = Path(cache_dir) / f"channel_sdmorph_{step}.{model}.parquet"
    if not path.is_file():
        return None
    frame = pd.read_parquet(path)
    frame["date"] = pd.to_datetime(frame["date"])
    return frame


def flow_bands(
    store: RunStore,
    ids: Sequence[int],
    window: Window,
    cache_dir: Path,
    model: str,
    channel_names: dict[int, str],
) -> list[Path]:
    """Write a model's daily and monthly flow band (``channel_sdmorph_<step>.<model>.parquet``).

    Per gauge channel and date over ``window``: the mean flow of the runs
    ``ids`` and their 2.5 and 97.5 percentiles.
    """
    from swatplus_studio.observed.evaluate import monthly_means

    try:
        flow = store.load("flow", list(ids))
    except KeyError:
        return []
    flow["date"] = pd.to_datetime(flow["date"])
    start, end = window.start, window.end
    if start is not None:
        flow = flow[flow["date"] >= pd.Timestamp(start)]
    if end is not None:
        flow = flow[flow["date"] <= pd.Timestamp(end)]
    written = []
    for step in ("day", "mon"):
        frames = []
        for column in (c for c in flow.columns if c.startswith("cha")):
            unit = int(column[3:])
            wide = flow.pivot_table(index="date", columns="run_id", values=column)
            if step == "mon":
                wide = monthly_means(wide).dropna(how="all")
            values = wide.to_numpy(dtype=float)
            low, high = np.nanpercentile(values, BAND, axis=1)
            frames.append(
                pd.DataFrame(
                    {
                        "date": wide.index,
                        "unit": unit,
                        "name": channel_names.get(unit, column),
                        "flo_out": np.nanmean(values, axis=1),
                        "flo_out_p025": low,
                        "flo_out_p975": high,
                    }
                )
            )
        if frames:
            path = cache_dir / f"channel_sdmorph_{step}.{model}.parquet"
            pd.concat(frames, ignore_index=True).to_parquet(path, index=False)
            written.append(path)
    return written


def mean_of_runs(table: pd.DataFrame) -> pd.DataFrame:
    """The mean over runs of a kept table, per date (when it has one) and object."""
    keys = [c for c in ("date", "name") if c in table.columns]
    values = [c for c in table.columns if c not in (*keys, "run_id")]
    return table.groupby(keys, sort=True)[values].mean().reset_index()


def _version(name: str) -> int:
    digits = name.rsplit("v", 1)[-1]
    return int(digits) if digits.isdigit() else -1


__all__ = [
    "BAND",
    "FINAL_RANGES",
    "CalibratedModel",
    "final_ranges",
    "flow_bands",
    "last_step",
    "mean_of_runs",
    "model_id",
    "model_label",
    "postprocess",
    "read_band",
    "read_models",
]
