import projectData from "@/mock/project.json";
import findingsData from "@/mock/findings.json";
import hydrographData from "@/mock/hydrograph.json";
import iterationsData from "@/mock/iterations.json";
import balanceData from "@/mock/balance.json";
import calibrationData from "@/mock/calibration.json";
import calibrationHydrographData from "@/mock/calibration_hydrograph.json";
import calibrationRunsData from "@/mock/calibration_runs.json";
import landuseData from "@/mock/landuse.json";
import laiData from "@/mock/lai.json";
import type {
  ActivityEntry,
  AssistantInfo,
  BalanceOptions,
  BalanceScope,
  BalanceView,
  CalParameter,
  CalibrationHydrograph,
  CalibrationRuns,
  CalibrationView,
  Finding,
  GaugeFit,
  LaiCurves,
  HydrographPoint,
  IterationResult,
  Timestep,
  LanduseClass,
  ProjectMeta,
} from "./types";

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

// The mock keeps the "open" project in localStorage, so a reload reopens it
// the way the app reopens the last project; a fresh browser starts with none.
const MOCK_PROJECT_KEY = "swatplus-ai.mock.project";

function storedProjectPath(): string | null {
  try {
    return localStorage.getItem(MOCK_PROJECT_KEY);
  } catch {
    return null;
  }
}

export async function getProject(): Promise<ProjectMeta | null> {
  await sleep(200);
  const path = storedProjectPath();
  return path ? ({ ...projectData, path } as ProjectMeta) : null;
}

export async function pickProjectFolder(): Promise<string | null> {
  // Stands in for the Windows folder dialog.
  await sleep(400);
  return "C:\\SWAT\\URU";
}

export async function openProject(path: string): Promise<ProjectMeta> {
  await sleep(1500);
  try {
    localStorage.setItem(MOCK_PROJECT_KEY, path);
  } catch {
    // Private window: the project stays open until the next reload.
  }
  return { ...projectData, path } as ProjectMeta;
}

export async function getFindings(): Promise<Finding[]> {
  await sleep(300);
  return findingsData as Finding[];
}

// Mock gauges: the outlet, scored daily and monthly from the last mock
// iteration, so the Evaluation screen has rows to show offline.
export async function getGauges(): Promise<GaugeFit[]> {
  await sleep(300);
  const last = (iterationsData as IterationResult[]).at(-1);
  const points = hydrographData as HydrographPoint[];
  const window = { windowStart: points[0]?.date ?? null, windowEnd: points.at(-1)?.date ?? null };
  return (["daily", "monthly"] as const).map((timestep) => ({
    code: "MOCK0001",
    channel: "cha033",
    timestep,
    ...window,
    nPairs: timestep === "daily" ? points.length : Math.round(points.length / 30),
    nse: last?.nse ?? null,
    kge: last?.kge ?? null,
    pbias: last?.pbias ?? null,
    r2: last?.r2 ?? null,
    note: null,
  }));
}

export async function getHydrograph(
  _gauge?: string,
  _timestep: Timestep = "monthly"
): Promise<HydrographPoint[]> {
  await sleep(400);
  return hydrographData as HydrographPoint[];
}

export async function getIterations(): Promise<IterationResult[]> {
  await sleep(300);
  return iterationsData as IterationResult[];
}

// A calibration caught mid-way, built from the URU thesis results: iterations 1
// and 2 finished, iteration 3 sampling, iteration 4 and the validation waiting.
export async function getCalibration(): Promise<CalibrationView> {
  await sleep(300);
  return calibrationData as CalibrationView;
}

// Mock runs and hydrograph of a finished block: the thesis CAL1 runs (block "cal-annual").
export async function getCalibrationRuns(block: string): Promise<CalibrationRuns> {
  await sleep(250);
  const runs = (calibrationRunsData as unknown as Record<string, CalibrationRuns>)[block];
  if (!runs) throw new Error(`the example data has the runs of the annual calibration only, not of ${block}`);
  return runs;
}

export async function getCalibrationHydrograph(block: string): Promise<CalibrationHydrograph> {
  await sleep(250);
  const hydro = (calibrationHydrographData as unknown as Record<string, CalibrationHydrograph>)[block];
  if (!hydro) throw new Error(`the example data has the hydrograph of the annual calibration only, not of ${block}`);
  return hydro;
}

// Mock balance: URU average annual outputs for the basin, its subbasins and a sample of HRUs.
const balances = balanceData as unknown as BalanceOptions & { views: Record<string, BalanceView> };

