"""UI-facing Pydantic view-models for the ``swatplus-ai serve`` HTTP API.

Every class here is deliberately named after its TypeScript counterpart in
``ui/src/lib/schemas.ts`` (``ProjectMeta`` → ``ProjectMeta`` interface,
``FindingVM`` → ``FindingVM`` interface, etc.). Names never collide with
domain classes elsewhere in ``swatplus_ai`` — a reader seeing ``FindingVM``
knows immediately it belongs to the API layer, not the diagnostic engine's
:class:`~swatplus_ai.diagnostics.finding.Finding`.

All models emit JSON with ``camelCase`` keys (via ``alias_generator``) so
the TS types feel native on the UI side. ``populate_by_name=True`` keeps
server-side Python happy writing snake_case field names in kwargs.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

Severity = Literal["info", "warning", "error"]


def _vm_config() -> ConfigDict:
    return ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        frozen=True,
        extra="forbid",
    )


class Citation(BaseModel):
    """One citation attached to a finding or LLM response."""

    model_config = _vm_config()

    id: str
    label: str
    source: str


class FindingVM(BaseModel):
    """UI-shaped view of a :class:`~swatplus_ai.diagnostics.finding.Finding`.

    The domain ``Finding`` stores a rendered ``message`` plus raw evidence
    (``dict``) and a rule-ref string; the UI wants a 4-panel layout (title
    / evidence / explanation / suggestion) plus Citation records. The
    adapter fills what the current domain has and leaves ``explanation``
    and ``suggestion`` empty when the rule set doesn't provide them —
    that gap is intentional and will close as rules grow richer.
    """

    model_config = _vm_config()

    id: str
    rule_id: str
    severity: Severity
    title: str
    location: str
    evidence: str
    explanation: str
    suggestion: str
    citations: tuple[Citation, ...]


class ProjectMeta(BaseModel):
    """Landing-page snapshot of a parsed SWAT+ project.

    Supersets :class:`~swatplus_ai.prompts.builder.ProjectSummary` with the
    fields the UI Home screen asks for (outlet lat/lon, biome, ready-to-run
    flag, etc.). Fields the current parser can't populate yet are typed as
    ``str`` / ``float`` with empty-string or ``0.0`` defaults rather than
    ``Optional`` so the TS surface stays simple — the UI can render ``""``
    as "unknown" without adding null checks to every label.
    """

    model_config = _vm_config()

    name: str
    path: str
    simulation_start: str
    simulation_end: str
    warmup_years: int
    subbasins: int
    hrus: int
    channels: int
    weather_stations: int
    model_version: str
    outfall_channel: str
    climate: str
    area_km2: float
    ready_to_run: bool
    outlet_lat: float
    outlet_lon: float
    biome: str


class LanduseSlice(BaseModel):
    """One class row in the Home landuse donut chart."""

    model_config = _vm_config()

    class_name: str
    name: str
    pct: float
    area_km2: float


class GaugeFitVM(BaseModel):
    """One gauge at one time step, as the Evaluation screen lists it.

    Built from :class:`swatplus_ai.observed.GaugeFit`. Metric values are
    ``None`` when undefined or when the gauge was skipped; ``note`` then
    says why. Ratings are left to the UI's Moriasi table, as for the
    other metric views.
    """

    model_config = _vm_config()

    code: str
    channel: str | None
    timestep: Literal["daily", "monthly"]
    window_start: str | None
    window_end: str | None
    n_pairs: int
    nse: float | None
    kge: float | None
    pbias: float | None
    r2: float | None
    note: str | None


class AssistantInfoVM(BaseModel):
    """Which LLM answers the UI's assistant bar (``GET /api/assistant``)."""

    model_config = _vm_config()

    connected: bool
    provider: str | None
    model: str | None


# ---- Calibration (Module 2): one calibration folder, as ``swatplus-ai calibrate`` writes it ----

MorrisGroup = Literal[
    "High importance + interaction", "High importance", "Low importance", "Not screened"
]
CalibrationScale = Literal["annual", "monthly", "daily"]
BlockStatus = Literal["finished", "running", "stopped", "waiting"]


class CalibrationStepVM(BaseModel):
    """One batch of runs (a block's step), counted from its ``runs.sqlite``."""

    model_config = _vm_config()

    step: str
    total: int
    ok: int
    failed: int
    timeout: int
    pending: int
    mean_seconds: float | None
    finished: bool


