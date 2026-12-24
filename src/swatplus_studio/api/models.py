"""UI-facing Pydantic view-models for the ``swatplus-studio serve`` HTTP API.

Every class here is deliberately named after its TypeScript counterpart in
``ui/src/lib/schemas.ts`` (``ProjectMeta`` → ``ProjectMeta`` interface,
``FindingVM`` → ``FindingVM`` interface, etc.). Names never collide with
domain classes elsewhere in ``swatplus_studio`` — a reader seeing ``FindingVM``
knows immediately it belongs to the API layer, not the diagnostic engine's
:class:`~swatplus_studio.diagnostics.finding.Finding`.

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
    """UI-shaped view of a :class:`~swatplus_studio.diagnostics.finding.Finding`.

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

    Supersets :class:`~swatplus_studio.prompts.builder.ProjectSummary` with the
    fields the UI Home screen asks for (outlet lat/lon, biome, ready-to-run
    flag, etc.). Fields the current parser can't populate yet are typed as
    ``str`` / ``float`` with empty-string or ``0.0`` defaults rather than
    ``Optional`` so the TS surface stays simple — the UI can render ``""``
    as "unknown" without adding null checks to every label.
    """

    model_config = _vm_config()

    name: str
    # Whether the user named the project (else ``name`` is its folder's).
    named: bool = False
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
    # The SWAT+ Studio project open in the folder (1 for swatplus_studio_v1, 2 for
    # swatplus_studio_v2...), and how many the folder has ("Restart project").
    subproject: int = 1
    subprojects: int = 1


class SubprojectVM(BaseModel):
    """One SWAT+ Studio project in a TxtInOut (``POST /api/project/subprojects``)."""

    model_config = _vm_config()

    number: int
    folder: str
    first_opened: str | None
    last_opened: str | None
    runs: int
    calibrations: int


class LanduseSlice(BaseModel):
    """One class row in the Home landuse donut chart."""

    model_config = _vm_config()

    class_name: str
    name: str
    pct: float
    area_km2: float


class GaugeFitVM(BaseModel):
    """One gauge at one time step, as the Evaluation screen lists it.

    Built from :class:`swatplus_studio.observed.GaugeFit`. Metric values are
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
    p_factor: float | None = None
    """A calibrated model only: the share of the observed inside its 95 % band."""
    r_factor: float | None = None
    """A calibrated model only: the band's mean width over the observed's
    standard deviation (population, divisor n)."""
    band_note: str | None = None
    """Why a factor is ``None`` for a calibrated model (no band at the gauge, too few dates...)."""


class HydrographPointVM(BaseModel):
    """One step of ``GET /api/hydrograph``: what Streamflow at gauges draws.

    The points cover every day (or month end) of the gauge's common window,
    so a gap stays where it is in time: ``observed`` or ``simulated`` is
    ``None`` on a step without that value. A gauge without an observed
    value in the last run's period gets the run's simulated flow at its
    channel, with ``observed`` ``None`` throughout. ``low`` and ``high`` (a
    calibrated model's 2.5 and 97.5 percentiles) are left out for the last
    run, and ``None`` on a step without the band.
    """

    model_config = _vm_config()

    date: str
    observed: float | None
    simulated: float | None
    low: float | None = None
    high: float | None = None


class ThresholdVM(BaseModel):
    """One threshold of a rule: its default and the value the project uses."""

    model_config = _vm_config()

    name: str
    label: str
    unit: str
    default: float
    value: float


class RuleSettingVM(BaseModel):
    """One rule as the Settings tab shows it, with the project's choices.

    ``origin`` is ``swatplus_check_editor_original`` for the rules that
    reproduce the SWAT+ Editor's model check, ``swatplus_studio`` for the app's
    own; ``parameters`` are the limits it tests a value against (none for a
    rule that only finds something or not).
    """

    model_config = _vm_config()

    id: str
    origin: Literal["swatplus_check_editor_original", "swatplus_studio"]
    origin_label: str
    category: str
    category_label: str
    severity: Literal["info", "warning", "error"]
    stages: list[str]
    description: str
    caveat: str | None
    enabled: bool
    parameters: list[ThresholdVM]


class RuleSettingsVM(BaseModel):
    """Every rule with the open project's choices (``GET /api/rules/settings``)."""

    model_config = _vm_config()

    rules: list[RuleSettingVM]
    changed: bool
    """The project turned some rule off or changed some threshold."""


