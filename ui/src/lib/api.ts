// Real HTTP adapter: mirrors the surface of `./mockApi` so
// `./client` can pick one or the other transparently.
//
// An endpoint the server answers with HTTP 501 (data the project does not
// have yet, such as observed flow or an output not printed) throws
// `EndpointNotImplementedError`, and the calling component renders a
// placeholder that says why.
//
// The AskBar and the Setup Check's Ask the AI answer through the AI the
// user chose in LLM access (`GET /api/assistant` says which, and how it is
// paid); without one they stay disabled. The mock's canned replies (and
// their invented citations) stay in `./mockApi`, where they belong to the
// mock dataset.

import type { ReplyMode, RouteContext } from "./mockApi";
import type {
  ActivityEntry,
  AssistantInfo,
  BalanceOptions,
  ValidationChoice,
  ValidationJob,
  ValidationView,
  BalanceScope,
  BalanceView,
  BasinNetwork,
  CalParameter,
  CalibrationHydrograph,
  CalibrationJob,
  CalibrationRuns,
  CalibrationView,
  Finding,
  FlowFilePeek,
  FlowSeriesChoice,
  GaugeFit,
  HydrographPoint,
  EtComparison,
  EtImport,
  EtSeriesList,
  LaiCurves,
  IterationResult,
  Timestep,
  LanduseClass,
  ProjectMeta,
  Subproject,
  SetupCheckStatus,
  ObservedStations,
  ObservedSearch,
  StationChange,
  RunSetup,
  RunChoice,
  RunDraft,
  ComputerSettings,
  EvaluationSource,
  CalibrationFinal,
  RunStatus,
  DownloadChoice,
  AiChoice,
  LlmProvider,
  RuleChoices,
  RuleSettings,
  SignOutInfo,
} from "./types";

export class EndpointNotImplementedError extends Error {
  /** The server's reason, e.g. the print.prt output a run must print first. */
  readonly detail: string | null;

  constructor(endpoint: string, detail: string | null = null) {
    super(
      detail ??
        `${endpoint} is not implemented by the current swatplus-studio serve. ` +
          `Re-run with VITE_USE_MOCK=1 for a local mock; the endpoint will be added in a later release.`
    );
    this.name = "EndpointNotImplementedError";
    this.detail = detail;
  }
}

async function detailOf(res: Response): Promise<string | null> {
  return res
    .json()
    .then((b: { detail?: unknown }) => (typeof b.detail === "string" ? b.detail : null))
    .catch(() => null);
}

