"""The validation of a model: its runs over years it was not fitted on, ready for the Evaluation.

A model is the last run (Run SWAT+: the project as it is, one run) or a
calibrated model (every accepted set of the calibration's last block).
:func:`run_validation` runs it over a period of its own, in a batch at
``swatplus_studio_v1/runs/validation/v<N>/runs`` (resumed when started
again), each run with:

* the period: ``time.sim`` from the first to the last day, ``print.prt``
  printing after the warm-up years (:func:`~swatplus_studio.runner.project_run.write_run_setup`);
* the outputs the Validation screen prints (the Run screen's choices to
  start from), plus the average annual HRU and aquifer balances the
  Evaluation's balance reads (:data:`BALANCE_KEPT`);
* the daily flow at the channels of the stations paired on Home.

``validation.json`` beside the batch keeps what it ran (:class:`ValidationSpec`).
:func:`postprocess_validation` then writes the validated model
``validated-v<N>`` in the project's output cache, as the calibrated
models are written: the daily and monthly flow band at the gauge
channels over the years compared, the mean of the runs of each kept
output, and ``validated-v<N>.json`` (label, model, period, runs).
"""

from __future__ import annotations

import json
import shutil
import threading
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Final, Self

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, model_validator

from swatplus_studio.calibration.config import CalibrationConfig, Window
from swatplus_studio.calibration.outputs import RunOutputs, make_extractor
from swatplus_studio.calibration.postprocess import (
    BAND,
    MODEL_PREFIX,
    SCORES,
    flow_bands,
    mean_of_runs,
)
from swatplus_studio.observed.gauges import ChannelPosition
from swatplus_studio.runner.engine import Extractor, RunResult, next_batch_dir, run_batch
from swatplus_studio.runner.keep import KeptOutput, read_kept
from swatplus_studio.runner.prints import write_object_prt
from swatplus_studio.runner.project_run import PrintObject, PrintOptions, RunSetup, write_run_setup
from swatplus_studio.runner.sampling import ParameterRange
from swatplus_studio.runner.store import STORE_NAME, RunStore

SPEC_NAME: Final = "validation.json"
VALIDATED_PREFIX: Final = "validated-"
LAST_RUN: Final = "last"

# What every validation run keeps for the Evaluation's balance of the
# validated model: the average annual HRU water, nutrient and loss balances
# and the aquifers, every variable and object.
BALANCE_KEPT: Final[tuple[KeptOutput, ...]] = tuple(
    KeptOutput(name=name, steps=("avann",)) for name in ("hru_wb", "hru_nb", "hru_ls", "aquifer")
)

Progress = Callable[[RunResult, int, int], None]


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ValidationPeriod(_Model):
    """The days a validation simulates, the first ``warmup_years`` not compared."""

    start: date
    end: date
    warmup_years: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.end < self.start:
            raise ValueError(f"the validation ends ({self.end}) before it starts ({self.start})")
        if self.compared_start > self.end:
            raise ValueError(
                f"{self.warmup_years} warm-up years leave nothing to compare in "
                f"{self.start} to {self.end}"
            )
        return self

    @property
    def compared_start(self) -> date:
        """The first day compared: the first day, ``warmup_years`` later (1 March for 29 February)."""
        year = self.start.year + self.warmup_years
        try:
            return self.start.replace(year=year)
        except ValueError:
            return date(year, 3, 1)

    @property
    def window(self) -> Window:
        """The years compared."""
        return Window(start=self.compared_start, end=self.end)


class ValidationSpec(_Model):
    """What a validation runs (``validation.json``)."""

    model: str  # "last" or "calibrated-v1"
    model_label: str  # as the Evaluation names it
    project: Path
    executable: Path | tuple[str, ...]
    period: ValidationPeriod
    step: int = 0  # the time step (time.sim steps a day), the Run screen's
    parameters: tuple[ParameterRange, ...] = ()
    sets: tuple[dict[str, float], ...] = Field(min_length=1)  # one {} for the last run
    gauges: tuple[int, ...] = ()  # the channels of the stations paired on Home
    positions: dict[int, ChannelPosition] = Field(default_factory=dict)
    outputs: tuple[PrintObject, ...] = ()
    options: PrintOptions
    kept: tuple[KeptOutput, ...] = ()
    workers: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        keys = {p.key for p in self.parameters}
        for number, values in enumerate(self.sets, start=1):
            if set(values) != keys:
                raise ValueError(
                    f"set {number} does not give the model's parameters {sorted(keys)}"
                )
        return self

    def run_outputs(self) -> RunOutputs:
        return RunOutputs(gauges=self.gauges, positions=self.positions, kept=self.kept)