class AssistantInfoVM(BaseModel):
    """Which LLM answers the UI's AI features (``GET /api/assistant``), and what is saved.

    ``use`` says how the answers are paid: ``plan`` (the user's ChatGPT
    plan), ``api_key`` (billed to the provider's account, per request) or
    ``offline`` (the mock, no AI). ``saved`` lists the providers with a
    credential on this computer, never its value; ``choice`` is the one the
    user chose (``off`` for no AI), ``None`` before any choice.
    """

    model_config = _vm_config()

    connected: bool
    provider: str | None
    model: str | None
    use: Literal["plan", "api_key", "offline"] | None = None
    saved: list[str] = []
    choice: str | None = None
    store_problem: str | None = None
    """Why this computer's credential store could not be read, when it could not."""
    chatgpt_account: str | None = None
    """The ChatGPT account the next sign-in continues with (its email), when one is registered."""
    verified: bool = False
    """The AI in use has answered a question since the app started (a saved key is not checked
    with a paid call)."""


class SetupCheckStatusVM(BaseModel):
    """The setup check of the open project (``GET`` / ``POST /api/setup-check``).

    ``idle`` until the UI runs it; ``running`` while the project is read
    (``stage`` ``reading``, one step per file) and the setup rules run
    (``rules``, one step per rule); ``done`` with the findings, or
    ``failed`` with the reason.
    """

    model_config = _vm_config()

    state: Literal["idle", "running", "done", "failed"]
    stage: Literal["reading", "rules"] | None = None
    done: int = 0
    total: int = 0
    item: str | None = None
    findings: list[FindingVM] | None = None
    checked_at: str | None = None
    error: str | None = None


# ---- Calibration (Module 2): one calibration folder, as ``swatplus-studio calibrate`` writes it ----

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


class CalibrationRangeVM(BaseModel):
    model_config = _vm_config()

    key: str
    min: float
    max: float


class CalibrationRunVM(BaseModel):
    """One run of a finished step: its parameter values and criteria (relative errors as fractions)."""

    model_config = _vm_config()

    run_id: int
    status: str
    accepted: bool
    values: dict[str, float]
    e_rc: float | None
    e_bfi: float | None
    e_et: float | None
    nse: float | None
    kge: float | None
    e_agg: float | None


class CalibrationRunsVM(BaseModel):
    """Every run of a finished block, for dotty plots (``GET /api/calibration/runs``)."""

    model_config = _vm_config()

    block: str
    parameters: tuple[CalibrationRangeVM, ...]
    runs: tuple[CalibrationRunVM, ...]


class CalibrationHydroPointVM(BaseModel):
    model_config = _vm_config()

    date: str
    observed: float | None
    low: float | None
    high: float | None
    best: float | None


class CalibrationHydrographVM(BaseModel):
    """The accepted runs' flow at a gauge as a band, with the best run and the observed flow.

    ``GET /api/calibration/hydrograph``: daily means for a daily block,
    monthly means otherwise; m3/s.
    """

    model_config = _vm_config()

    block: str
    gauge: int
    gauge_name: str
    step: Literal["daily", "monthly"]
    accepted: int
    best_run: int | None
    points: tuple[CalibrationHydroPointVM, ...]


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


# ---- Balance (Module 3): average annual water, nutrient and carbon balance ----


class AquiferBalanceVM(BaseModel):
    """Aquifer terms of a subbasin or the basin, in mm over its land area."""

    model_config = _vm_config()

    recharge: float | None
    return_flow: float | None
    revap: float | None
    deep_seepage: float | None


class WaterBalanceVM(BaseModel):
    """Water terms in mm per year; ``aquifer`` is None for an HRU."""

    model_config = _vm_config()

    precip: float | None
    snowfall: float | None
    snowmelt: float | None
    irrigation: float | None
    pet: float | None
    et: float | None
    ecanopy: float | None
    eplant: float | None
    esoil: float | None
    surface_runoff: float | None
    lateral_flow: float | None
    percolation: float | None
    tile_flow: float | None
    soil_water_change: float | None
    water_yield: float | None
    aquifer: AquiferBalanceVM | None


class NitrogenBalanceVM(BaseModel):
    """Nitrogen terms in kg/ha per year."""

    model_config = _vm_config()

    fertilizer: float | None
    manure: float | None
    fixation: float | None
    atmospheric_no3: float | None
    atmospheric_nh4: float | None
    active_to_stable: float | None
    mineralization: float | None
    residue_mineralization: float | None
    uptake: float | None
    denitrification: float | None
    organic_sediment: float | None
    surface_no3: float | None
    lateral_no3: float | None
    tile_no3: float | None
    leached_no3: float | None