async function fetchJson<T>(path: string): Promise<T> {
  const res = await fetch(path, { headers: { accept: "application/json" } });
  if (res.status === 501) {
    throw new EndpointNotImplementedError(path, await detailOf(res));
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

/** Keep the name the user gives the open project; returns the project with it. */
export async function setProjectName(name: string): Promise<ProjectMeta> {
  return postJson<ProjectMeta>("/api/project/name", { name });
}

/** The setup check of the open project: idle until run, then its progress or result. */
export async function getSetupCheck(): Promise<SetupCheckStatus> {
  return fetchJson<SetupCheckStatus>("/api/setup-check");
}

/** Start the setup check: read the project from disk again and run the setup rules. */
export async function runSetupCheck(): Promise<SetupCheckStatus> {
  return postJson<SetupCheckStatus>("/api/setup-check", {});
}

/** The observed stations imported for the open project, and their channels. */
export async function getObservedStations(): Promise<ObservedStations> {
  return fetchJson<ObservedStations>("/api/observed");
}

/** Ask for the observed flow file (CSV); null when cancelled. */
export async function pickObservedFile(): Promise<string | null> {
  const bridge = window.pywebview?.api;
  if (bridge?.pick_csv) return (await bridge.pick_csv()) ?? null;
  return (await postJson<{ path: string | null }>("/api/observed/pick", {})).path;
}

/** Import the stations of `path`, pair them with channels and attach them. */
/** Import a flow CSV: several stations, or one station's series with `series`. */
export async function importObserved(
  path: string,
  series?: FlowSeriesChoice
): Promise<ObservedStations> {
  return postJson<ObservedStations>("/api/observed/import", { path, ...series });
}

/** What a picked flow CSV holds, and the channels a one-station series can go on. */
export async function peekObserved(path: string): Promise<FlowFilePeek> {
  return postJson<FlowFilePeek>("/api/observed/peek", { path });
}

/**
 * The Weather Extractor downloads in `folder` and up to three levels below it;
 * without a folder, in the one searched last for this project, else the
 * project's swatplus_studio_v1/observed/ folder.
 */
export async function findObservedData(folder?: string): Promise<ObservedSearch> {
  // A POST: the server remembers the folder searched.
  return postJson<ObservedSearch>("/api/observed/find", { folder: folder ?? null });
}

/** A folder chosen in this computer's folder dialog, opened at `start`; null when cancelled. */
export async function pickDownloadFolder(start?: string): Promise<string | null> {
  const bridge = window.pywebview?.api;
  if (bridge?.pick_folder) return (await bridge.pick_folder(start)) ?? null;
  return (await postJson<{ path: string | null }>("/api/observed/pick-folder", { start })).path;
}

/** Read the kept datasets of each download, pair the stations and attach them. */
export async function importObservedDownloads(
  downloads: DownloadChoice[]
): Promise<ObservedStations> {
  return postJson<ObservedStations>("/api/observed/import", { downloads });
}

/** Open the project's swatplus_studio_v1/observed/ folder in the file manager. */
export async function revealObservedFolder(): Promise<void> {
  await postJson<{ folder: string }>("/api/observed/reveal", {});
}

/** Keep a provider's API key in this computer's credential store (null removes it). */
export async function setAssistantKey(
  provider: LlmProvider,
  key: string | null
): Promise<AssistantInfo> {
  return postJson<AssistantInfo>("/api/assistant/key", { provider, key });
}

/** Answer with a credential already saved (no key typed again), or turn the AI off. */
export async function chooseAssistant(provider: AiChoice): Promise<AssistantInfo> {
  return postJson<AssistantInfo>("/api/assistant/provider", { provider });
}

/**
 * Sign in with ChatGPT in the browser; resolves once the sign-in ends. The
 * account signed in last continues; `newAccount` registers another one.
 */
export async function signInChatGPT(newAccount = false): Promise<AssistantInfo> {
  return postJson<AssistantInfo>("/api/assistant/chatgpt/sign-in", { newAccount });
}

/** Stop a ChatGPT sign-in that waits for the browser. */
export async function cancelChatGPTSignIn(): Promise<void> {
  await postJson<{ cancelled: boolean }>("/api/assistant/chatgpt/cancel", {});
}

/** Sign out of ChatGPT: the AI is off until the user chooses another. */
export async function signOutChatGPT(): Promise<SignOutInfo> {
  return postJson<SignOutInfo>("/api/assistant/chatgpt/sign-out", {});
}

/** Every Setup Check rule with the open project's choices (on or off, thresholds). */
export async function getRuleSettings(): Promise<RuleSettings> {
  return fetchJson<RuleSettings>("/api/rules/settings");
}

/** Keep the project's choices about the rules; refused (with the reason) when a limit is out of order. */
export async function saveRuleSettings(choices: RuleChoices): Promise<RuleSettings> {
  return postJson<RuleSettings>("/api/rules/settings", choices);
}

/** The SWAT+ executables found, the simulation period and the print.prt choices. */
export async function getRunSetup(): Promise<RunSetup> {
  return fetchJson<RunSetup>("/api/run");
}

/** Write the print choices to print.prt and run SWAT+ in the project's TxtInOut. */
export async function startRun(choice: RunChoice): Promise<RunStatus> {
  return postJson<RunStatus>("/api/run", choice);
}

/** Keep the Run screen as it is, until SWAT+ runs (the project's files do not change). */
export async function saveRunDraft(draft: RunDraft & { executable: string | null }): Promise<void> {
  await postJson<{ saved: boolean }>("/api/run/draft", draft);
}

/** This computer's settings: the runs at once. */
export async function getComputerSettings(): Promise<ComputerSettings> {
  return fetchJson<ComputerSettings>("/api/settings/computer");
}

/** Keep the runs at once of this computer (1 to its logical cores). */
export async function setParallelRuns(parallelRuns: number): Promise<ComputerSettings> {
  return postJson<ComputerSettings>("/api/settings/computer", { parallelRuns });
}

/** Where the run is: the year being simulated, or how it ended. */
export async function getRunStatus(): Promise<RunStatus> {
  return fetchJson<RunStatus>("/api/run/status");
}

/** The Validation tab: the models to validate, the Run screen's choices to start from, and the job. */
export async function getValidation(): Promise<ValidationView> {
  return fetchJson<ValidationView>("/api/validation");
}

/** Run the accepted sets of a calibration over the period chosen. */
export async function startValidation(choice: ValidationChoice): Promise<ValidationJob> {
  return postJson<ValidationJob>("/api/validation/start", choice);
}

export async function getValidationJob(): Promise<ValidationJob> {
  return fetchJson<ValidationJob>("/api/validation/job");
}

export async function stopValidation(): Promise<ValidationJob> {
  return postJson<ValidationJob>("/api/validation/stop", {});
}

/** Ask for another SWAT+ executable; null when cancelled. */
export async function pickExecutable(): Promise<string | null> {
  const bridge = window.pywebview?.api;
  if (bridge?.pick_exe) return (await bridge.pick_exe()) ?? null;
  return (await postJson<{ path: string | null }>("/api/run/pick", {})).path;
}

/** Stop the running SWAT+. */
export async function stopRun(): Promise<RunStatus> {
  return postJson<RunStatus>("/api/run/stop", {});
}

/** Change one station: its channel, its position along it, or whether it is used. */
export async function updateStation(
  station: string,
  change: StationChange
): Promise<ObservedStations> {
  return postJson<ObservedStations>("/api/observed/station", { station, ...change });
}

/** Compare `station` with channel `channelId`, or with the automatic pick when null. */
export async function setStationChannel(
  station: string,
  channelId: number | null
): Promise<ObservedStations> {
  return postJson<ObservedStations>("/api/observed/channel", { station, channelId });
}

/** Read the project in `path` and make it the open one. */
/** Open the project at `path`; `subproject` picks one of its SWAT+ Studio projects (1 is swatplus_studio_v1). */
export async function openProject(path: string, subproject?: number): Promise<ProjectMeta> {
  return postJson<ProjectMeta>("/api/project/open", subproject ? { path, subproject } : { path });
}

/** The SWAT+ Studio projects of the folder at `path` (swatplus_studio_v1, swatplus_studio_v2...), v1 first. */
export async function listSubprojects(path: string): Promise<Subproject[]> {
  return postJson<Subproject[]>("/api/project/subprojects", { path });
}

/** Start the open project again from zero, in a new SWAT+ Studio project of its folder. */
export async function restartProject(): Promise<ProjectMeta> {
  return postJson<ProjectMeta>("/api/project/restart", {});
}

export async function getFindings(): Promise<Finding[]> {
  return fetchJson<Finding[]>("/api/findings");
}

export async function getLanduse(): Promise<LanduseClass[]> {
  return fetchJson<LanduseClass[]>("/api/landuse");
}

/** HRU area by soil (the hru-data.hru soil name), shaped like the land uses. */
export async function getSoils(): Promise<LanduseClass[]> {
  return fetchJson<LanduseClass[]>("/api/soils");
}

export async function getGauges(source = "last"): Promise<GaugeFit[]> {
  return fetchJson<GaugeFit[]>(`/api/gauges?${new URLSearchParams({ source }).toString()}`);
}

/** What the Evaluation can show: the last run, and each calibrated model. */
export async function getEvaluationSources(): Promise<EvaluationSource[]> {
  return fetchJson<EvaluationSource[]>("/api/evaluation/sources");
}

/** The final ranges and the calibrated model of the screen's calibration. */
export async function getCalibrationFinal(): Promise<CalibrationFinal> {
  return fetchJson<CalibrationFinal>("/api/calibration/final");
}

/** Post-process the screen's calibration again (its last block finished). */
export async function postprocessCalibration(): Promise<CalibrationFinal> {
  return postJson<CalibrationFinal>("/api/calibration/postprocess", {});
}

/** Paired flows of one gauge; without a gauge the server picks the first that pairs. */
export async function getHydrograph(
  gauge?: string,
  timestep: Timestep = "monthly",
  source = "last"
): Promise<HydrographPoint[]> {
  const params = new URLSearchParams({ timestep, source });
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
/** The basin as a light vector drawing: channels at their centroids, joined downstream. */
export async function getBasinNetwork(): Promise<BasinNetwork> {
  return fetchJson<BasinNetwork>("/api/network");
}

export async function getCalibration(): Promise<CalibrationView> {
  return fetchJson<CalibrationView>("/api/calibration");
}

/** Start (or resume) a block of the calibration set up on the screen; it runs in the background. */
export async function startCalibrationBlock(id: string): Promise<CalibrationView> {
  await postJson<CalibrationJob>("/api/calibration/start", { block: id });
  return getCalibration();
}

/** Whether a block started here is running, and how the last one ended. */
export async function getCalibrationJob(): Promise<CalibrationJob> {
  return fetchJson<CalibrationJob>("/api/calibration/job");
}

/** Stop the block running: its finished runs are kept, and it can be resumed. */
export async function stopCalibrationBlock(): Promise<CalibrationJob> {
  return postJson<CalibrationJob>("/api/calibration/stop", {});
}

/** Reset all: every block's runs, the calibrated models and the validations are
 * deleted; the setup (Data, Criteria, Parameters) stays and block 1 waits again. */
export async function resetCalibration(): Promise<CalibrationView> {
  return postJson<CalibrationView>("/api/calibration/reset-all", {});
}

/** Start a stopped or finished block again: its runs and the later blocks' are deleted. */
export async function resetCalibrationBlock(block: string): Promise<CalibrationView> {
  return postJson<CalibrationView>("/api/calibration/reset", { block });
}

/** Every run of a finished calibration block, for the dotty plots. */
export async function getCalibrationRuns(block: string): Promise<CalibrationRuns> {
  return fetchJson<CalibrationRuns>(`/api/calibration/runs?${new URLSearchParams({ block }).toString()}`);
}

/** The accepted runs of a finished block as a flow band at the first fit gauge. */
export async function getCalibrationHydrograph(block: string): Promise<CalibrationHydrograph> {
  return fetchJson<CalibrationHydrograph>(`/api/calibration/hydrograph?${new URLSearchParams({ block }).toString()}`);
}

/** Simulated against observed monthly ET by LSU (needs the run's lsunit_wb monthly output). */
export async function getEtComparison(): Promise<EtComparison> {
  return fetchJson<EtComparison>("/api/et");
}

/** Month by month, the simulated and observed ET of some LSUs (their LSUIDs). */
export async function getEtSeries(lsus: number[]): Promise<EtSeriesList> {
  return fetchJson<EtSeriesList>(`/api/et/series?lsus=${lsus.join(",")}`);
}

/** The observed ET imported into the project, or null. */
export async function getObservedEt(): Promise<EtImport | null> {
  return fetchJson<EtImport | null>("/api/observed/et");
}

/** Import an observed ET file by LSU, keeping one of its datasets (the first without `source`). */
export async function importObservedEt(path: string, source?: string): Promise<EtImport> {
  return postJson<EtImport>("/api/observed/et/import", { path, source: source ?? null });
}

/** Remove the project's observed ET. */
export async function clearObservedEt(): Promise<void> {
  await postJson<null>("/api/observed/et/clear", {});
}

/** The LAI curve of every land use (needs the run's hru_pw monthly output). */
export async function getLaiCurves(): Promise<LaiCurves> {
  return fetchJson<LaiCurves>("/api/lai");
}

/** The subbasins and HRUs a balance can be shown for. */
export async function getBalanceOptions(): Promise<BalanceOptions> {
  return fetchJson<BalanceOptions>("/api/balance/options");
}

/**
 * The average annual water and nutrient balance of the basin, a subbasin or an
 * HRU: of the last run, or of a model ("calibrated-v1"), the mean of its runs.
 */
export async function getBalance(scope: BalanceScope, id: string, source = "last"): Promise<BalanceView> {
  const params = new URLSearchParams({ scope, id, ...(source === "last" ? {} : { source }) });
  return fetchJson<BalanceView>(`/api/balance?${params.toString()}`);
}

export async function getRecentActivity(): Promise<ActivityEntry[]> {
  return fetchJson<ActivityEntry[]>("/api/activity");
}

export class AssistantNotConnectedError extends Error {
  constructor() {
    super("The AI assistant is not connected to the swatplus-studio server yet.");
    this.name = "AssistantNotConnectedError";
  }
}

/** `swatplus-studio serve` always answers: with the configured LLM, or its mock backend. */
export const assistantConnected = true;

export async function getAssistantInfo(): Promise<AssistantInfo> {
  return fetchJson<AssistantInfo>("/api/assistant");
}

/** Stream the AI's detail of one setup-check finding (a fixed question). */
export async function streamFindingDetail(
  findingId: string,
  onChunk: (chunk: string) => void,
  signal?: AbortSignal
): Promise<void> {
  const res = await fetch("/api/setup-check/explain", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ findingId }),
    signal,
  });
  if (res.status === 501) throw new AssistantNotConnectedError();
  if (!res.ok || !res.body) {
    throw new Error(`/api/setup-check/explain failed: ${res.status} ${res.statusText}`);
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

/**
 * Stream the server's answer to `userText`; `concise` asks for a short one.
 * `screen` tells the server which screen it was asked on, so the answer
 * speaks of what that screen shows.
 */
export async function streamAssistantReply(
  userText: string,
  mode: ReplyMode,
  onChunk: (chunk: string) => void,
  signal?: AbortSignal,
  screen?: string
): Promise<void> {
  const res = await fetch("/api/assistant", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ text: userText, mode, screen }),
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
    placeholder: "Ask about this screen…",
    items: [],
    suggestions: [],
  };
}

export type { ReplyMode, RouteContext };