export async function getBalanceOptions(): Promise<BalanceOptions> {
  await sleep(200);
  return { subbasins: balances.subbasins, hrus: balances.hrus };
}

export async function getBalance(scope: BalanceScope, id: string): Promise<BalanceView> {
  await sleep(250);
  const view = balances.views[`${scope}:${id}`];
  if (!view) throw new Error(`no ${scope} ${id} in the example data`);
  return view;
}

export async function getLanduse(): Promise<LanduseClass[]> {
  await sleep(200);
  return landuseData as LanduseClass[];
}

export async function getCalParameters(): Promise<CalParameter[]> {
  await sleep(250);
  return [
    {
      name: "CN2",
      description: "SCS curve number (moisture condition II)",
      change: "pctchg",
      lowerBound: -15,
      upperBound: 10,
      initial: 0,
      sensitivity: 0.91,
    },
    {
      name: "ALPHA_BF",
      description: "Baseflow recession constant",
      change: "absval",
      lowerBound: 0.01,
      upperBound: 0.8,
      initial: 0.048,
      sensitivity: 0.74,
    },
    {
      name: "GW_DELAY",
      description: "Groundwater delay time (days)",
      change: "absval",
      lowerBound: 0,
      upperBound: 450,
      initial: 31,
      sensitivity: 0.52,
    },
    {
      name: "SURLAG",
      description: "Surface runoff lag coefficient",
      change: "absval",
      lowerBound: 0.5,
      upperBound: 12,
      initial: 4,
      sensitivity: 0.48,
    },
    {
      name: "GWQMN",
      description: "Threshold depth of water for return flow (mm)",
      change: "absval",
      lowerBound: 0,
      upperBound: 5000,
      initial: 1000,
      sensitivity: 0.41,
    },
    {
      name: "ESCO",
      description: "Soil evaporation compensation factor",
      change: "absval",
      lowerBound: 0.3,
      upperBound: 0.95,
      initial: 0.95,
      sensitivity: 0.12,
    },
    {
      name: "EPCO",
      description: "Plant uptake compensation factor",
      change: "absval",
      lowerBound: 0.3,
      upperBound: 1.0,
      initial: 1.0,
      sensitivity: 0.11,
    },
    {
      name: "SOL_AWC",
      description: "Soil available water capacity (mm H₂O / mm soil)",
      change: "pctchg",
      lowerBound: -20,
      upperBound: 20,
      initial: 0,
      sensitivity: 0.38,
    },
  ];
}

export async function getRecentActivity(): Promise<ActivityEntry[]> {
  await sleep(200);
  return [
    {
      id: "a1",
      kind: "setup",
      summary: "Setup check completed — 15 findings (2 error, 8 warning, 5 info)",
      timestamp: "2026-04-17T09:02:11Z",
    },
    {
      id: "a2",
      kind: "calibration",
      summary: "Calibration iteration 18 finished · NSE 0.58 · KGE 0.54",
      timestamp: "2026-04-17T08:47:03Z",
    },
    {
      id: "a3",
      kind: "evaluation",
      summary: "Evaluation run on 4 gauges",
      timestamp: "2026-04-16T17:22:44Z",
    },
    {
      id: "a4",
      kind: "chat",
      summary: "8-turn chat on CN2 sensitivity and peak under-prediction",
      timestamp: "2026-04-16T16:05:19Z",
    },
    {
      id: "a5",
      kind: "setup",
      summary: "pcp04 precipitation gap infilled from neighbour station",
      timestamp: "2026-04-16T11:33:01Z",
    },
  ];
}

export type ReplyMode = "concise" | "free";

/** The mock "assistant" answers with the canned replies below. */
export const assistantConnected = true;

export async function getAssistantInfo(): Promise<AssistantInfo> {
  return { connected: true, provider: "mock", model: "canned replies (VITE_USE_MOCK=1)" };
}

const MOCK_CONCISE: string[] = [
  "Widen CN2 to [-15%, +10%] and add GW_DELAY — peaks should climb.",
  "ALPHA_BF is pinned at the upper bound; freeing it fixes the baseflow drift.",
  "Daily NSE = 0.58 sits right at Moriasi's satisfactory threshold.",
  "A 3-year warmup is adequate given the basin's groundwater share.",
  "PBIAS of −8.3% is 'good' by Moriasi — the sign means slight over-prediction.",
  "Peak under-prediction is textbook CN2-too-low for clay-loam basins.",
  "NSE plateaued because the parameter set lost sensitivity around iteration 12.",
  "Yes — the pcp04 gap was infilled yesterday; a re-run will pick it up.",
];

