import modelOptionsData from "@/mock/model_options.json";
import projectData from "@/mock/project.json";
import findingsData from "@/mock/findings.json";
import evaluationData from "@/mock/evaluation.json";
import ruleSettingsData from "@/mock/rule_settings.json";
import iterationsData from "@/mock/iterations.json";
import balanceData from "@/mock/balance.json";
import calibrationData from "@/mock/calibration.json";
import calibrationHydrographData from "@/mock/calibration_hydrograph.json";
import calibrationRunsData from "@/mock/calibration_runs.json";
import landuseData from "@/mock/landuse.json";
import soilsData from "@/mock/soils.json";
import laiData from "@/mock/lai.json";
import networkData from "@/mock/network.json";
import { MOCK_ET_IMPORT, mockEtComparison, mockEtSeries } from "./etMock";
import type {
  ActivityEntry,
  AssistantInfo,
  ValidationChoice,
  ValidationGauge,
  ValidationHydroPoint,
  ValidationJob,
  ValidationResult,
  ValidationView,
  BalanceOptions,
  BalanceScope,
  BalanceView,
  BasinNetwork,
  Block,
  CalParameter,
  CalibrationHydrograph,
  CalibrationJob,
  CalibrationRuns,
  CalibrationView,
  Finding,
  FlowFilePeek,
  FlowSeriesChoice,
  GaugeFit,
  LaiCurves,
  EtComparison,
  EtImport,
  EtSeriesList,
  HydrographPoint,
  IterationResult,
  Timestep,
  LanduseClass,
  ProjectMeta,
  Subproject,
  SetupCheckStatus,
  ObservedStation,
  ObservedStations,
  StationMatch,
  ObservedSearch,
  DownloadChoice,
  AiChoice,
  LlmProvider,
  RuleChoices,
  RuleSettings,
  SignOutInfo,
  StationChange,
  RunSetup,
  RunChoice,
  RunDraft,
  KeepOptions,
  ComputerSettings,
  EvaluationSource,
  CalibrationFinal,
  RunStatus,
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

// The name the user gave the mock project, kept like the open project; none: not named yet.
const MOCK_NAME_KEY = "swatplus-ai.mock.project-name";

function storedProjectName(): string | null {
  try {
    return localStorage.getItem(MOCK_NAME_KEY);
  } catch {
    return null;
  }
}

function mockProject(path: string): ProjectMeta {
  const name = storedProjectName();
  const { open, count } = mockSubprojects();
  return {
    ...(projectData as ProjectMeta),
    path,
    name: name ?? projectData.name,
    named: name !== null,
    subproject: open,
    subprojects: count,
  };
}

// The SWAT+ Studio projects of the example folder ("Restart project" adds one),
// kept like the open project, so a reload shows the same.
const MOCK_SUBPROJECTS_KEY = "swatplus-ai.mock.subprojects";

function mockSubprojects(): { open: number; count: number } {
  try {
    const kept = JSON.parse(localStorage.getItem(MOCK_SUBPROJECTS_KEY) ?? "null");
    if (kept && Number.isInteger(kept.open) && Number.isInteger(kept.count)) return kept;
  } catch {
    // Unreadable: one project, as a folder opened for the first time.
  }
  return { open: 1, count: 1 };
}

function keepMockSubprojects(next: { open: number; count: number }): void {
  try {
    localStorage.setItem(MOCK_SUBPROJECTS_KEY, JSON.stringify(next));
  } catch {
    // Private window: kept until the next reload.
  }
}

export async function listSubprojects(_path: string): Promise<Subproject[]> {
  await sleep(300);
  const { count } = mockSubprojects();
  return Array.from({ length: count }, (_, i) => ({
    number: i + 1,
    folder: i === 0 ? "swatplus_studio_v1" : `swatplus_studio_v1${i + 1}`,
    firstOpened: `2026-12-${String(10 + i * 3).padStart(2, "0")}T09:00:00`,
    lastOpened: `2026-12-${String(12 + i * 3).padStart(2, "0")}T17:30:00`,
    runs: i === 0 ? 4 : 1,
    calibrations: i === 0 ? 1 : 0,
  }));
}

/** A new SWAT+ Studio project in the example folder, started from zero and opened. */
export async function restartProject(): Promise<ProjectMeta> {
  await sleep(1200);
  const { count } = mockSubprojects();
  keepMockSubprojects({ open: count + 1, count: count + 1 });
  return mockProject(storedProjectPath() ?? "C:\\SWAT\\Robit");
}

export async function getProject(): Promise<ProjectMeta | null> {
  await sleep(200);
  const path = storedProjectPath();
  return path ? mockProject(path) : null;
}

export async function setProjectName(name: string): Promise<ProjectMeta> {
  await sleep(250);
  const clean = name.split(/\s+/).filter(Boolean).join(" ");
  if (!clean) throw new Error("give the project a name");
  try {
    localStorage.setItem(MOCK_NAME_KEY, clean);
  } catch {
    // Private window: the name stays until the next reload.
  }
  return mockProject(storedProjectPath() ?? "C:\\SWAT\\Robit");
}

export async function pickProjectFolder(): Promise<string | null> {
  // Stands in for the Windows folder dialog.
  await sleep(400);
  return "C:\\SWAT\\Robit";
}

// The mock setup check walks through made-up file and rule names, so the
// progress box can be seen; it ends with the example findings.
const MOCK_FILES = ["file.cio", "time.sim", "print.prt", "codes.bsn", "hru-data.hru", "soils.sol", "plants.plt", "weather-sta.cli", "output files"];
const MOCK_RULES = ["setup.files_present", "setup.sim_period_sanity", "hru.can_max_uniform", "wx.source_consistency", "setup.warmup_length"];
// The finished check is kept like the server keeps it in the project, so
// coming back shows the last analysis.
const MOCK_CHECK_KEY = "swatplus-ai.mock.setup-check";
let mockCheck: SetupCheckStatus = (() => {
  try {
    const saved = localStorage.getItem(MOCK_CHECK_KEY);
    return saved ? (JSON.parse(saved) as SetupCheckStatus) : { state: "idle" };
  } catch {
    return { state: "idle" };
  }
})();

export async function getSetupCheck(): Promise<SetupCheckStatus> {
  await sleep(60);
  return mockCheck;
}

export async function runSetupCheck(): Promise<SetupCheckStatus> {
  mockCheck = { state: "running", stage: "reading", done: 0, total: MOCK_FILES.length, item: MOCK_FILES[0] };
  const steps: SetupCheckStatus[] = [
    ...MOCK_FILES.map((item, i): SetupCheckStatus => ({ state: "running", stage: "reading", done: i, total: MOCK_FILES.length, item })),
    ...MOCK_RULES.map((item, i): SetupCheckStatus => ({ state: "running", stage: "rules", done: i, total: MOCK_RULES.length, item })),
  ];
  steps.forEach((step, i) => setTimeout(() => (mockCheck = step), 280 * i));
  setTimeout(() => {
    const now = new Date();
    const local = new Date(now.getTime() - now.getTimezoneOffset() * 60000);
    mockCheck = {
      state: "done",
      findings: findingsData as Finding[],
      checkedAt: local.toISOString().slice(0, 19),
    };
    try {
      localStorage.setItem(MOCK_CHECK_KEY, JSON.stringify(mockCheck));
    } catch {
      // private window: the result lasts until the next reload
    }
  }, 280 * steps.length);
  return mockCheck;
}

// A made-up detail, streamed word by word, to show the layout of the answer.
export async function streamFindingDetail(
  findingId: string,
  onChunk: (chunk: string) => void,
  signal?: AbortSignal
): Promise<void> {
  const finding = (findingsData as Finding[]).find((f) => f.id === findingId);
  const text = [
    "**What was checked**: " + (finding?.title ?? "this finding") + ".",
    "",
    "**What the evidence shows**: the values in the evidence above, read for this project.",
    "",
    "**Why it matters for the run**: what SWAT+ does with these inputs and what the results would show.",
    "",
    "**What to check or change**: the file and field to edit, then run the setup check again.",
    "",
    "_Example text of the mock: with an API key, the AI answers from the finding and the SWAT+ I/O docs._",
  ].join("\n");
  for (const word of text.split(/(\s+)/)) {
    if (signal?.aborted) return;
    await sleep(18);
    onChunk(word);
  }
}

// Stations of a long flow.csv (USGS daily flows), paired as the server does.
const MOCK_STATIONS: ObservedStation[] = [
  ["USGS-02378300", "MAGNOLIA RIVER AT US 98 NEAR FOLEY, ALABAMA", 42.99, null, null, null, "unmatched"],
  ["USGS-02378500", "FISH RIVER NEAR SILVER HILL AL", 143.23, 1108, 0.21, 1.008, "area"],
  ["USGS-02429000", "LIMESTONE CREEK NEAR MONROEVILLE AL", 313.39, 423, 0.15, 1.001, "area"],
  ["USGS-02469800", "SATILPA CREEK NEAR COFFEEVILLE AL", 424.76, 95, 0.56, 0.994, "area"],
  ["USGS-02471001", "CHICKASAW CREEK NEAR KUSHLA AL", 323.75, 1011, 1.12, 1.0, "area"],
  ["USGS-02471078", "FOWL RIVER AT HALF-MILE RD NEAR LAURENDINE, AL.", 42.73, 1112, 0.98, 1.073, "area"],
].map(([code, name, area, channel, dist, ratio, match]) => ({
  code: code as string,
  name: name as string,
  lat: null,
  lon: null,
  areaKm2: area as number,
  firstDate: "2010-01-01",
  lastDate: "2025-12-31",
  nDays: 5840,
  channelId: channel as number | null,
  channelName: channel === null ? null : `cha${String(channel).padStart(4, "0")}`,
  distanceKm: dist as number | null,
  areaRatio: ratio as number | null,
  match: match as StationMatch,
  position: "outlet" as const,
  series: null,
}));
let mockObserved: ObservedStations = { source: null, stations: [] };

const MOCK_OBSERVED_DIR = "C:\\SWAT\\Mobile_Bay\\model\\Mobile18\\TxtInOut\\swatplus_studio_v1\\observed";

const MOCK_SEARCH: ObservedSearch = {
  folder: MOCK_OBSERVED_DIR,
  projectFolder: MOCK_OBSERVED_DIR,
  downloads: [
    {
      path: "C:\\SWAT\\Mobile_Bay\\model\\Mobile18\\TxtInOut\\swatplus_studio_v1\\observed\\usgs_water_data",
      name: "usgs_water_data",
      accessed: "2026-11-06",
      period: "2015-01-01 through 2025-12-31",
      datasets: [
        { key: "streamflow:daily:00003", label: "Streamflow (00060), daily mean", stations: 17, comparable: true },
        { key: "streamflow_tidal:daily:00003", label: "Streamflow, tide-filtered (72137), daily mean", stations: 1, comparable: true },
        { key: "streamflow_tidal:continuous:00011", label: "Streamflow, tide-filtered (72137), continuous, averaged by day", stations: 3, comparable: true },
        { key: "streamflow:continuous:00011", label: "Streamflow (00060), continuous, averaged by day", stations: 21, comparable: true },
        { key: "streamflow:daily:00001", label: "Streamflow (00060), daily maximum", stations: 1, comparable: false },
      ],
    },
  ],
};

let mockSearchFolder = MOCK_OBSERVED_DIR;

export async function findObservedData(folder?: string): Promise<ObservedSearch> {
  await sleep(500);
  if (folder !== undefined) {
    const cleaned = folder.trim().replace(/^["']+|["']+$/g, "").trim();
    if (!cleaned) throw new Error("Give a folder to search.");
    if (!/^[a-z]:\\/i.test(cleaned)) throw new Error(`no folder ${cleaned}`);
    mockSearchFolder = cleaned;
  }
  // The mock download lies under the project's TxtInOut: another folder finds nothing.
  const txtinout = MOCK_OBSERVED_DIR.replace(/\\swatplus_studio_v1\\observed$/, "").toLowerCase();
  const inside = mockSearchFolder.toLowerCase().startsWith(txtinout);
  return { ...MOCK_SEARCH, folder: mockSearchFolder, downloads: inside ? MOCK_SEARCH.downloads : [] };
}

export async function pickDownloadFolder(start?: string): Promise<string | null> {
  await sleep(200);
  return start || MOCK_OBSERVED_DIR;
}

export async function importObservedDownloads(
  downloads: DownloadChoice[]
): Promise<ObservedStations> {
  await sleep(1200);
  return mockAddStations(
    downloads[0]?.path ?? "",
    MOCK_STATIONS.map((s) => ({ ...s, series: "Streamflow (00060), daily mean" }))
  );
}

export async function revealObservedFolder(): Promise<void> {
  await sleep(100);
}

// The mock keeps the same policy as the server: the AI the user chose, and
// no AI after signing out or removing the key in use.
const MOCK_MODELS: Record<string, string> = {
  anthropic: "claude-mock",
  openai: "gpt-mock",
  chatgpt: "gpt-plan-mock",
};
let mockSaved: string[] = ["chatgpt"];
let mockChoice: string | null = "mock";
let mockSignedInBefore = false;

function mockInfo(): AssistantInfo {
  const base = { saved: [...mockSaved], storeProblem: null, chatgptAccount: mockSignedInBefore ? "someone@example.org" : null };
  if (mockChoice === "mock") {
    return { ...base, connected: true, provider: "mock", model: "canned replies (VITE_USE_MOCK=1)", use: "offline", choice: null };
  }
  if (mockChoice === null || mockChoice === "off" || !mockSaved.includes(mockChoice)) {
    return { ...base, connected: false, provider: null, model: null, use: null, choice: mockChoice };
  }
  return {
    ...base,
    connected: true,
    provider: mockChoice,
    model: MOCK_MODELS[mockChoice] ?? null,
    use: mockChoice === "chatgpt" ? "plan" : "api_key",
    choice: mockChoice,
  };
}

export async function getAssistantInfo(): Promise<AssistantInfo> {
  await sleep(100);
  return mockInfo();
}

export async function setAssistantKey(
  provider: LlmProvider,
  key: string | null
): Promise<AssistantInfo> {
  await sleep(400);
  if (key === null) {
    mockSaved = mockSaved.filter((p) => p !== provider);
    if (mockChoice === provider) mockChoice = "off";
  } else {
    if (!mockSaved.includes(provider)) mockSaved = [...mockSaved, provider];
    mockChoice = provider;
  }
  return mockInfo();
}

export async function chooseAssistant(provider: AiChoice): Promise<AssistantInfo> {
  await sleep(200);
  if (provider !== "off" && !mockSaved.includes(provider)) {
    throw new Error(`no ${provider} credential is saved on this computer`);
  }
  mockChoice = provider;
  return mockInfo();
}

export async function signInChatGPT(_newAccount = false): Promise<AssistantInfo> {
  await sleep(1200);
  if (!mockSaved.includes("chatgpt")) mockSaved = ["chatgpt", ...mockSaved];
  mockChoice = "chatgpt";
  mockSignedInBefore = true;
  return mockInfo();
}

export async function cancelChatGPTSignIn(): Promise<void> {
  await sleep(50);
}

export async function signOutChatGPT(): Promise<SignOutInfo> {
  await sleep(400);
  mockSaved = mockSaved.filter((p) => p !== "chatgpt");
  mockChoice = "off";
  mockSignedInBefore = true;
  return { ...mockInfo(), signOut: { revoked: true } };
}

// The Setup Check rules: the server's answer for a project without choices
// (written by scripts/mock_rule_settings.py), with the choices made here.
let mockRuleChoices: RuleChoices = { disabled: [], thresholds: {} };

function mockRuleView(choices: RuleChoices): RuleSettings {
  const base = ruleSettingsData as unknown as RuleSettings;
  const rules = base.rules.map((r) => ({
    ...r,
    enabled: !choices.disabled.includes(r.id),
    parameters: r.parameters.map((p) => ({
      ...p,
      value: choices.thresholds[r.id]?.[p.name] ?? p.default,
    })),
  }));
  const changed =
    choices.disabled.length > 0 ||
    rules.some((r) => r.parameters.some((p) => p.value !== p.default));
  return { rules, changed };
}

export async function getRuleSettings(): Promise<RuleSettings> {
  await sleep(200);
  return mockRuleView(mockRuleChoices);
}

export async function saveRuleSettings(choices: RuleChoices): Promise<RuleSettings> {
  await sleep(150);
  const view = mockRuleView(choices);
  const problems = view.rules.flatMap((r) => {
    const value = Object.fromEntries(r.parameters.map((p) => [p.name, p.value]));
    return r.parameters
      .filter((p) => p.name === "low" || p.name.endsWith("_low"))
      .flatMap((p) => {
        const high = p.name.slice(0, -3) + "high";
        return high in value && value[p.name] > value[high]
          ? [`${r.id}: ${p.name} (${value[p.name]}) is above ${high} (${value[high]})`]
          : [];
      });
  });
  if (problems.length) throw new Error(problems.join("; "));
  mockRuleChoices = choices;
  return view;
}

export async function getObservedStations(): Promise<ObservedStations> {
  await sleep(150);
  return mockObserved;
}

export async function pickObservedFile(): Promise<string | null> {
  await sleep(300);
  return "C:\\SWAT\\Robit\\Observed\\observedFlow.csv";
}

// The Robit example dataset's observed flow: one station, monthly, Date,Flow.
export async function peekObserved(path: string): Promise<FlowFilePeek> {
  await sleep(250);
  return {
    path,
    kind: "series",
    columns: ["Date", "Flow"],
    rows: 60,
    first: "1993-01-01",
    last: "1997-12-01",
    timestep: "monthly",
    channels: [
      { id: 63, name: "cha63", areaKm2: 202.4 },
      { id: 61, name: "cha61", areaKm2: 151.9 },
      { id: 12, name: "cha12", areaKm2: 38.6 },
    ],
  };
}

export async function importObserved(
  path: string,
  series?: FlowSeriesChoice
): Promise<ObservedStations> {
  await sleep(900);
  if (series) {
    // Named after the file, as the server names a Date,Flow series.
    const code = path.split(/[\\/]/).pop()?.replace(/\.[^.]+$/, "") || "observedFlow";
    const station: ObservedStation = {
      code,
      name: code,
      lat: null,
      lon: null,
      areaKm2: null,
      firstDate: series.timestep === "monthly" ? "1993-01-31" : "1993-01-01",
      lastDate: "1997-12-31",
      nDays: 60,
      channelId: series.channelId,
      channelName: `cha${series.channelId}`,
      distanceKm: null,
      areaRatio: null,
      match: "manual",
      position: "outlet",
      series: `${series.timestep} mean (flow CSV)`,
    };
    return mockAddStations(path, [station]);
  }
  return mockAddStations(path, MOCK_STATIONS);
}

/** An import adds to the stations there, as on the server; one imported again is replaced. */
function mockAddStations(path: string, stations: ObservedStation[]): ObservedStations {
  const codes = new Set(stations.map((s) => s.code));
  const kept = (mockObserved?.stations ?? []).filter((s) => !codes.has(s.code));
  mockObserved = { source: path, stations: [...kept, ...stations] };
  return mockObserved;
}

// The Run tab: the Robit example's print.prt (SWAT+ Editor v4.0.1, rev. 62)
// and no SWAT+ executable chosen yet.
const MOCK_PRINT_ROWS: [string, string][] = [
  ["basin_wb", "nnyy"], ["basin_nb", "nnyy"], ["basin_ls", "nnyy"], ["basin_pw", "nnyy"],
  ["basin_aqu", "nnyy"], ["basin_res", "nnyy"], ["basin_cha", "nnyy"], ["basin_sd_cha", "nnyy"],
  ["basin_psc", "nnyy"], ["region_wb", "nnyy"], ["region_nb", "nnyy"], ["region_ls", "nnyy"],
  ["region_pw", "nnyy"], ["region_aqu", "nnyy"], ["region_res", "nnyy"], ["region_sd_cha", "nnyy"],
  ["region_psc", "nnyy"], ["water_allo", "nnyy"], ["lsunit_wb", "nyyy"], ["lsunit_nb", "nnyy"],
  ["lsunit_ls", "nnyy"], ["lsunit_pw", "nnyy"], ["hru_wb", "nnyy"], ["hru_nb", "nnyy"],
  ["hru_ls", "nnyy"], ["hru_pw", "nyyy"], ["hru-lte_wb", "nnyy"], ["hru-lte_nb", "nnyy"],
  ["hru-lte_ls", "nnyy"], ["hru-lte_pw", "nnyy"], ["channel", "nnyy"], ["channel_sd", "yyyy"],
  ["aquifer", "nyyy"], ["reservoir", "nnyy"], ["recall", "nnyy"], ["hyd", "nnyy"], ["ru", "nnyy"],
  ["pest", "nnyy"], ["basin_salt", "nnnn"], ["hru_salt", "nnnn"], ["ru_salt", "nnnn"],
  ["aqu_salt", "nnnn"], ["channel_salt", "nnnn"], ["res_salt", "nnnn"], ["wetland_salt", "nnnn"],
  ["basin_cs", "nnnn"], ["hru_cs", "nnnn"], ["ru_cs", "nnnn"], ["aqu_cs", "nnnn"],
  ["channel_cs", "nnnn"], ["res_cs", "nnnn"], ["wetland_cs", "nnnn"], ["gwflow_wb", "nnnn"],
  ["gwflow_flux", "nnnn"], ["gwflow_heat", "nnnn"], ["gwflow_solute", "nnnn"],
  ["gwflow_obs", "nnnn"], ["gwflow_pump", "nnnn"],
];

// What Keep offers per print.prt row: the output columns SWAT+ writes and the
// objects of the Robit example.
const ids = (prefix: string, n: number, width: number) =>
  Array.from({ length: n }, (_, i) => `${prefix}${String(i + 1).padStart(width, "0")}`);
const KEEP_VARIABLES: Record<string, string[]> = {
  wb: ["precip", "snofall", "snomlt", "surq_gen", "latq", "wateryld", "perc", "et", "ecanopy", "eplant", "esoil", "surq_cont", "cn", "sw_ave", "pet", "qtile", "irr"],
  nb: ["grzn", "grzp", "lab_min_p", "act_sta_p", "fertn", "fertp", "fixn", "denit", "act_nit_n", "act_sta_n", "nuptake", "puptake"],
  ls: ["sedyld", "sedorgn", "sedorgp", "surqno3", "latno3", "surqsolp", "usle", "sedmin", "tileno3"],
  pw: ["lai", "bioms", "yield", "residue", "sol_tmp", "strsw", "strsa", "strstmp", "strsn", "strsp", "tmx", "tmn", "tmpav", "solrad", "wndspd", "rhum", "phubase0"],
  channel_sd: ["flo_in", "flo_out", "precip", "evap", "seep", "sed_in", "sed_out", "orgn_out", "sedp_out", "no3_out", "solp_out", "nh3_out", "no2_out", "water_temp"],
  aquifer: ["flo", "dep_wt", "stor", "rchrg", "seep", "revap", "no3_st", "minp", "orgn", "orgp", "flo_cha", "flo_res", "flo_ls"],
};
// The rows the server can keep (runner/keep.py KEEPABLE); a basin row has one object.
const KEEP_OBJECTS: Record<string, string[]> = {
  basin: [],
  lsunit: ids("rtu", 181, 3),
  hru: ids("hru", 295, 4),
  channel: ids("cha", 91, 2),
  aquifer: ids("aqu", 19, 2),
  reservoir: ids("res", 3, 1),
};
const KEEPABLE = new Set([
  "basin_wb", "basin_nb", "basin_ls", "basin_pw", "lsunit_wb", "lsunit_nb", "lsunit_ls", "lsunit_pw",
  "hru_wb", "hru_nb", "hru_ls", "hru_pw", "channel_sd", "aquifer", "reservoir",
]);
function mockKeepOptions(name: string): KeepOptions | null {
  if (!KEEPABLE.has(name)) return null;
  const family = name.split("_")[0];
  const suffix = name.slice(family.length + 1);
  const variables = KEEP_VARIABLES[name] ?? KEEP_VARIABLES[suffix] ?? KEEP_VARIABLES.aquifer;
  return { variables, objects: KEEP_OBJECTS[family] ?? [] };
}

const MOCK_RUN_SETUP: RunSetup = {
  // None chosen yet: the user browses to the executable (pickExecutable below).
  executables: [],
  executable: null,
  projectRevision: "62",
  start: "1990-01-01",
  end: "2013-12-31",
  warmupYears: 3,
  step: 0,
  // read from the Robit example's codes.bsn and file.cio
  modelOptions: modelOptionsData.modelOptions as RunSetup["modelOptions"],
  precipitation: modelOptionsData.precipitation,
  outputs: MOCK_PRINT_ROWS.map(([name, flags]) => ({
    name,
    daily: flags[0] === "y",
    monthly: flags[1] === "y",
    yearly: flags[2] === "y",
    avann: flags[3] === "y",
  })),
  options: { csvout: true, cropYld: false, mgtout: false, hydcon: false, fdcout: false },
  keepOptions: Object.fromEntries(
    MOCK_PRINT_ROWS.flatMap(([name]) => {
      const options = mockKeepOptions(name);
      return options ? [[name, options]] : [];
    })
  ),
};

// The mock keeps the screen's draft and the executable in memory, as the server keeps them on disk.
let mockRunDraft: RunDraft | null = null;
let mockExecutable: string | null = null;
let mockParallelRuns = 4;
const MOCK_CORES = 8;

const MOCK_RUN_SECONDS = 24;
let mockRun: { startedAt: number; stoppedAt: number | null } | null = null;

export async function getRunSetup(): Promise<RunSetup> {
  await sleep(300);
  return {
    ...MOCK_RUN_SETUP,
    executable: mockExecutable,
    executables: mockExecutable ? [{ path: mockExecutable, label: mockExecutable.split("\\").pop() ?? "", revision: null }] : [],
    draft: mockRunDraft,
  };
}

export async function saveRunDraft(draft: RunDraft & { executable: string | null }): Promise<void> {
  await sleep(60);
  const { executable, ...rest } = draft;
  if (executable) mockExecutable = executable;
  mockRunDraft = rest;
}

export async function startRun(choice: RunChoice): Promise<RunStatus> {
  await sleep(300);
  const { executable, ...rest } = choice;
  mockExecutable = executable;
  // the files hold the choice now: the setup is what ran, and the draft goes
  Object.assign(MOCK_RUN_SETUP, { start: rest.start, end: rest.end, warmupYears: rest.warmupYears, step: rest.step, outputs: rest.outputs, options: rest.options });
  mockRunDraft = null;
  mockRun = { startedAt: Date.now(), stoppedAt: null };
  return getRunStatus();
}

export async function getComputerSettings(): Promise<ComputerSettings> {
  await sleep(120);
  return { parallelRuns: mockParallelRuns, standardParallelRuns: 4, cores: MOCK_CORES };
}

export async function setParallelRuns(parallelRuns: number): Promise<ComputerSettings> {
  await sleep(120);
  if (!Number.isInteger(parallelRuns) || parallelRuns < 1 || parallelRuns > MOCK_CORES) {
    throw new Error(`runs at once must be a whole number from 1 to ${MOCK_CORES}`);
  }
  mockParallelRuns = parallelRuns;
  return getComputerSettings();
}

export async function pickExecutable(): Promise<string | null> {
  await sleep(300);
  return "C:\\SWAT\\Robit\\swatplus-62-ifo-win_amd64-Rel.exe";
}

export async function stopRun(): Promise<RunStatus> {
  if (mockRun && mockRun.stoppedAt === null) mockRun.stoppedAt = Date.now();
  return getRunStatus();
}

export async function getRunStatus(): Promise<RunStatus> {
  await sleep(80);
  if (!mockRun) {
    return {
      state: "idle", year: null, yearIndex: null, years: null, fraction: null,
      startedAt: null, finishedAt: null, log: [], error: null,
    };
  }
  const end = mockRun.stoppedAt ?? Date.now();
  const seconds = (end - mockRun.startedAt) / 1000;
  const first = Number(MOCK_RUN_SETUP.start.slice(0, 4));
  const years = Number(MOCK_RUN_SETUP.end.slice(0, 4)) - first + 1;
  const fraction = Math.min(1, seconds / MOCK_RUN_SECONDS);
  const yearIndex = Math.min(years, Math.floor(fraction * years) + 1);
  const finished = fraction >= 1;
  const day = Math.max(1, Math.round((fraction * years - (yearIndex - 1)) * 365));
  const date = new Date(Date.UTC(first - 1 + yearIndex, 0, day));
  const shown = date.toISOString().slice(0, 10);
  const log = [
    "                  SWAT+               ",
    "             Revision 61.0.1         ",
    " Reading input files . . .",
    ...(finished ? [" Execution successfully completed "] : [` Original Simulation  ${shown}  Yr ${yearIndex} of ${years}`]),
  ];
  return {
    state: mockRun.stoppedAt !== null ? "stopped" : finished ? "done" : "running",
    year: first - 1 + yearIndex,
    yearIndex,
    years,
    fraction,
    startedAt: new Date(mockRun.startedAt).toISOString(),
    finishedAt: finished || mockRun.stoppedAt !== null ? new Date(end).toISOString() : null,
    log,
    error: null,
  };
}

export async function updateStation(
  station: string,
  change: StationChange
): Promise<ObservedStations> {
  await sleep(300);
  if (change.channelId !== undefined) return setStationChannel(station, change.channelId);
  mockObserved = {
    ...mockObserved,
    stations: mockObserved.stations.map((s) => {
      if (s.code !== station) return s;
      if (change.position) return { ...s, position: change.position };
      if (change.included === false)
        return { ...s, match: "excluded" as const, channelId: null, channelName: null };
      if (change.included === true) return MOCK_STATIONS.find((m) => m.code === station) ?? s;
      return s;
    }),
  };
  return mockObserved;
}

export async function setStationChannel(
  station: string,
  channelId: number | null
): Promise<ObservedStations> {
  await sleep(400);
  mockObserved = {
    ...mockObserved,
    stations: mockObserved.stations.map((s) =>
      s.code !== station
        ? s
        : channelId === null
          ? (MOCK_STATIONS.find((m) => m.code === station) ?? s)
          : { ...s, channelId, channelName: `cha${String(channelId).padStart(4, "0")}`, match: "manual" }
    ),
  };
  return mockObserved;
}

export async function openProject(path: string, subproject?: number): Promise<ProjectMeta> {
  await sleep(1500);
  const known = mockSubprojects();
  if (subproject) keepMockSubprojects({ ...known, open: Math.min(subproject, known.count) });
  try {
    localStorage.setItem(MOCK_PROJECT_KEY, path);
  } catch {
    // Private window: the project stays open until the next reload.
  }
  return mockProject(path);
}

export async function getFindings(): Promise<Finding[]> {
  await sleep(300);
  return findingsData as Finding[];
}

// Mock gauges: the outlet, scored daily and monthly from the last mock
// iteration, so the Evaluation screen has rows to show offline.
// Streamflow at gauges: what the app's Python code answers on the synthetic
// series of hydrograph.json, per source and time step (written by
// scripts/mock_evaluation.py), so the rows, the metrics, the band's factors
// and the plot agree. Example data, not a reference.
type MockEvaluation = Record<
  string,
  { gauges: GaugeFit[]; hydrograph: Record<Timestep, HydrographPoint[]> }
>;
const MOCK_EVALUATION = evaluationData as unknown as MockEvaluation;

export async function getGauges(source = "last"): Promise<GaugeFit[]> {
  await sleep(300);
  const found = MOCK_EVALUATION[source];
  if (!found) throw new Error(`no calibrated model ${JSON.stringify(source)}`);
  return found.gauges;
}

export async function getHydrograph(
  gauge?: string,
  timestep: Timestep = "monthly",
  source = "last"
): Promise<HydrographPoint[]> {
  await sleep(400);
  const found = MOCK_EVALUATION[source];
  if (!found) throw new Error(`no calibrated model ${JSON.stringify(source)} with ${timestep} flow`);
  if (gauge !== undefined && !found.gauges.some((g) => g.code === gauge)) {
    throw new Error(`unknown gauge ${JSON.stringify(gauge)}`);
  }
  return found.hydrograph[timestep];
}

const MOCK_SOURCES: EvaluationSource[] = [
  { id: "last", label: "Last run (Run SWAT+)", accepted: null },
  { id: "calibrated-v1", label: "Calibrated model v1 (73 accepted runs)", accepted: 73 },
];

export async function getEvaluationSources(): Promise<EvaluationSource[]> {
  await sleep(150);
  return MOCK_SOURCES;
}

const MOCK_FINAL: CalibrationFinal = {
  calibration: "v1",
  lastBlock: "iteration3/runs",
  model: { id: "calibrated-v1", label: "Calibrated model v1 (73 accepted runs)", accepted: 73 },
  ranges: [
    { parameter: "cn2", change: "pctchg", initialMin: -25, initialMax: 25, finalMin: -18.4213, finalMax: 6.0312 },
    { parameter: "esco", change: "absval", initialMin: 0.01, initialMax: 1, finalMin: 0.31207, finalMax: 0.71884 },
    { parameter: "epco", change: "absval", initialMin: 0.01, initialMax: 1, finalMin: 0.05112, finalMax: 0.80931 },
    { parameter: "perco", change: "absval", initialMin: 0.01, initialMax: 1, finalMin: 0.86102, finalMax: 0.98877 },
    { parameter: "alpha_bf", change: "absval", initialMin: 0.001, initialMax: 0.3, finalMin: 0.13004, finalMax: 0.27129 },
    { parameter: "surlag", change: "absval", initialMin: 1, initialMax: 24, finalMin: 2.41, finalMax: 17.8 },
  ],
};

export async function getCalibrationFinal(): Promise<CalibrationFinal> {
  await sleep(200);
  return MOCK_FINAL;
}

export async function postprocessCalibration(): Promise<CalibrationFinal> {
  await sleep(900);
  return MOCK_FINAL;
}

export async function getIterations(): Promise<IterationResult[]> {
  await sleep(300);
  return iterationsData as IterationResult[];
}

// The Robit example's calibration, its six blocks finished. With
// ?example=new in the address the mock starts a new calibration instead
// (every block waiting, the standard setup): "Run" starts the next block,
// which finishes a few seconds later with the example's results.
// ?example=progress goes back.
const EXAMPLE_CALIBRATION = calibrationData as CalibrationView;
const MOCK_BLOCK_SECONDS = 8;
let mockCalibrationMode: "progress" | "new" = "progress";
let mockCalibration: CalibrationView = EXAMPLE_CALIBRATION;
const mockBlockStarts = new Map<string, number>();

function waitingBlock(block: Block): Block {
  if (block.kind === "sensitivity") {
    return {
      ...block,
      status: "waiting",
      progress: null,
      parameters: block.parameters.map((p) => ({ ...p, muStar: null, sigma: null, group: null })),
    };
  }
  return {
    ...block,
    status: "waiting",
    progress: null,
    accepted: null,
    best: null,
    parameters: block.parameters.map((p) => ({ ...p, newMin: null, newMax: null })),
  };
}

function newMockCalibration(): CalibrationView {
  const validation = EXAMPLE_CALIBRATION.validation;
  return {
    ...EXAMPLE_CALIBRATION,
    blocks: EXAMPLE_CALIBRATION.blocks.map(waitingBlock),
    validation: validation ? { ...validation, status: "waiting", runs: null, ok: null, accepted: null } : null,
  };
}

// A start runs every block after it, as the server does; a stop ends the chain.
let mockChain = false;

function advanceMockCalibration(): void {
  const now = Date.now();
  const before = mockCalibration.blocks;
  mockCalibration = {
    ...mockCalibration,
    blocks: mockCalibration.blocks.map((b) => {
      const start = mockBlockStarts.get(b.id);
      const target = EXAMPLE_CALIBRATION.blocks.find((t) => t.id === b.id);
      if (start === undefined || !target || !b.progress) return b;
      const share = (now - start) / 1000 / MOCK_BLOCK_SECONDS;
      if (share >= 1) {
        mockBlockStarts.delete(b.id);
        return target;
      }
      const ok = Math.round(b.progress.total * share);
      return { ...b, progress: { ...b.progress, ok, pending: b.progress.total - ok } };
    }),
  };
  // The block that just finished hands over to the next one.
  const ended = mockCalibration.blocks.findIndex(
    (b, i) => before[i].status === "running" && b.status === "finished"
  );
  const next = mockCalibration.blocks[ended + 1];
  if (mockChain && ended >= 0 && next && next.status === "waiting") startMockBlock(ended + 1);
  else if (ended >= 0) mockChain = false;
}

function startMockBlock(index: number): void {
  const id = mockCalibration.blocks[index].id;
  const total = EXAMPLE_CALIBRATION.blocks[index]?.progress?.total ?? 250;
  mockBlockStarts.set(id, Date.now());
  mockCalibration = {
    ...mockCalibration,
    blocks: mockCalibration.blocks.map((b) =>
      b.id === id
        ? {
            ...b,
            status: "running",
            progress: { step: id, total, ok: 0, failed: 0, timeout: 0, pending: total, meanSeconds: null, finished: false },
          }
        : b
    ),
  };
}

export async function getCalibration(): Promise<CalibrationView> {
  await sleep(300);
  const asked = new URLSearchParams(window.location.search).get("example");
  if ((asked === "new" || asked === "progress") && asked !== mockCalibrationMode) {
    mockCalibrationMode = asked;
    mockCalibration = asked === "new" ? newMockCalibration() : EXAMPLE_CALIBRATION;
    mockBlockStarts.clear();
  }
  advanceMockCalibration();
  return mockCalibration;
}

/** Start a waiting block whose block before has finished; the ones after it follow. */
export async function startCalibrationBlock(id: string): Promise<CalibrationView> {
  await sleep(300);
  const index = mockCalibration.blocks.findIndex((b) => b.id === id);
  const block = mockCalibration.blocks[index];
  const before = mockCalibration.blocks[index - 1];
  const startable = block && (block.status === "waiting" || block.status === "stopped");
  if (!startable || (before && before.status !== "finished")) {
    throw new Error(`block ${index + 1} cannot start yet`);
  }
  mockChain = true;
  startMockBlock(index);
  return mockCalibration;
}

export async function getCalibrationJob(): Promise<CalibrationJob> {
  const running = mockCalibration.blocks.find((b) => b.status === "running");
  return { state: running ? "running" : "idle", block: running?.id ?? null, error: null };
}

/** Stop the block running: it shows stopped and can be resumed. */
export async function stopCalibrationBlock(): Promise<CalibrationJob> {
  await sleep(200);
  advanceMockCalibration();
  mockChain = false;
  mockBlockStarts.clear();
  mockCalibration = {
    ...mockCalibration,
    blocks: mockCalibration.blocks.map((b) => (b.status === "running" ? { ...b, status: "stopped" } : b)),
  };
  return { state: "stopped", block: null, error: null };
}

/** A stopped or finished block, and the blocks after it, waiting again. */
export async function resetCalibrationBlock(block: string): Promise<CalibrationView> {
  await sleep(300);
  const index = mockCalibration.blocks.findIndex((b) => b.id === block);
  const status = mockCalibration.blocks[index]?.status;
  if (status !== "stopped" && status !== "finished") {
    throw new Error(`block ${index + 1} is ${status ?? "unknown"}: only a stopped or finished block can be reset`);
  }
  for (let i = index; i < mockCalibration.blocks.length; i++) {
    mockBlockStarts.delete(mockCalibration.blocks[i].id);
  }
  mockCalibration = {
    ...mockCalibration,
    blocks: mockCalibration.blocks.map((b, i) =>
      i < index
        ? b
        : b.kind === "calibration"
          ? { ...b, status: "waiting", progress: null, accepted: null, best: null }
          : { ...b, status: "waiting", progress: null }
    ),
  };
  return mockCalibration;
}

/** Reset all: every block waiting again, with the setup as it is. */
export async function resetCalibration(): Promise<CalibrationView> {
  await sleep(200);
  mockCalibrationMode = "new";
  mockBlockStarts.clear();
  mockCalibration = newMockCalibration();
  return mockCalibration;
}

// Mock runs and hydrograph of a finished block: the Robit example's annual blocks
// (the runs of "iteration1/morris" and "iteration1/runs", the hydrograph of the second).
export async function getCalibrationRuns(block: string): Promise<CalibrationRuns> {
  await sleep(250);
  const runs = (calibrationRunsData as unknown as Record<string, CalibrationRuns>)[block];
  if (!runs) throw new Error(`the example data has the runs of the annual blocks only, not of ${block}`);
  return runs;
}

export async function getCalibrationHydrograph(block: string): Promise<CalibrationHydrograph> {
  await sleep(250);
  const hydro = (calibrationHydrographData as unknown as Record<string, CalibrationHydrograph>)[block];
  if (!hydro) throw new Error(`the example data has the hydrograph of the annual calibration only, not of ${block}`);
  return hydro;
}

// Mock balance: Robit average annual outputs for the basin, its subbasins and the largest HRU of each land use.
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

// The Robit example's 91 channels (chandeg.con) and their links, as the server draws them.
export async function getBasinNetwork(): Promise<BasinNetwork> {
  await sleep(200);
  return networkData as BasinNetwork;
}

export async function getSoils(): Promise<LanduseClass[]> {
  await sleep(250);
  return soilsData as LanduseClass[];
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
  signal?: AbortSignal,
  _screen?: string // the canned replies do not depend on the screen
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
      items: ["15 findings", "2 errors", "Robit basin"],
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
      items: ["NSE 0.58", "PBIAS −8.3%", "cha63"],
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
    placeholder: "Ask about the Robit basin, the model, or where to start…",
    items: ["Robit basin", "tropical highland", "ready"],
    suggestions: [
      "Summarize the Robit basin for me.",
      "What should I do next?",
      "Is the warmup long enough for this biome?",
    ],
  };
}

// Mock LAI curves: the Robit example's run (1993-2013 printed) with the hru_pw monthly flag on.
export async function getLaiCurves(): Promise<LaiCurves> {
  await sleep(250);
  return laiData as unknown as LaiCurves;
}

// Mock ET by landscape unit (see etMock.ts). The observed ET starts imported;
// importing or removing it here changes what the Evaluation screen shows.
let mockObservedEt: EtImport | null = MOCK_ET_IMPORT;

export async function getEtComparison(): Promise<EtComparison> {
  await sleep(300);
  return mockEtComparison(mockObservedEt);
}

export async function getEtSeries(lsus: number[]): Promise<EtSeriesList> {
  await sleep(200);
  return mockEtSeries(lsus, mockObservedEt);
}

export async function getObservedEt(): Promise<EtImport | null> {
  await sleep(150);
  return mockObservedEt;
}

export async function importObservedEt(path: string, source?: string): Promise<EtImport> {
  await sleep(500);
  const chosen = source ?? "modis";
  mockObservedEt = {
    ...MOCK_ET_IMPORT,
    file: path,
    source: chosen,
    valueColumn: `${chosen}_et_mm`,
    coverageColumn: chosen === "modis" ? "modis_valid_fraction" : `${chosen}_valid_fraction`,
    unmatched: [9991, 9992],
    unmatchedCount: 2,
    imported: new Date().toISOString(),
  };
  return mockObservedEt;
}

export async function clearObservedEt(): Promise<void> {
  await sleep(150);
  mockObservedEt = null;
}

// --- Validation ---------------------------------------------------------------------
// Made up: calibration v2 (46 accepted sets) validated once over 2010-2019 at
// the Robit example's station; a new validation runs for MOCK_VALIDATION_SECONDS.

const MOCK_VALIDATION_STATIONS = [
  { code: "syntheticDailyFlow", name: "syntheticDailyFlow", channelId: 63, coverage: 0.97 },
];

const MOCK_CALIBRATION_METRICS: Record<string, ValidationGauge["calibration"]> = {
  syntheticDailyFlow: { nse: 0.81, kge: 0.78, pbias: -4.2, r2: 0.84 },
};

function mockHydrograph(scale: number, seed: number): ValidationHydroPoint[] {
  const points: ValidationHydroPoint[] = [];
  let state = seed;
  const noise = () => {
    state = (state * 16807) % 2147483647;
    return state / 2147483647 - 0.5;
  };
  for (let year = 2010; year <= 2019; year++) {
    for (let month = 1; month <= 12; month++) {
      const season = 1 + 0.65 * Math.sin(((month - 3) / 12) * 2 * Math.PI);
      const wet = 1 + 0.35 * Math.sin((year - 2010) * 1.3);
      const median = scale * season * wet * (1 + 0.15 * noise());
      points.push({
        date: `${year}-${String(month).padStart(2, "0")}`,
        observed: month === 7 && year === 2014 ? null : median * (1 + 0.35 * noise()),
        median,
        low: median * (0.72 + 0.08 * noise()),
        high: median * (1.3 + 0.1 * noise()),
      });
    }
  }
  return points;
}

function mockValidationResult(id: string, sets: number, accepted: number): ValidationResult {
  const spread = (value: number | null, width: number) =>
    value === null ? { median: null, min: null, max: null } : { median: value, min: value - width, max: value + width };
  return {
    id,
    calibration: "calibration/v2",
    period: { firstYear: 2008, lastYear: 2019, warmupYears: 2 },
    finishedAt: "2026-11-21T18:42:00",
    sets,
    ok: sets - 2,
    accepted,
    gauges: MOCK_VALIDATION_STATIONS.map((s, i) => {
      const cal = MOCK_CALIBRATION_METRICS[s.code];
      const drop = 0.06 + 0.05 * i;
      return {
        code: s.code,
        name: s.name,
        channelId: s.channelId,
        calibration: cal,
        nse: spread(cal.nse === null ? null : cal.nse - drop, 0.09),
        kge: spread(cal.kge === null ? null : cal.kge - drop * 0.8, 0.08),
        pbias: spread(cal.pbias === null ? null : cal.pbias + 3.5 + 2 * i, 4.5),
        r2: spread(cal.r2 === null ? null : cal.r2 - drop * 0.7, 0.07),
      };
    }),
    hydrographs: Object.fromEntries(
      MOCK_VALIDATION_STATIONS.map((s, i) => [s.code, mockHydrograph(0.33 / (i + 1), 7 + i * 11)])
    ),
  };
}

const MOCK_VALIDATION_SECONDS = 20;
let mockValidationResults: ValidationResult[] = [mockValidationResult("validation/v1", 46, 38)];
let mockValidation: { startedAt: number; stoppedAt: number | null; total: number; id: string } | null =
  null;

function mockValidationJob(): ValidationJob {
  if (!mockValidation) {
    return { state: "idle", folder: null, done: 0, total: 0, ok: 0, startedAt: null, message: null };
  }
  const end = mockValidation.stoppedAt ?? Date.now();
  const fraction = Math.min(1, (end - mockValidation.startedAt) / (MOCK_VALIDATION_SECONDS * 1000));
  const done = Math.round(fraction * mockValidation.total);
  const state = mockValidation.stoppedAt !== null ? "stopped" : fraction >= 1 ? "done" : "running";
  if (state === "done" && !mockValidationResults.some((r) => r.id === mockValidation!.id)) {
    mockValidationResults = [
      mockValidationResult(mockValidation.id, mockValidation.total, mockValidation.total - 9),
      ...mockValidationResults,
    ];
  }
  return {
    state,
    folder: mockValidation.id,
    done,
    total: mockValidation.total,
    ok: Math.max(0, done - (done > 10 ? 1 : 0)),
    startedAt: new Date(mockValidation.startedAt).toISOString(),
    message: null,
  };
}

export async function getValidation(_calibration?: string): Promise<ValidationView> {
  await sleep(300);
  return {
    setup: {
      calibrations: [
        {
          id: "calibration/v2",
          label: "Calibration v2",
          finishedAt: "2026-11-21T09:15:00",
          window: { start: "2000-01-01", end: "2009-12-31" },
          blocks: 6,
          acceptedSets: 46,
        },
        {
          id: "calibration/v1",
          label: "Calibration v1",
          finishedAt: "2026-11-12T17:02:00",
          window: { start: "2000-01-01", end: "2004-12-31" },
          blocks: 6,
          acceptedSets: 12,
        },
      ],
      calibration: "calibration/v2",
      simulated: { start: "1995-01-01", end: "2019-12-31" },
      period: { firstYear: 2008, lastYear: 2019, warmupYears: 2 },
      stations: MOCK_VALIDATION_STATIONS.map((s) => ({ ...s, calibration: MOCK_CALIBRATION_METRICS[s.code] })),
      executable: "C:\SWAT\SWATPlus\SWATPlusEditor\resources\app.asar.unpacked\static\swat_exe\rev61.0.2.61_64rel.exe",
    },
    job: mockValidationJob(),
    results: mockValidationResults,
  };
}

export async function startValidation(choice: ValidationChoice): Promise<ValidationJob> {
  await sleep(300);
  const total = choice.calibration === "calibration/v1" ? 12 : 46;
  mockValidation = {
    startedAt: Date.now(),
    stoppedAt: null,
    total,
    id: `validation/v${mockValidationResults.length + 1}`,
  };
  return mockValidationJob();
}

export async function getValidationJob(): Promise<ValidationJob> {
  await sleep(100);
  return mockValidationJob();
}

export async function stopValidation(): Promise<ValidationJob> {
  if (mockValidation && mockValidation.stoppedAt === null) mockValidation.stoppedAt = Date.now();
  return mockValidationJob();
}
