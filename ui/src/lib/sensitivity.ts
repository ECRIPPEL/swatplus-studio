// The Sensitivity Analysis of the Run step: a Morris screening (LH-OAT) of
// the parameters the user lists. SWAT+ runs r (p + 1) times, one parameter
// moved at a time; each run is read for the basin water balance and the
// flow at the observed stations, and the Morris indices (mu*, sigma) of
// each parameter are computed for each of those responses.
//
// The server keeps the parameters and the design per project and runs one
// analysis at a time (GET /api/sensitivity, POST /api/sensitivity/start and
// /stop); the analysis writes its CSV tables in its folder. The mock
// (VITE_USE_MOCK=1) holds a finished analysis of the URU example and runs a
// new one in a few seconds.

import catalogData from "@/mock/parameter_catalog.json";
import type { CatalogParameter, ChangeType } from "./calibrationSetup";

export interface ScreeningParameter {
  // unique label (alpha_bf for the aquifer's alpha)
  key: string;
  // name in cal_parms.cal
  name: string;
  objType: string;
  change: ChangeType;
  min: number;
  max: number;
  // the legal range of cal_parms.cal
  absMin: number | null;
  absMax: number | null;
  units: string | null;
}

export interface ScreeningSetup {
  parameters: ScreeningParameter[];
  // r: the trajectories, each p + 1 runs
  trajectories: number;
  // the step of each move, a fraction of the parameter's range
  delta: number;
}

export interface ScreeningGauge {
  channelId: number;
  code: string;
  // with observed daily flow: NSE, KGE and PBIAS are read too
  observed: boolean;
}

export type ScreeningState = "idle" | "running" | "done" | "stopped" | "failed";

export interface ScreeningJob {
  state: ScreeningState;
  done: number;
  ok: number;
  total: number;
  folder: string | null;
  startedAt: string | null;
  finishedAt: string | null;
  error: string | null;
}

export interface ScreeningResponse {
  // "basin.wateryld", "cha033.nse_daily"
  id: string;
  label: string;
  group: string;
  groupLabel: string;
  unit: string | null;
}

export interface ScreeningIndex {
  parameter: string;
  response: string;
  muStar: number | null;
  sigma: number | null;
  nEe: number;
  // the Morris class
  group: string | null;
}

export interface ScreeningResult {
  folder: string;
  finishedAt: string;
  runs: number;
  ok: number;
  trajectories: number;
  delta: number;
  parameters: string[];
  responses: ScreeningResponse[];
  indices: ScreeningIndex[];
}

export interface ScreeningView {
  setup: ScreeningSetup;
  // the standard ten, for "Standard set"
  standard: ScreeningParameter[];
  // the SWAT+ program chosen on the Run SWAT+ screen
  executable: string | null;
  // runs at once
  workers: number;
  gauges: ScreeningGauge[];
  job: ScreeningJob;
  result: ScreeningResult | null;
}

export const HIGH_INTERACTION = "High importance + interaction";
export const HIGH = "High importance";
export const LOW = "Low importance";

/** A parameter of cal_parms.cal as added from the list: its whole legal range. */
export function fromCatalog(c: CatalogParameter): ScreeningParameter {
  return {
    key: c.name,
    name: c.name,
    objType: c.objType,
    change: "absval",
    min: c.absMin,
    max: c.absMax,
    absMin: c.absMin,
    absMax: c.absMax,
    units: c.units,
  };
}

