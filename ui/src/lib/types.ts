// Shapes generated from `src/swatplus_studio/api/models.py` are the canonical
// wire contract for the three endpoints `swatplus-studio serve` implements
// (project, findings, landuse). We re-export them here under the names components
// have always imported so none of the consumers need to rename on migration.
// `FindingVM → Finding` and `LanduseSlice → LanduseClass` are purely
// back-compat aliases — the generated interfaces are authoritative.
import type { FindingVM } from "./schemas";

export type {
  AssistantInfoVM as AssistantInfo,
  RuleSettingsVM as RuleSettings,
  RuleSettingVM as RuleSetting,
  ThresholdVM as RuleThreshold,
  Citation,
  FindingVM as Finding,
  GaugeFitVM as GaugeFit,
  LanduseSlice as LanduseClass,
  ProjectMeta,
  SetupCheckStatusVM as SetupCheckStatus,
  SubprojectVM as Subproject,
} from "./schemas";

export type Severity = FindingVM["severity"];

export type Timestep = "daily" | "monthly";

// One step of GET /api/hydrograph (every step of the common window, null
// where a value is missing): `simulated` is the last run's flow or a
// calibrated model's mean of its accepted sets, `low` and `high` that
// model's band (the 2.5 and 97.5 percentiles of the accepted sets).
export type { HydrographPointVM as HydrographPoint } from "./schemas";

// What the Evaluation can show: "last" (the last Run SWAT+) or a calibrated model.
export interface EvaluationSource {
  id: string;
  label: string;
  accepted: number | null;
}

// The post-processing of a calibration: its final ranges and calibrated model.
export interface CalibrationFinal {
  calibration: string | null;
  lastBlock?: string;
  model: { id: string; label: string; accepted: number } | null;
  ranges: {
    parameter: string;
    change: string;
    initialMin: number;
    initialMax: number;
    finalMin: number;
    finalMax: number;
  }[];
}

export interface IterationResult {
  iteration: number;
  nse: number;
  kge: number;
  pbias: number;
  r2: number;
}

export interface CalParameter {
  name: string;
  description: string;
  change: "absval" | "pctchg" | "abschg";
  lowerBound: number;
  upperBound: number;
  initial: number;
  sensitivity: number;
}

export interface ActivityEntry {
  id: string;
  kind: "setup" | "calibration" | "evaluation" | "chat";
  summary: string;
  timestamp: string;
}

// ---- Calibration (Module 2): one calibration folder, as `swatplus-studio calibrate` writes it ----
//
// A sensitivity analysis (Morris) and a calibration per iteration, at the
// annual, monthly and daily scales. A block that has not run yet can be
// edited on the page: parameters switched on or off, ranges changed.
// The wire shapes are generated from `api/models.py` (`GET /api/calibration`).
import type {
  BlockParameterVM,
  CalibrationBlockVM,
  SensitivityBlockVM,
} from "./schemas";

export type {
  BlockParameterVM as BlockParameter,
  CalibrationBlockVM as CalibrationBlock,
  CalibrationScoresVM as CalibrationScores,
  CalibrationSettingsVM as CalibrationSettings,
  CalibrationStepVM as CalibrationStep,
  CalibrationValidationVM as CalibrationValidation,
  CalibrationHydrographVM as CalibrationHydrograph,
  CalibrationRunsVM as CalibrationRuns,
  CalibrationRunVM as CalibrationRun,
  CalibrationViewVM as CalibrationView,
  SensitivityBlockVM as SensitivityBlock,
  SensitivitySettingsVM as SensitivitySettings,
} from "./schemas";

// The basin drawn from chandeg.con (GET /api/network): every channel at its
// centroid, joined to the channel(s) it drains to.
export interface NetworkChannel {
  id: number;
  name: string;
  lat: number;
  lon: number;
  areaKm2: number;
  subbasin: number | null;
  to: number[];
  outfall: boolean;
  subbasinOutlet: boolean;
}

export interface BasinNetwork {
  channels: NetworkChannel[];
  reservoirs: { id: number; name: string; lat: number; lon: number }[];
  gauges: { code: string; name: string | null; channelId: number }[];
  subbasins: number;
}

