// Shapes generated from `src/swatplus_ai/api/models.py` are the canonical
// wire contract for the three endpoints `swatplus-ai serve` implements
// (project, findings, landuse). We re-export them here under the names components
// have always imported so none of the consumers need to rename on migration.
// `FindingVM → Finding` and `LanduseSlice → LanduseClass` are purely
// back-compat aliases — the generated interfaces are authoritative.
import type { FindingVM } from "./schemas";

export type {
  AssistantInfoVM as AssistantInfo,
  Citation,
  FindingVM as Finding,
  GaugeFitVM as GaugeFit,
  LanduseSlice as LanduseClass,
  ProjectMeta,
} from "./schemas";

export type Severity = FindingVM["severity"];

export type Timestep = "daily" | "monthly";

export interface HydrographPoint {
  date: string;
  observed: number;
  simulated: number;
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

// ---- Calibration (Module 2): one calibration folder, as `swatplus-ai calibrate` writes it ----
//
// Six blocks in sequence: a sensitivity analysis (Morris) and a calibration
// at each scale (annual water balance, monthly, daily). A block that has not
// run yet can be edited: parameters switched on or off, ranges changed.

export type MorrisGroup =
  | "High importance + interaction"
  | "High importance"
  | "Low importance"
  | "Not screened";

export type CalibrationScale = "annual" | "monthly" | "daily";
export type BlockStatus = "finished" | "running" | "waiting";

/** One batch of runs, as `swatplus-ai runs` reads it from runs.sqlite. */
export interface CalibrationStep {
  step: string;
  total: number;
  ok: number;
  failed: number;
  timeout: number;
  pending: number;
  meanSeconds: number | null;
  finished: boolean;
}

export interface BlockParameter {
  key: string;
  name: string;
  change: "absval" | "pctchg" | "abschg";
  active: boolean;
  min: number;
  max: number;
  /** initial: the configuration's range; previous: handed on by the block before; edited: changed here. */
  rangeFrom: "initial" | "previous" | "edited";
  /** Sensitivity results (once the block ran). */
  muStar: number | null;
  sigma: number | null;
  group: MorrisGroup | null;
  /** Calibration results: the range narrowed from the accepted runs. */
  newMin: number | null;
  newMax: number | null;
}

export interface CalibrationScores {
  eRc: number | null;
  eBfi: number | null;
  eEt: number | null;
  nse: number | null;
  kge: number | null;
  eAgg: number | null;
}

export interface SensitivitySettings {
  trajectories: number;
  delta: number;
}

export interface CalibrationSettings {
  runs: number;
  rcPct: number;
  bfiPct: number;
  etPct: number;
  nseMin: number | null;
  kgeMin: number | null;
}

interface BlockBase {
  id: string;
  scale: CalibrationScale;
  status: BlockStatus;
  progress: CalibrationStep | null;
  parameters: BlockParameter[];
}

export interface SensitivityBlock extends BlockBase {
  kind: "sensitivity";
  settings: SensitivitySettings;
}

export interface CalibrationBlock extends BlockBase {
  kind: "calibration";
  settings: CalibrationSettings;
  accepted: number | null;
  /** The accepted run with the lowest aggregate error. */
  best: CalibrationScores | null;
}

export type Block = SensitivityBlock | CalibrationBlock;

export interface CalibrationValidation {
  firstYear: number;
  lastYear: number;
  warmupYears: number;
  status: BlockStatus;
  runs: number | null;
  ok: number | null;
  accepted: number | null;
}

export interface CalibrationView {
  name: string;
  version: number;
  root: string;
  seed: number;
  sampling: "lhs" | "random";
  workers: number;
  window: { start: string | null; end: string | null };
  gauges: { rc: string[]; fit: string[]; bfi: string[] };
  blocks: Block[];
  validation: CalibrationValidation | null;
}
