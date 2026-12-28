// What the app says about itself, independent of the open project: the
// facts of the "About" window (GET /api/about) and the catalog of
// diagnostic rules (GET /api/rules). The mock (VITE_USE_MOCK=1) answers
// with a short sample.

export interface AboutInfo {
  name: string;
  // null when the app runs from a source tree that was never installed
  version: string | null;
  description: string;
  status: string;
  author: string;
  license: string;
  repository: string;
  issues: string;
  python: string;
  platform: string;
}

export type RuleStage = "setup" | "calibration" | "evaluation";

export interface CatalogRule {
  id: string;
  severity: "error" | "warning" | "info";
  stages: RuleStage[];
  // one sentence on what the rule checks
  description: string;
  // e.g. "SWAT+ Editor model check" for rules ported from it
  origin: string | null;
  // e.g. "Structural consistency"; null for a rule with no category
  category: string | null;
  // upstream pages that back the rule (SWAT+ source files, changelogs)
  sources: string[];
}

const MOCK = import.meta.env.VITE_USE_MOCK === "1";

async function getJson<T>(path: string): Promise<T> {
  const res = await fetch(path, { headers: { accept: "application/json" } });
  if (!res.ok) throw new Error(`${path} failed: ${res.status} ${res.statusText}`);
  return (await res.json()) as T;
}

const MOCK_ABOUT: AboutInfo = {
  name: "SWAT+ Studio",
  version: "1.4.1",
  description: "Calibration and analysis of SWAT+ models: Setup check, Sensitivity analysis, Calibration, Evaluation and LLM-Assisted Diagnostics.",
  status: "Alpha: expect changes between versions.",
  author: "Elzon Rippel",
  license: "MIT",
  repository: "https://github.com/ECRIPPEL/swatplus-studio",
  issues: "https://github.com/ECRIPPEL/swatplus-studio/issues",
  python: "3.14.4",
  platform: "Windows 11",
};

const SRC = "https://github.com/swat-model/swatplus/blob/61.0.2.61/src";
const EDITOR = "SWAT+ Editor model check";
const MOCK_RULES: CatalogRule[] = [
  {
    id: "chan.routing_topology",
    severity: "error",
    stages: ["setup"],
    description: "Flag every structural problem in chandeg.con routing topology.",
    origin: null,
    category: "Structural consistency",
    sources: [],
  },
  {
    id: "hru.can_max_uniform",
    severity: "warning",
    stages: ["setup", "calibration"],
    description: "Warn when every HRU has the same can_max across several plant communities.",
    origin: null,
    category: "Empirical screening",
    sources: [`${SRC}/sq_canopyint.f90`, `${SRC}/et_act.f90`],
  },
  {
    id: "setup.object_count_consistency",
    severity: "error",
    stages: ["setup"],
    description: "Compare object.cnt declared counts against *.con actual rows.",
    origin: null,
    category: "Structural consistency",
    sources: [],
  },
  {
    id: "setup.warmup_length",
    severity: "warning",
    stages: ["setup"],
    description: "Warn when the warm-up is shorter than 3 years; an error when it covers the whole run.",
    origin: null,
    category: "Run configuration",
    sources: ["https://github.com/swat-model/swatplus/blob/main/src/time_control.f90"],
  },
  {
    id: "cal.acceptance",
    severity: "info",
    stages: ["calibration"],
    description:
      "One result per finished calibration step: accepted runs, why the others were rejected, the best run.",
    origin: null,
    category: "Calibration diagnostics",
    sources: [],
  },
  {
    id: "gauge.streamflow_fit",
    severity: "warning",
    stages: ["evaluation"],
    description: "Observed vs simulated streamflow at each gauge, daily and monthly.",
    origin: null,
    category: "Observational consistency",
    sources: [],
  },
  {
    id: "lu.cn",
    severity: "warning",
    stages: ["evaluation"],
    description: "A land use's curve number above 95 or below 35.",
    origin: EDITOR,
    category: "Empirical screening",
    sources: [],
  },
  {
    id: "wb.surq_vs_cn",
    severity: "warning",
    stages: ["evaluation"],
    description:
      "Surface runoff more than 1.5 or less than 0.5 times the CN-based expectation.",
    origin: EDITOR,
    category: "Empirical screening",
    sources: [],
  },
];

let aboutOnce: Promise<AboutInfo> | null = null;

/** The About facts, asked once per session. */
export function getAbout(): Promise<AboutInfo> {
  if (aboutOnce === null) {
    aboutOnce = MOCK ? Promise.resolve(MOCK_ABOUT) : getJson<AboutInfo>("/api/about");
    aboutOnce.catch(() => {
      aboutOnce = null; // ask again next time
    });
  }
  return aboutOnce;
}

/** Every diagnostic rule shipped with the app. */
export async function getRuleCatalog(): Promise<CatalogRule[]> {
  return MOCK ? MOCK_RULES : getJson<CatalogRule[]>("/api/rules");
}