// The block started on the Calibration screen (GET /api/calibration/job):
// whether one is running here, and how the last one ended.
export interface CalibrationJob {
  state: "idle" | "running" | "done" | "stopped" | "failed";
  // the block's id, e.g. "iteration1/morris"
  block: string | null;
  error: string | null;
}

export type Block = SensitivityBlockVM | CalibrationBlockVM;
export type MorrisGroup = NonNullable<BlockParameterVM["group"]>;
export type CalibrationScale = Block["scale"];
export type BlockStatus = Block["status"];

// ---- Balance (Module 3): average annual water, nutrient and carbon balance ----
//
// Of the whole basin, one subbasin or one HRU, from the SWAT+ HRU average
// annual outputs weighted by area (`GET /api/balance`). Water in mm per
// year, nitrogen and phosphorus in kg/ha, carbon in kg C/ha; a term the run
// did not write is null. An HRU has no aquifer of its own.
import type { BalanceViewVM } from "./schemas";

export type {
  AquiferBalanceVM as AquiferBalance,
  BalanceOptionVM as BalanceOption,
  BalanceOptionsVM as BalanceOptions,
  BalanceViewVM as BalanceView,
  CarbonBalanceVM as CarbonBalance,
  NitrogenBalanceVM as NitrogenBalance,
  PhosphorusBalanceVM as PhosphorusBalance,
  WaterBalanceVM as WaterBalance,
} from "./schemas";

export type BalanceScope = BalanceViewVM["scope"];

// ---- LAI curves (Module 3): the growth and senescence curve of each land use ----
// From the HRU plant outputs by month (`GET /api/lai`), area-weighted per land use.
export type {
  LaiCurvesVM as LaiCurves,
  LaiLandUseVM as LaiLandUse,
  LaiPlantVM as LaiPlant,
} from "./schemas";

// ---- Evapotranspiration by landscape unit (Module 3) ----
// Simulated monthly ET of each LSU (lsunit_wb_mon) against the observed ET
// imported on Home (`GET /api/et`, `/api/et/series`, `/api/observed/et`).
export type {
  EtComparisonVM as EtComparison,
  EtImportVM as EtImport,
  EtLsuVM as EtLsu,
  EtPointVM as EtPoint,
  EtSeriesListVM as EtSeriesList,
} from "./schemas";

// The observed stations imported for the open project and the channel each
// is compared with (GET /api/observed and the import / channel routes).
export type StationMatch =
  | "area"
  // paired by drainage area with a channel farther than 2 km (large rivers): check it
  | "area_far"
  | "distance"
  | "unmatched"
  | "manual"
  | "duplicate"
  | "excluded";

// Where a station sits along its channel: its simulated flow is the
// channel's flo_in (inlet), the mean of flo_in and flo_out (middle) or
// flo_out (outlet).
export type ChannelPosition = "inlet" | "middle" | "outlet";

// What changes for one station (POST /api/observed/station); fields left
// out stay as they are. channelId null goes back to the automatic pairing.
export interface StationChange {
  channelId?: number | null;
  position?: ChannelPosition;
  included?: boolean;
}

export interface ObservedStation {
  code: string;
  name: string | null;
  lat: number | null;
  lon: number | null;
  areaKm2: number | null;
  firstDate: string;
  lastDate: string;
  nDays: number;
  channelId: number | null;
  channelName: string | null;
  distanceKm: number | null;
  areaRatio: number | null;
  match: StationMatch;
  position: ChannelPosition;
  // The dataset of a Weather Extractor download the series came from.
  series: string | null;
}

export interface ObservedStations {
  source: string | null;
  stations: ObservedStation[];
}

export type FlowStep = "daily" | "monthly";

// What a picked flow CSV holds (POST /api/observed/peek): several stations
// (a station column) or one station's Date,Flow series, and the project's
// channels such a series can be put on, the largest drainage area first.
export interface FlowFilePeek {
  path: string;
  kind: "stations" | "series";
  columns: string[];
  rows?: number;
  first?: string;
  last?: string;
  // the step the dates suggest; null when they do not say
  timestep?: FlowStep | null;
  channels: { id: number; name: string; areaKm2: number }[];
}