const MOCK_FREE: string[] = [
  `Looking at your current state, two symptoms point at the same root cause:

- **Peak under-prediction** on the top 10 storm events (mean error −19%)
- **Baseflow over-prediction** during July–September recession (+12%)

Both are consistent with **CN2 bound too tight** for a clay-loam basin. Recommended adjustments for iteration 19:

1. Widen \`CN2\` to \`[-15%, +10%]\` (currently \`[-5%, +5%]\`)
2. Free \`ALPHA_BF\` by widening to \`[0.01, 0.8]\` — it's pinned at the upper bound
3. Add \`GW_DELAY\` to the set with range \`[0, 450]\` days`,

  `Daily NSE of **0.58** is *satisfactory* under Moriasi et al. 2015 (> 0.50), below the *good* threshold (> 0.70).

Progression over the last 10 iterations (0.51 → 0.58) shows the sensitivity surface flattening. If the next widened run adds less than +0.02, consider pivoting to a different structural assumption (e.g. plant uptake or soil AWC) rather than squeezing more out of CN2.`,

  `A 3-year warmup is **adequate** here: your baseflow index is 0.71, so groundwater storage matters and needs time to settle, and 3 years is conservative.

Don't extend just because the early years look odd — **those are already excluded from the calibration metrics**. The warmup buffer is doing what it's designed to do.`,

];

export async function streamAssistantReply(
  userText: string,
  mode: ReplyMode,
  onChunk: (chunk: string) => void,
  signal?: AbortSignal
): Promise<void> {
  await sleep(160);
  const pool = mode === "concise" ? MOCK_CONCISE : MOCK_FREE;
  const idx = Math.abs(hashString(userText)) % pool.length;
  const reply = pool[idx];
  const words = reply.split(" ");
  for (const word of words) {
    if (signal?.aborted) return;
    await sleep(22);
    onChunk(word + " ");
  }
}

function hashString(s: string): number {
  let h = 0;
  for (let i = 0; i < s.length; i++) {
    h = (h << 5) - h + s.charCodeAt(i);
    h |= 0;
  }
  return h;
}

export interface RouteContext {
  route: "home" | "setup" | "calibration" | "evaluation";
  title: string;
  placeholder: string;
  items: string[];
  suggestions: string[];
}

export function ctxForRoute(pathname: string): RouteContext {
  if (pathname.startsWith("/setup")) {
    return {
      route: "setup",
      title: "Setup context",
      placeholder: "Ask about a finding, a rule, or a fix…",
      items: ["15 findings", "2 errors", "URU basin"],
      suggestions: [
        "Why is pcp04 flagged with gaps?",
        "Explain the warmup-period rule.",
        "Can I ignore the info findings?",
      ],
    };
  }
  if (pathname.startsWith("/calibration")) {
    return {
      route: "calibration",
      title: "Calibration context",
      placeholder: "Ask about NSE, a parameter, or the next iteration…",
      items: ["iter 30", "NSE 0.58", "8 params"],
      suggestions: [
        "Why is NSE stuck at 0.58?",
        "What does ALPHA_BF do physically?",
        "Draft a widened CN2 proposal.",
      ],
    };
  }
  if (pathname.startsWith("/evaluation")) {
    return {
      route: "evaluation",
      title: "Evaluation context",
      placeholder: "Ask about residuals, Moriasi, or a gauge…",
      items: ["NSE 0.58", "PBIAS −8.3%", "cha033"],
      suggestions: [
        "Why is the daily NSE lower than the monthly one?",
        "Is PBIAS of −8.3% good or satisfactory?",
        "Which gauge fits worst, and why?",
      ],
    };
  }
  return {
    route: "home",
    title: "Project context",
    placeholder: "Ask about URU Basin, the model, or where to start…",
    items: ["URU basin", "subtropical", "ready"],
    suggestions: [
      "Summarize URU basin for me.",
      "What should I do next?",
      "Is the warmup long enough for this biome?",
    ],
  };
}

// Mock LAI curves: a 1978-1981 URU run with the hru_pw monthly flag on.
export async function getLaiCurves(): Promise<LaiCurves> {
  await sleep(250);
  return laiData as unknown as LaiCurves;
}