/** What is wrong with the setup, in words; empty when it can run. */
export function setupIssues(setup: ScreeningSetup): string[] {
  const issues: string[] = [];
  if (setup.parameters.length === 0) issues.push("Add at least one parameter.");
  for (const p of setup.parameters) {
    if (!(Number.isFinite(p.min) && Number.isFinite(p.max) && p.min < p.max)) {
      issues.push(`${p.key}: the minimum must be below the maximum.`);
    } else if (
      p.change === "absval" &&
      p.absMin !== null &&
      p.absMax !== null &&
      (p.min < p.absMin || p.max > p.absMax)
    ) {
      issues.push(`${p.key}: outside the legal range of cal_parms.cal (${p.absMin} to ${p.absMax}).`);
    }
  }
  const keys = setup.parameters.map((p) => p.key);
  if (new Set(keys).size !== keys.length) issues.push("Each parameter can be listed once.");
  if (!(Number.isInteger(setup.trajectories) && setup.trajectories >= 2 && setup.trajectories <= 1000)) {
    issues.push("Trajectories: a whole number from 2 to 1000.");
  }
  if (!(setup.delta > 0 && setup.delta < 1)) issues.push("Step: a fraction between 0 and 1.");
  return issues;
}

// ---- the calls ----

const MOCK = import.meta.env.VITE_USE_MOCK === "1";
const PATH = "/api/sensitivity";
const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

async function answer<T>(res: Response, path: string): Promise<T> {
  if (!res.ok) {
    const detail = await res
      .json()
      .then((b: { detail?: unknown }) => (typeof b.detail === "string" ? b.detail : null))
      .catch(() => null);
    throw new Error(detail ?? `${path} failed: ${res.status} ${res.statusText}`);
  }
  return (await res.json()) as T;
}

async function post<T>(path: string, body: unknown): Promise<T> {
  const res = await fetch(path, {
    method: "POST",
    headers: { "content-type": "application/json", accept: "application/json" },
    body: JSON.stringify(body),
  });
  return answer<T>(res, path);
}

export async function getSensitivity(): Promise<ScreeningView> {
  if (!MOCK) {
    return answer<ScreeningView>(await fetch(PATH, { headers: { accept: "application/json" } }), PATH);
  }
  await sleep(150);
  return mockView();
}

export async function startSensitivity(setup: ScreeningSetup): Promise<ScreeningView> {
  if (!MOCK) return post<ScreeningView>(`${PATH}/start`, setup);
  await sleep(200);
  mock.setup = structuredClone(setup);
  mock.started = Date.now();
  mock.stopped = false;
  return mockView();
}

export async function stopSensitivity(): Promise<ScreeningView> {
  if (!MOCK) return post<ScreeningView>(`${PATH}/stop`, {});
  await sleep(100);
  mock.stopped = true;
  mock.stoppedAt = Date.now();
  return mockView();
}

// ---- the mock: the URU example ----

const CATALOG = catalogData as CatalogParameter[];

function standard(name: string, change: ChangeType, min: number, max: number, key = name): ScreeningParameter {
  const row = CATALOG.find((c) => c.name === name);
  return {
    key,
    name,
    objType: row?.objType ?? "hru",
    change,
    min,
    max,
    absMin: row?.absMin ?? null,
    absMax: row?.absMax ?? null,
    units: row?.units ?? null,
  };
}

const STANDARD: ScreeningParameter[] = [
  standard("cn2", "pctchg", -25, 25),
  standard("awc", "pctchg", -25, 25),
  standard("esco", "absval", 0.01, 1),
  standard("epco", "absval", 0.01, 1),
  standard("perco", "absval", 0.01, 1),
  standard("latq_co", "absval", 0.01, 1),
  standard("alpha", "absval", 0.001, 0.3, "alpha_bf"),
  standard("flo_min", "absval", 0, 3),
  standard("revap_co", "absval", 0.02, 0.2),
  standard("surlag", "absval", 1, 24),
];

const GAUGES: ScreeningGauge[] = [
  { channelId: 33, code: "74100000", observed: true },
  { channelId: 73, code: "71498000", observed: true },
];