def validation_label(model: str, runs: int, years: str | None = None) -> str:
    """``Validated model v1 (7 runs)`` for ``calibrated-v1``, or ``Validated last run (Run SWAT+)``.

    The version is the calibrated model's, not the validation's folder.
    ``years`` (``1996-2013``) tells apart two validations of one model.
    """
    when = f", {years}" if years else ""
    if model == LAST_RUN:
        return f"Validated last run{when} (Run SWAT+)"
    version = model.removeprefix(MODEL_PREFIX)
    return f"Validated model {version}{when} ({runs} {'run' if runs == 1 else 'runs'})"


def _compared_years(meta: Mapping[str, Any]) -> str | None:
    """``1996\u20132013``: the years a validation's ``.json`` compared (after its warm-up)."""
    try:
        period = ValidationPeriod.model_validate(meta["period"])
    except (KeyError, ValueError):
        return None
    first, last = period.compared_start.year, period.end.year
    return str(first) if first == last else f"{first}\u2013{last}"


def labelled(metas: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The validated models' ``.json`` with their names made from what they validated.

    Two validations of one model show their years; two with the same
    years also show their folder (``validation v2``).
    """
    out = [dict(m) for m in metas]
    validated = [m for m in out if str(m.get("id", "")).startswith(VALIDATED_PREFIX)]
    per_model: dict[str, int] = {}
    for m in validated:
        per_model[str(m.get("model"))] = per_model.get(str(m.get("model")), 0) + 1
    for m in validated:
        model = str(m.get("model", LAST_RUN))
        runs = int(m.get("runs") or 1)
        years = _compared_years(m) if per_model[model] > 1 else None
        m["label"] = validation_label(model, runs, years)
    seen: dict[str, int] = {}
    for m in validated:
        seen[m["label"]] = seen.get(m["label"], 0) + 1
    for m in validated:
        if seen[m["label"]] > 1:
            m["label"] = f"{m['label']} (validation {m.get('validation', '')})"
    return out


def validated_id(root: Path) -> str:
    """``validated-v1`` for the validation in ``.../v1``."""
    return f"{VALIDATED_PREFIX}{Path(root).name}"


def new_validation_dir(runs_dir: Path) -> Path:
    """The next ``v<N>`` in the project's ``runs/validation`` (not created)."""
    return next_batch_dir(runs_dir)


def merged_kept(kept: Sequence[KeptOutput]) -> tuple[KeptOutput, ...]:
    """``kept`` with :data:`BALANCE_KEPT` added; a row in both keeps everything at every step of either."""
    rows = {k.name: k for k in kept}
    for extra in BALANCE_KEPT:
        own = rows.get(extra.name)
        if own is None:
            rows[extra.name] = extra
        else:
            steps = tuple(dict.fromkeys((*own.steps, *extra.steps)))
            rows[extra.name] = KeptOutput(name=extra.name, steps=steps)
    return tuple(rows.values())


def printed(outputs: Sequence[PrintObject], kept: Sequence[KeptOutput]) -> tuple[PrintObject, ...]:
    """The screen's print.prt rows, with every row and step that ``kept`` reads turned on."""
    needed: dict[str, set[str]] = {}
    for k in kept:
        needed.setdefault(k.name, set()).update(k.steps)
    rows = []
    for row in outputs:
        steps = needed.get(row.name, set())
        rows.append(row.model_copy(update={s: True for s in steps}) if steps else row)
    return tuple(rows)


def calibrated_sets(
    meta: Mapping[str, Any],
) -> tuple[tuple[ParameterRange, ...], tuple[dict[str, float], ...]]:
    """The parameters and accepted sets of a calibrated model (its ``.json`` in the cache).

    Read from the calibration's folder: its ``calibration.json`` and the
    last block's ``scores.csv``.
    """
    root = Path(str(meta.get("folder", "")))
    config = CalibrationConfig.model_validate_json(
        (root / "calibration.json").read_text(encoding="utf-8")
    )
    scores = pd.read_csv(root / config.iterations[-1].name / "runs" / SCORES)
    accepted = scores[scores["accepted"].astype(bool)]
    if accepted.empty:
        raise ValueError(f"{meta.get('label', root.name)}: no accepted set to validate")
    initial: dict[str, ParameterRange] = {p.key: p for p in config.parameters}
    for iteration in config.iterations:
        for added in iteration.add_parameters:
            initial.setdefault(added.key, added)
    ranges = tuple(r for key, r in initial.items() if key in accepted.columns)
    sets = tuple({r.key: float(row[r.key]) for r in ranges} for _, row in accepted.iterrows())
    return ranges, sets


def run_validation(
    spec: ValidationSpec,
    root: Path,
    *,
    workers_dir: Path,
    graph: Any,
    progress: Progress | None = None,
    cancel: threading.Event | None = None,
) -> RunStore:
    """Run (or resume) the validation ``spec`` in ``root``; return its batch's store."""
    from swatplus_studio.project_state import resolve_txtinout_dir

    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    (root / SPEC_NAME).write_text(spec.model_dump_json(indent=2) + "\n", encoding="utf-8")
    txtinout = resolve_txtinout_dir(Path(spec.project))
    outputs = spec.run_outputs()
    setup = RunSetup(
        start=spec.period.start,
        end=spec.period.end,
        warmup_years=spec.period.warmup_years,
        outputs=printed(spec.outputs, spec.kept),
        options=spec.options,
        step=spec.step,
    )

    def configure(worker: Path) -> None:
        # The screen's prints and period (not a calibration's trimmed
        # print.prt), then object.prt for the gauges' daily flow.
        write_run_setup(worker, setup, keep_original=False)
        if spec.gauges:
            write_object_prt(worker, spec.gauges, inflow=outputs.inflow_gauges)

    extract: Extractor
    if spec.gauges:
        extract = make_extractor(graph, outputs)
    else:  # no station paired on Home: the kept outputs only

        def extract(worker: Path) -> dict[str, pd.DataFrame]:
            return read_kept(worker, spec.kept)

    return run_batch(
        txtinout,
        root / "runs",
        [p.parameter() for p in spec.parameters],
        list(spec.sets),
        executable=spec.executable,
        extract=extract,
        configure=configure,
        settings=outputs.settings() | {"period": spec.period.model_dump(mode="json")},
        workers=spec.workers,
        workers_dir=workers_dir,
        progress=progress,
        cancel=cancel,
    )


def postprocess_validation(
    spec: ValidationSpec,
    root: Path,
    *,
    cache_dir: Path,
    channel_names: dict[int, str],
    workers_dir: Path | None = None,
) -> dict[str, Any]:
    """Write the validated model of the validation at ``root`` (see the module docstring)."""
    root = Path(root)
    store = RunStore(root / "runs" / STORE_NAME)
    runs = store.runs()
    ids = [int(r) for r in runs.loc[runs["status"] == "ok", "run_id"]]
    if not ids:
        raise ValueError("no validation run ended well: nothing to show in the Evaluation")
    model = validated_id(root)
    cache_dir.mkdir(parents=True, exist_ok=True)
    for old in cache_dir.glob(f"*.{model}.parquet"):
        old.unlink()
    files = flow_bands(store, ids, spec.period.window, cache_dir, model, channel_names)
    # flow_bands finds no "flow" table without gauges: the kept outputs only.
    for kept in spec.kept:
        for step in kept.steps:
            name = kept.table(step)
            try:
                table = store.load(name, ids)
            except KeyError:
                continue
            path = cache_dir / f"{name}.{model}.parquet"
            mean_of_runs(table).to_parquet(path, index=False)
            files.append(path)
    label = validation_label(spec.model, len(ids))
    meta = {
        "id": model,
        "label": label,
        "validation": root.name,
        "folder": root.as_posix(),
        "model": spec.model,
        "model_label": spec.model_label,
        # several runs give a mean and a band; one run is that run
        "accepted": None if spec.model == LAST_RUN else len(ids),
        "runs": len(ids),
        "band": list(BAND),
        "period": spec.period.model_dump(mode="json"),
        "files": [p.name for p in files],
        "made_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    (cache_dir / f"{model}.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    if workers_dir is not None:
        shutil.rmtree(workers_dir, ignore_errors=True)
    return meta


def is_model_source(source: str) -> bool:
    """Whether ``source`` names a calibrated or a validated model (not the last run)."""
    return source.startswith((MODEL_PREFIX, VALIDATED_PREFIX))


__all__ = [
    "BALANCE_KEPT",
    "LAST_RUN",
    "SPEC_NAME",
    "VALIDATED_PREFIX",
    "ValidationPeriod",
    "ValidationSpec",
    "calibrated_sets",
    "is_model_source",
    "labelled",
    "merged_kept",
    "new_validation_dir",
    "postprocess_validation",
    "printed",
    "run_validation",
    "validated_id",
    "validation_label",
]