class BlockParameterVM(BaseModel):
    """One parameter of a block: the range it tests and, once the block ran, what it found.

    ``range_from`` is ``initial`` (the configuration's range) or
    ``previous`` (narrowed by the calibration block before); the UI sets
    ``edited`` on a range changed on the page. ``active`` is false for a
    parameter the iteration drops. Sensitivity blocks fill ``mu_star``,
    ``sigma`` and ``group``, calibration blocks ``new_min`` and ``new_max``.
    """

    model_config = _vm_config()

    key: str
    name: str
    change: Literal["absval", "pctchg", "abschg"]
    active: bool
    min: float
    max: float
    range_from: Literal["initial", "previous", "edited"]
    mu_star: float | None
    sigma: float | None
    group: MorrisGroup | None
    new_min: float | None
    new_max: float | None


class CalibrationScoresVM(BaseModel):
    """The criteria of one run; relative errors as fractions."""

    model_config = _vm_config()

    e_rc: float | None
    e_bfi: float | None
    e_et: float | None
    nse: float | None
    kge: float | None
    e_agg: float | None


class SensitivitySettingsVM(BaseModel):
    model_config = _vm_config()

    trajectories: int
    delta: float


class CalibrationSettingsVM(BaseModel):
    """Runs and acceptance limits of a calibration block (tolerances in percent)."""

    model_config = _vm_config()

    runs: int
    rc_pct: float
    bfi_pct: float
    et_pct: float
    nse_min: float | None
    kge_min: float | None


class SensitivityBlockVM(BaseModel):
    """A Morris screening (an iteration's ``morris`` step)."""

    model_config = _vm_config()

    id: str
    kind: Literal["sensitivity"]
    scale: CalibrationScale
    status: BlockStatus
    progress: CalibrationStepVM | None
    parameters: tuple[BlockParameterVM, ...]
    settings: SensitivitySettingsVM


class CalibrationBlockVM(BaseModel):
    """An iteration's sampled runs; ``best`` is the accepted run with the lowest ``e_agg``."""

    model_config = _vm_config()

    id: str
    kind: Literal["calibration"]
    scale: CalibrationScale
    status: BlockStatus
    progress: CalibrationStepVM | None
    parameters: tuple[BlockParameterVM, ...]
    settings: CalibrationSettingsVM
    accepted: int | None
    best: CalibrationScoresVM | None


class CalibrationValidationVM(BaseModel):
    """The split-sample validation of the last block's accepted sets."""

    model_config = _vm_config()

    first_year: int
    last_year: int
    warmup_years: int
    status: BlockStatus
    runs: int | None
    ok: int | None
    accepted: int | None


class CalibrationWindowVM(BaseModel):
    model_config = _vm_config()

    start: str | None
    end: str | None


class CalibrationGaugesVM(BaseModel):
    """Gauge channels by role, as names when the served project has them."""

    model_config = _vm_config()

    rc: tuple[str, ...]
    fit: tuple[str, ...]
    bfi: tuple[str, ...]


class CalibrationViewVM(BaseModel):
    """A calibration as the Calibration screen shows it (``GET /api/calibration``).

    One sensitivity block and one calibration block per iteration, or
    only a calibration block when the iteration reuses the previous
    Morris classes. ``root`` is the calibration folder (``folder`` its
    name, ``<name>_v<N>``), which does not exist yet for a calibration
    not started: every block is then waiting.
    """

    model_config = _vm_config()

    name: str
    folder: str
    root: str
    seed: int
    sampling: Literal["lhs", "random"]
    workers: int
    window: CalibrationWindowVM
    gauges: CalibrationGaugesVM
    blocks: tuple[
        Annotated[SensitivityBlockVM | CalibrationBlockVM, Field(discriminator="kind")], ...
    ]
    validation: CalibrationValidationVM | None


__all__ = [
    "AssistantInfoVM",
    "BlockParameterVM",
    "BlockStatus",
    "CalibrationBlockVM",
    "CalibrationGaugesVM",
    "CalibrationScale",
    "CalibrationScoresVM",
    "CalibrationSettingsVM",
    "CalibrationStepVM",
    "CalibrationValidationVM",
    "CalibrationViewVM",
    "CalibrationWindowVM",
    "Citation",
    "FindingVM",
    "GaugeFitVM",
    "LanduseSlice",
    "MorrisGroup",
    "ProjectMeta",
    "SensitivityBlockVM",
    "SensitivitySettingsVM",
    "Severity",
]