// How a one-station series is imported: its time step and its channel.
export interface FlowSeriesChoice {
  timestep: FlowStep;
  channelId: number;
}

// Weather Extractor downloads found in the project's swatplus_studio_v1/observed/
// (GET /api/observed/find) and the flow datasets each holds.
export interface ObservedDataset {
  key: string;
  label: string;
  stations: number;
  // the stations within the project's channels (with a margin): the ones an import reads
  near?: number | null;
  // A daily mean, or continuous readings averaged by day.
  comparable: boolean;
}

export interface ObservedDownload {
  path: string;
  name: string;
  accessed: string | null;
  period: string | null;
  datasets: ObservedDataset[];
}

export interface ObservedSearch {
  // the folder searched (it and three levels below)
  folder: string;
  // the project's own swatplus_studio_v1/observed folder
  projectFolder: string;
  downloads: ObservedDownload[];
}

export interface DownloadChoice {
  path: string;
  datasets: string[];
}

export type LlmProvider = "anthropic" | "openai";

// What the AI features answer with: a saved credential, or "off" (no AI).
export type AiChoice = "chatgpt" | LlmProvider | "off";

// The answer of a ChatGPT sign-out: whether OpenAI confirmed the end of the session.
export type SignOutInfo = import("./schemas").AssistantInfoVM & { signOut?: { revoked: boolean } };

// The Run tab: which SWAT+ executable runs the project, the simulation
// period, and the print.prt choices of what SWAT+ writes (GET /api/run).
export interface SwatExecutable {
  path: string;
  // e.g. "SWAT+ Editor · rev61.0.1_64rel.exe"
  label: string;
  revision: string | null;
}

// What every run keeps of a printed object: some of its variables, of some
// of its objects; "all" keeps every one.
export interface KeepChoice {
  variables: string[] | "all";
  objects: string[] | "all";
  // false: printed for Run SWAT+ only, not kept by the runs of a batch (default true)
  kept?: boolean;
}

// One row of the print.prt objects table.
export interface PrintObject {
  name: string;
  daily: boolean;
  monthly: boolean;
  yearly: boolean;
  avann: boolean;
  // what the runs keep of it (none given: everything)
  keep?: KeepChoice;
}

// The variables (output columns) and objects one print.prt row can keep.
export interface KeepOptions {
  variables: string[];
  objects: string[];
}

export interface PrintOptions {
  csvout: boolean;
  cropYld: boolean;
  mgtout: boolean;
  hydcon: boolean;
  fdcout: boolean;
}

// What a model option's choice needs: a file of the TxtInOut, a condition
// (weather stations that name a file), a sub-daily time step, or a note.
export interface ModelOptionNeed {
  kind: "file" | "condition" | "subdaily" | "note";
  text: string;
  file: string | null;
  // whether the project meets it (always true for notes and the sub-daily step)
  met: boolean;
}

export interface ModelOptionChoice {
  value: string;
  label: string;
  needs: ModelOptionNeed[];
}

// One SWAT+ switch of codes.bsn or file.cio.
export interface ModelOption {
  key: string;
  group: string;
  label: string;
  // what it does
  text: string;
  // the file and value it writes, "codes.bsn carbon"
  where: string;
  value: string;
  choices: ModelOptionChoice[];
}

export interface RunSetup {
  executables: SwatExecutable[];
  executable: string | null;
  // The SWAT+ revision the project's files were written for.
  projectRevision: string | null;
  start: string;
  end: string;
  warmupYears: number;
  // time.sim steps a day: 0 (or 1) daily, 24 hourly...
  step: number;
  modelOptions: ModelOption[];
  // the measured precipitation files the stations use, with their time step (0: daily)
  precipitation: { file: string; tstep: number }[];
  outputs: PrintObject[];
  options: PrintOptions;
  // the screen as the user left it, kept until SWAT+ runs (null: none)
  draft?: RunDraft | null;
  // per print.prt row, what Keep can choose from (absent: Keep is not offered yet)
  keepOptions?: Record<string, KeepOptions>;
}

