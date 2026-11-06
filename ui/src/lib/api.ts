// Real HTTP adapter — mirrors the surface of `./mockApi` so
// `./client` can pick one or the other transparently.
//
// Endpoints that the FastAPI `serve` subcommand does not implement yet
// throw `EndpointNotImplementedError`. The calling component renders a
// graceful placeholder. Today the server implements project, findings
// and landuse; the rest (hydrograph, iterations, calibration parameters,
// activity) exist only in the mock until the backend provides them.
//
// The AskBar has no real backend yet (no assistant endpoint), so
// this adapter reports `assistantConnected = false`, gives route contexts
// without any project-specific chips or suggestions, and rejects
// `streamAssistantReply` with `AssistantNotConnectedError`. The canned
// replies (and their invented citations) stay in `./mockApi`, where
// they belong to the mock dataset.

import type { ReplyMode, RouteContext } from "./mockApi";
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
  HydrographPoint,
  LaiCurves,
  IterationResult,
  Timestep,
  LanduseClass,
  ProjectMeta,
} from "./types";

export class EndpointNotImplementedError extends Error {
  constructor(endpoint: string) {
    super(
      `${endpoint} is not implemented by the current swatplus-ai serve. ` +
        `Re-run with VITE_USE_MOCK=1 for a local mock; the endpoint will be added in a later release.`
    );
    this.name = "EndpointNotImplementedError";
  }
}

async function fetchJson<T>(path: string): Promise<T> {
  const res = await fetch(path, { headers: { accept: "application/json" } });
  if (res.status === 501) {
    throw new EndpointNotImplementedError(path);
  }
  if (!res.ok) {
    throw new Error(`${path} failed: ${res.status} ${res.statusText}`);
  }
  return (await res.json()) as T;
}

/** The open project, or null while the app has none open (HTTP 409). */
export async function getProject(): Promise<ProjectMeta | null> {
  const res = await fetch("/api/project", { headers: { accept: "application/json" } });
  if (res.status === 409) return null;
  if (res.status === 501) throw new EndpointNotImplementedError("/api/project");
  if (!res.ok) throw new Error(`/api/project failed: ${res.status} ${res.statusText}`);
  return (await res.json()) as ProjectMeta;
}

async function postJson<T>(path: string, body: unknown): Promise<T> {
  const res = await fetch(path, {
    method: "POST",
    headers: { "content-type": "application/json", accept: "application/json" },
    body: JSON.stringify(body),
  });
  if (res.status === 501) throw new EndpointNotImplementedError(path);
  if (!res.ok) {
    // FastAPI puts the reason in ``detail``.
    const detail = await res
      .json()
      .then((b: { detail?: unknown }) => (typeof b.detail === "string" ? b.detail : null))
      .catch(() => null);
    throw new Error(detail ?? `${path} failed: ${res.status} ${res.statusText}`);
  }
  return (await res.json()) as T;
}

/**
 * Ask for a project folder in the Windows folder dialog; null when cancelled.
 * The desktop app opens it through its window (pywebview); in a browser the
 * local server opens it.
 */
export async function pickProjectFolder(): Promise<string | null> {
  const bridge = window.pywebview?.api;
  if (bridge?.pick_folder) return (await bridge.pick_folder()) ?? null;
  return (await postJson<{ path: string | null }>("/api/project/pick", {})).path;
}

/** Read the project in `path` and make it the open one. */
export async function openProject(path: string): Promise<ProjectMeta> {
  return postJson<ProjectMeta>("/api/project/open", { path });
}

export async function getFindings(): Promise<Finding[]> {
  return fetchJson<Finding[]>("/api/findings");
}

export async function getLanduse(): Promise<LanduseClass[]> {
  return fetchJson<LanduseClass[]>("/api/landuse");
}

export async function getGauges(): Promise<GaugeFit[]> {
  return fetchJson<GaugeFit[]>("/api/gauges");
}