// What moves each kind of response, by parameter (0 to 1), and how much of it
// depends on the other parameters (sigma / mu*): a plausible URU screening.
const WEIGHT: Record<string, Record<string, number>> = {
  cn2: { yield: 0.9, et: 0.35, surq: 1, latq: 0.3, perc: 0.7, flow: 0.85, fit: 0.9 },
  awc: { yield: 0.55, et: 0.6, surq: 0.4, latq: 0.35, perc: 0.6, flow: 0.5, fit: 0.45 },
  esco: { yield: 0.7, et: 1, surq: 0.25, latq: 0.2, perc: 0.45, flow: 0.65, fit: 0.55 },
  epco: { yield: 0.35, et: 0.5, surq: 0.1, latq: 0.1, perc: 0.25, flow: 0.3, fit: 0.25 },
  perco: { yield: 0.3, et: 0.15, surq: 0.15, latq: 0.6, perc: 1, flow: 0.3, fit: 0.5 },
  latq_co: { yield: 0.2, et: 0.1, surq: 0.05, latq: 1, perc: 0.4, flow: 0.25, fit: 0.4 },
  alpha_bf: { yield: 0.02, et: 0.01, surq: 0, latq: 0, perc: 0, flow: 0.08, fit: 0.6 },
  flo_min: { yield: 0.25, et: 0.12, surq: 0, latq: 0, perc: 0.02, flow: 0.3, fit: 0.35 },
  revap_co: { yield: 0.3, et: 0.25, surq: 0, latq: 0, perc: 0.02, flow: 0.3, fit: 0.3 },
  surlag: { yield: 0.01, et: 0, surq: 0.02, latq: 0, perc: 0, flow: 0.02, fit: 0.5 },
};
const RATIO: Record<string, number> = {
  cn2: 0.9, awc: 0.45, esco: 0.3, epco: 0.6, perco: 1.1, latq_co: 0.8,
  alpha_bf: 1.3, flo_min: 0.5, revap_co: 0.45, surlag: 1.2,
};

const RESPONSES: { term: string; label: string; unit: string | null; kind: string; scale: number; fit?: boolean }[] = [
  { term: "q_mean", label: "Mean flow", unit: "m³/s", kind: "flow", scale: 900 },
  { term: "nse_daily", label: "NSE, daily", unit: null, kind: "fit", scale: 0.55, fit: true },
  { term: "nse_monthly", label: "NSE, monthly", unit: null, kind: "fit", scale: 0.4, fit: true },
  { term: "kge_daily", label: "KGE, daily", unit: null, kind: "fit", scale: 0.45, fit: true },
  { term: "kge_monthly", label: "KGE, monthly", unit: null, kind: "fit", scale: 0.35, fit: true },
  { term: "pbias", label: "PBIAS", unit: "%", kind: "flow", scale: 38, fit: true },
];
const BASIN: { term: string; label: string; kind: string; scale: number }[] = [
  { term: "wateryld", label: "Water yield", kind: "yield", scale: 420 },
  { term: "et", label: "Evapotranspiration", kind: "et", scale: 260 },
  { term: "surq_gen", label: "Surface runoff", kind: "surq", scale: 380 },
  { term: "latq", label: "Lateral flow", kind: "latq", scale: 90 },
  { term: "perc", label: "Percolation", kind: "perc", scale: 340 },
];

// A small deterministic jitter, so the mock points do not sit on a grid.
function jitter(text: string): number {
  let h = 2166136261;
  for (const c of text) h = Math.imul(h ^ c.charCodeAt(0), 16777619);
  return 0.75 + ((h >>> 0) % 1000) / 2000;
}

function classify(rows: ScreeningIndex[]): ScreeningIndex[] {
  const mean = (xs: number[]) => xs.reduce((a, b) => a + b, 0) / xs.length;
  const mu = mean(rows.map((r) => r.muStar ?? 0));
  const sd = mean(rows.map((r) => r.sigma ?? 0));
  return rows.map((r) => ({
    ...r,
    group:
      (r.muStar ?? 0) > mu ? ((r.sigma ?? 0) > sd ? HIGH_INTERACTION : HIGH) : LOW,
  }));
}

