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
  CalibrationViewVM as CalibrationView,
  SensitivityBlockVM as SensitivityBlock,
  SensitivitySettingsVM as SensitivitySettings,
} from "./schemas";

export type Block = SensitivityBlockVM | CalibrationBlockVM;
export type MorrisGroup = NonNullable<BlockParameterVM["group"]>;
export type CalibrationScale = Block["scale"];
export type BlockStatus = Block["status"];
