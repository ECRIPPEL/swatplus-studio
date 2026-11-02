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
  CalParameter,
  Finding,
  GaugeFit,
  HydrographPoint,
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

export async function getProject(): Promise<ProjectMeta> {
  return fetchJson<ProjectMeta>("/api/project");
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

export async function getRecentActivity(): Promise<ActivityEntry[]> {
  return fetchJson<ActivityEntry[]>("/api/activity");
}

export class AssistantNotConnectedError extends Error {
  constructor() {
    super("The AI assistant is not connected to the swatplus-ai server yet.");
    this.name = "AssistantNotConnectedError";
  }
}

/** False until `swatplus-ai serve` exposes an assistant endpoint. */
export const assistantConnected = false;

export async function streamAssistantReply(
  _userText: string,
  _mode: ReplyMode,
  _onChunk: (chunk: string) => void,
  _signal?: AbortSignal
): Promise<void> {
  throw new AssistantNotConnectedError();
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