function mockResult(setup: ScreeningSetup, finishedAt: string): ScreeningResult {
  const responses: ScreeningResponse[] = BASIN.map((b) => ({
    id: `basin.${b.term}`,
    label: b.label,
    group: "basin",
    groupLabel: "Basin water balance (average annual)",
    unit: "mm",
  }));
  for (const g of GAUGES) {
    const group = `cha${String(g.channelId).padStart(3, "0")}`;
    for (const r of RESPONSES) {
      responses.push({ id: `${group}.${r.term}`, label: r.label, group, groupLabel: `Gauge ${g.code} (${group})`, unit: r.unit });
    }
  }
  const indices: ScreeningIndex[] = [];
  for (const response of responses) {
    const term = response.id.split(".")[1];
    const spec = BASIN.find((b) => b.term === term) ?? RESPONSES.find((r) => r.term === term)!;
    const upstream = response.group === "cha073" ? 0.35 : 1;
    const rows = setup.parameters.map((p) => {
      const weight = (WEIGHT[p.key]?.[spec.kind] ?? 0.15) * jitter(`${p.key}|${response.id}`);
      const mu = weight * spec.scale * (response.group === "basin" ? 1 : upstream);
      const sigma = mu * (RATIO[p.key] ?? 0.7) * jitter(`${response.id}|${p.key}`);
      return {
        parameter: p.key,
        response: response.id,
        muStar: Number(mu.toPrecision(4)),
        sigma: Number(sigma.toPrecision(4)),
        nEe: setup.trajectories,
        group: null,
      };
    });
    indices.push(...classify(rows));
  }
  const runs = setup.trajectories * (setup.parameters.length + 1);
  return {
    folder: "C:/SWAT/URU/Scenarios/Default/TxtInOut/swatplusai/runs/sensitivity_v1",
    finishedAt,
    runs,
    ok: runs,
    trajectories: setup.trajectories,
    delta: setup.delta,
    parameters: setup.parameters.map((p) => p.key),
    responses,
    indices,
  };
}

const RUN_SECONDS = 0.05; // one mock run

const mock: {
  setup: ScreeningSetup;
  started: number | null;
  stopped: boolean;
  stoppedAt: number | null;
  result: ScreeningResult | null;
} = {
  setup: { parameters: STANDARD.map((p) => ({ ...p })), trajectories: 15, delta: 0.2 },
  started: null,
  stopped: false,
  stoppedAt: null,
  result: null,
};
mock.result = mockResult(mock.setup, "2026-11-17T10:42:00-03:00");

function mockView(): ScreeningView {
  const total = mock.setup.trajectories * (mock.setup.parameters.length + 1);
  let job: ScreeningJob = {
    state: "idle", done: 0, ok: 0, total: 0, folder: null, startedAt: null, finishedAt: null, error: null,
  };
  if (mock.started !== null) {
    const end = mock.stopped && mock.stoppedAt !== null ? mock.stoppedAt : Date.now();
    const done = Math.min(total, Math.floor((end - mock.started) / 1000 / RUN_SECONDS));
    const state: ScreeningState = mock.stopped ? "stopped" : done >= total ? "done" : "running";
    const finishedAt = state === "running" ? null : new Date(end).toISOString();
    job = {
      state,
      done,
      ok: done,
      total,
      folder: "C:/SWAT/URU/Scenarios/Default/TxtInOut/swatplusai/runs/sensitivity_v2",
      startedAt: new Date(mock.started).toISOString(),
      finishedAt,
      error: null,
    };
    if (state === "done" && finishedAt && mock.result?.finishedAt !== finishedAt) {
      mock.result = { ...mockResult(mock.setup, finishedAt), folder: job.folder ?? "" };
    }
  }
  return {
    setup: structuredClone(mock.setup),
    standard: STANDARD.map((p) => ({ ...p })),
    executable: "C:/SWAT/URU/swatplus-61.0.2.61-ifx-win_amd64-Rel.exe",
    workers: 23,
    gauges: GAUGES,
    job,
    result: mock.result,
  };
}