// The Run screen's choices kept as they change (no program: it is kept in the user's folder).
export type RunDraft = Omit<RunChoice, "executable">;

// This computer's settings (Settings, General).
export interface ComputerSettings {
  // SWAT+ runs at once in a sensitivity analysis, a calibration block or a validation
  parallelRuns: number;
  standardParallelRuns: number;
  // the computer's logical cores, the most runs at once
  cores: number;
}

export interface RunChoice {
  executable: string;
  start: string;
  end: string;
  warmupYears: number;
  step: number;
  // option key to value; the server writes the ones that changed
  modelOptions: Record<string, string>;
  outputs: PrintObject[];
  options: PrintOptions;
}

// "reading": SWAT+ finished and the new outputs are being read.
export type RunState = "idle" | "running" | "reading" | "done" | "failed" | "stopped";

export interface RunStatus {
  state: RunState;
  // Simulated year being run, its position and the number of years.
  year: number | null;
  yearIndex: number | null;
  years: number | null;
  // Share of the simulated days done, 0 to 1.
  fraction: number | null;
  startedAt: string | null;
  finishedAt: string | null;
  // Last lines SWAT+ wrote to its console.
  log: string[];
  error: string | null;
}

// The Validation tab: the accepted parameter sets of a calibration, run over
// years the calibration did not use, and how well they still fit.

export interface ValidationMetrics {
  nse: number | null;
  kge: number | null;
  pbias: number | null;
  r2: number | null;
}

// A finished calibration whose last block's accepted sets can be validated.
export interface ValidationCalibration {
  // "calibration/v2": the folder in swatplus_studio_v1/runs
  id: string;
  label: string;
  finishedAt: string | null;
  // the years the calibration compared
  window: { start: string; end: string };
  blocks: number;
  acceptedSets: number;
}

export interface ValidationStation {
  code: string;
  name: string;
  channelId: number;
  // share of the days with observed flow in the period chosen, 0 to 1
  coverage: number;
  // the medians over the accepted sets in the calibration period
  calibration: ValidationMetrics;
}

export interface ValidationPeriod {
  firstYear: number;
  lastYear: number;
  warmupYears: number;
}

export interface ValidationSetup {
  calibrations: ValidationCalibration[];
  // the calibration shown (its stations below), null when there is none
  calibration: string | null;
  // the years the project's weather can simulate
  simulated: { start: string; end: string } | null;
  // the period proposed: the years after the calibration's, with a warm-up
  period: ValidationPeriod;
  stations: ValidationStation[];
  executable: string | null;
}

export type ValidationState = "idle" | "running" | "done" | "failed" | "stopped";

export interface ValidationJob {
  state: ValidationState;
  // "validation/v3"
  folder: string | null;
  done: number;
  total: number;
  ok: number;
  startedAt: string | null;
  message: string | null;
}

export interface ValidationRange {
  median: number | null;
  min: number | null;
  max: number | null;
}

export interface ValidationGauge {
  code: string;
  name: string;
  channelId: number;
  calibration: ValidationMetrics;
  nse: ValidationRange;
  kge: ValidationRange;
  pbias: ValidationRange;
  r2: ValidationRange;
}

export interface ValidationHydroPoint {
  date: string;
  observed: number | null;
  median: number;
  low: number;
  high: number;
}

export interface ValidationResult {
  // "validation/v1"
  id: string;
  calibration: string;
  period: ValidationPeriod;
  finishedAt: string | null;
  sets: number;
  ok: number;
  // still within the calibration's tolerances in the validation years
  accepted: number;
  gauges: ValidationGauge[];
  // monthly flow (m3/s) per station: the band of the sets and the observed
  hydrographs: Record<string, ValidationHydroPoint[]>;
}

export interface ValidationView {
  setup: ValidationSetup;
  job: ValidationJob;
  // newest first
  results: ValidationResult[];
}

export interface ValidationChoice {
  calibration: string;
  period: ValidationPeriod;
  stations: string[];
}

// What the Settings tab sends to keep a project's choices about the rules.
export interface RuleChoices {
  disabled: string[];
  thresholds: Record<string, Record<string, number>>;
}