class PhosphorusBalanceVM(BaseModel):
    """Phosphorus terms in kg/ha per year."""

    model_config = _vm_config()

    fertilizer: float | None
    manure: float | None
    mineralization: float | None
    residue_mineralization: float | None
    labile_to_active: float | None
    active_to_stable: float | None
    uptake: float | None
    organic_sediment: float | None
    mineral_sediment: float | None
    surface_soluble: float | None
    leached: float | None
    tile: float | None


class CarbonBalanceVM(BaseModel):
    """Carbon terms in kg C/ha per year, None when the run wrote no HRU carbon file."""

    model_config = _vm_config()

    npp: float | None
    harvest_above_ground: float | None
    harvest_root: float | None
    leaf_drop: float | None
    grazing: float | None
    plant_burn: float | None
    residue_from_leaves: float | None
    residue_from_roots: float | None
    surface_residue_decay: float | None
    root_residue_decay: float | None
    residue_harvest: float | None
    sediment: float | None
    surface_dissolved: float | None
    lateral_dissolved: float | None
    percolation_dissolved: float | None
    surface_doc: float | None
    surface_dic: float | None
    lateral_doc: float | None
    lateral_dic: float | None
    percolation_doc: float | None
    percolation_dic: float | None
    residue_to_soil: float | None
    manure_applied: float | None
    manure_grazing: float | None
    soil_respiration: float | None
    metabolic_to_microbial: float | None
    structural_to_microbial: float | None
    structural_to_slow: float | None
    microbial_to_slow: float | None
    microbial_to_passive: float | None
    slow_to_microbial: float | None
    slow_to_passive: float | None
    passive_to_microbial: float | None
    co2_metabolic: float | None
    co2_structural: float | None
    co2_microbial: float | None
    co2_slow: float | None
    co2_passive: float | None


class LandUseShareVM(BaseModel):
    model_config = _vm_config()

    name: str
    share_pct: float


class BalanceViewVM(BaseModel):
    """The balance of the basin, a subbasin or an HRU (``GET /api/balance``).

    Built by :func:`swatplus_studio.metrics.balance.balance`: the HRU average
    annual outputs weighted by area, and for a subbasin or the basin its
    aquifers. ``carbon_model`` is ``codes.bsn`` ``carbon`` (0 static, 1
    C-FARM, 2 Century).
    """

    model_config = _vm_config()

    scope: Literal["basin", "subbasin", "hru"]
    id: str
    label: str
    area_ha: float
    hrus: int
    land_uses: tuple[LandUseShareVM, ...]
    water: WaterBalanceVM
    nitrogen: NitrogenBalanceVM
    phosphorus: PhosphorusBalanceVM
    carbon: CarbonBalanceVM
    carbon_model: int | None
    notes: tuple[str, ...]


class BalanceOptionVM(BaseModel):
    """A subbasin (with its HRU count) or an HRU (with its land use and subbasin)."""

    model_config = _vm_config()

    id: str
    label: str
    area_ha: float
    hrus: int | None = None
    land_use: str | None = None
    subbasin: int | None = None


class BalanceOptionsVM(BaseModel):
    """What ``GET /api/balance`` can be asked for (``GET /api/balance/options``)."""

    model_config = _vm_config()

    subbasins: tuple[BalanceOptionVM, ...]
    hrus: tuple[BalanceOptionVM, ...]


# ---- LAI curves (Module 3): the growth and senescence curve of each land use ----


class LaiPlantVM(BaseModel):
    """A plant of a land use's community, with its plants.plt LAI parameters."""

    model_config = _vm_config()

    name: str
    plant_type: str
    lai_pot: float
    lai_min: float


class LaiPointVM(BaseModel):
    model_config = _vm_config()

    date: str
    lai: float


class LaiLandUseVM(BaseModel):
    """One land use: its mean LAI by calendar month (``seasonal``, Jan to Dec) and month by month."""

    model_config = _vm_config()

    name: str
    area_ha: float
    hrus: int
    community: str | None
    plants: tuple[LaiPlantVM, ...]
    seasonal: tuple[float | None, ...]
    monthly: tuple[LaiPointVM, ...]


