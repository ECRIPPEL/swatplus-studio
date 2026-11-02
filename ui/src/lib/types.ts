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