/** Paired flows of one gauge; without a gauge the server picks the first that pairs. */
export async function getHydrograph(
  gauge?: string,
  timestep: Timestep = "monthly"
): Promise<HydrographPoint[]> {
  const params = new URLSearchParams({ timestep });
  if (gauge) params.set("gauge", gauge);
  return fetchJson<HydrographPoint[]>(`/api/hydrograph?${params.toString()}`);
}

export async function getIterations(): Promise<IterationResult[]> {
  return fetchJson<IterationResult[]>("/api/iterations");
}

export async function getCalParameters(): Promise<CalParameter[]> {
  return fetchJson<CalParameter[]>("/api/cal-parameters");
}

/** The calibration `serve` shows (`--calibration`, else the project's latest). */
export async function getCalibration(): Promise<CalibrationView> {
  return fetchJson<CalibrationView>("/api/calibration");
}

/** Every run of a finished calibration block, for the dotty plots. */
export async function getCalibrationRuns(block: string): Promise<CalibrationRuns> {
  return fetchJson<CalibrationRuns>(`/api/calibration/runs?${new URLSearchParams({ block }).toString()}`);
}

/** The accepted runs of a finished block as a flow band at the first fit gauge. */
export async function getCalibrationHydrograph(block: string): Promise<CalibrationHydrograph> {
  return fetchJson<CalibrationHydrograph>(`/api/calibration/hydrograph?${new URLSearchParams({ block }).toString()}`);
}

/** The LAI curve of every land use (needs the run's hru_pw monthly output). */
export async function getLaiCurves(): Promise<LaiCurves> {
  return fetchJson<LaiCurves>("/api/lai");
}

/** The subbasins and HRUs a balance can be shown for. */
export async function getBalanceOptions(): Promise<BalanceOptions> {
  return fetchJson<BalanceOptions>("/api/balance/options");
}

/** The average annual water and nutrient balance of the basin, a subbasin or an HRU. */
export async function getBalance(scope: BalanceScope, id: string): Promise<BalanceView> {
  const params = new URLSearchParams({ scope, id });
  return fetchJson<BalanceView>(`/api/balance?${params.toString()}`);
}

export async function getRecentActivity(): Promise<ActivityEntry[]> {
  return fetchJson<ActivityEntry[]>("/api/activity");
}

export class AssistantNotConnectedError extends Error {
  constructor() {
    super("The AI assistant is not connected to the swatplus-ai server yet.");
    this.name = "AssistantNotConnectedError";
  }
}

/** `swatplus-ai serve` always answers: with the configured LLM, or its mock backend. */
export const assistantConnected = true;

export async function getAssistantInfo(): Promise<AssistantInfo> {
  return fetchJson<AssistantInfo>("/api/assistant");
}

/** Stream the server's answer to `userText`; `concise` asks for a short one. */
export async function streamAssistantReply(
  userText: string,
  mode: ReplyMode,
  onChunk: (chunk: string) => void,
  signal?: AbortSignal
): Promise<void> {
  const res = await fetch("/api/assistant", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ text: userText, mode }),
    signal,
  });
  if (res.status === 501) throw new AssistantNotConnectedError();
  if (!res.ok || !res.body) {
    throw new Error(`/api/assistant failed: ${res.status} ${res.statusText}`);
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    onChunk(decoder.decode(value, { stream: true }));
  }
  const tail = decoder.decode();
  if (tail) onChunk(tail);
}

const ROUTE_TITLES: Record<RouteContext["route"], string> = {
  home: "Project context",
  setup: "Setup context",
  calibration: "Calibration context",
  evaluation: "Evaluation context",
};

export function ctxForRoute(pathname: string): RouteContext {
  const route: RouteContext["route"] = pathname.startsWith("/setup")
    ? "setup"
    : pathname.startsWith("/calibration")
      ? "calibration"
      : pathname.startsWith("/evaluation")
        ? "evaluation"
        : "home";
  return {
    route,
    title: ROUTE_TITLES[route],
    placeholder: "AI assistant not connected yet",
    items: [],
    suggestions: [],
  };
}

export type { ReplyMode, RouteContext };