class LaiCurvesVM(BaseModel):
    """The LAI curves of every land use (``GET /api/lai``), largest land use first."""

    model_config = _vm_config()

    source: Literal["hru_pw_mon", "hru_pw_day"]
    listed_in_files_out: bool | None
    first_year: int
    last_year: int
    land_uses: tuple[LaiLandUseVM, ...]


# ---- Evapotranspiration by landscape unit (Module 3) ----


class EtImportVM(BaseModel):
    """The observed ET imported into the project (``GET /api/observed/et``)."""

    model_config = _vm_config()

    file: str  # the file imported
    source: str  # the dataset kept: modis, openet, et (a plain et_mm column)
    value_column: str
    coverage_column: str | None
    sources: tuple[str, ...]  # every dataset the file has
    lsus: int  # LSUs of the file that the project has
    project_lsus: int
    unmatched: tuple[int, ...]  # LSUIDs of the file the project lacks (the first ones)
    unmatched_count: int
    months: int  # LSU-months kept
    first_month: str
    last_month: str
    imported: str


class EtLsuVM(BaseModel):
    """One LSU: its mean ET of each calendar month (Jan to Dec, mm) and the bias of the simulated one.

    The means are over the months both series have (``paired_months``),
    or over each series' own months when there are none; ``bias`` is
    ``(sim - obs) / obs`` of the mean month over the paired months.
    """

    model_config = _vm_config()

    lsu: int  # the LSUID, rout_unit.con gis_id
    name: str
    channel: int | None
    subbasin: int | None
    landscape: Literal["floodplain", "upslope", "whole", "unknown"]
    area_km2: float | None
    seasonal_sim: tuple[float | None, ...]
    seasonal_obs: tuple[float | None, ...] | None
    mean_sim: float | None
    mean_obs: float | None
    paired_months: int
    bias: float | None


class EtComparisonVM(BaseModel):
    """Simulated against observed monthly ET by LSU (``GET /api/et``), LSUs with observed ET first."""

    model_config = _vm_config()

    source: Literal["lsunit_wb_mon"]
    listed_in_files_out: bool | None
    sim_first_month: str
    sim_last_month: str
    observed: EtImportVM | None
    common_first_month: str | None
    common_last_month: str | None
    median_abs_bias: float | None  # the calibration's e_ET
    lsus: tuple[EtLsuVM, ...]


class EtPointVM(BaseModel):
    model_config = _vm_config()

    date: str  # the month's first day
    sim: float | None
    obs: float | None


class EtSeriesVM(BaseModel):
    model_config = _vm_config()

    lsu: int
    points: tuple[EtPointVM, ...]


class EtSeriesListVM(BaseModel):
    """Month by month, the ET of some LSUs (``GET /api/et/series?lsus=11,12``)."""

    model_config = _vm_config()

    series: tuple[EtSeriesVM, ...]


__all__ = [
    "AquiferBalanceVM",
    "AssistantInfoVM",
    "BalanceOptionVM",
    "BalanceOptionsVM",
    "BalanceViewVM",
    "BlockParameterVM",
    "BlockStatus",
    "CalibrationBlockVM",
    "CalibrationGaugesVM",
    "CalibrationHydroPointVM",
    "CalibrationHydrographVM",
    "CalibrationRangeVM",
    "CalibrationRunVM",
    "CalibrationRunsVM",
    "CalibrationScale",
    "CalibrationScoresVM",
    "CalibrationSettingsVM",
    "CalibrationStepVM",
    "CalibrationValidationVM",
    "CalibrationViewVM",
    "CalibrationWindowVM",
    "CarbonBalanceVM",
    "Citation",
    "EtComparisonVM",
    "EtImportVM",
    "EtLsuVM",
    "EtPointVM",
    "EtSeriesListVM",
    "EtSeriesVM",
    "FindingVM",
    "GaugeFitVM",
    "HydrographPointVM",
    "LaiCurvesVM",
    "LaiLandUseVM",
    "LaiPlantVM",
    "LaiPointVM",
    "LandUseShareVM",
    "LanduseSlice",
    "MorrisGroup",
    "NitrogenBalanceVM",
    "PhosphorusBalanceVM",
    "ProjectMeta",
    "RuleSettingVM",
    "RuleSettingsVM",
    "SensitivityBlockVM",
    "SensitivitySettingsVM",
    "Severity",
    "SubprojectVM",
    "ThresholdVM",
    "WaterBalanceVM",
]
