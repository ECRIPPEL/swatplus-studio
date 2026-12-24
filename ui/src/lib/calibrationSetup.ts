// The setup of a calibration, at the top of the Calibration screen: what
// each observed station is used for and which criteria are scored, the
// period compared, and the parameters tested at each scale. The observed
// data themselves are imported once for the project, on Home; the setup
// lists the project's paired stations. A part locks once a block has run
// with it: the criteria and the annual parameters with block 1, the
// monthly ones with block 3, the daily ones with block 5.
//
// The server keeps it per project (GET / POST /api/calibration/setup) and
// lists the parameters of the project's cal_parms.cal
// (GET /api/calibration/parameters); the mock (VITE_USE_MOCK=1) keeps a
// setup of the Robit example in memory.

import catalogData from "@/mock/parameter_catalog.json";
import { MOCK_ET_IMPORT } from "./etMock";
import type { CalibrationScale, ChannelPosition } from "./types";
import { formatNumber } from "./utils";

export type ChangeType = "absval" | "pctchg" | "abschg";

/** One row of the project's cal_parms.cal: a parameter SWAT+ can calibrate. */
export interface CatalogParameter {
  name: string;
  // hru, sol, aqu, bsn, rte, ...
  objType: string;
  absMin: number;
  absMax: number;
  units: string | null;
}

export interface SetupParameter {
  // unique label (alpha_bf for the aquifer's alpha)
  key: string;
  // name in cal_parms.cal
  name: string;
  objType: string;
  change: ChangeType;
  min: number;
  max: number;
  // the legal range of cal_parms.cal
  absMin: number;
  absMax: number;
  units: string | null;
  active: boolean;
  // standard: part of the standard set of this scale; added: chosen from the list
  origin: "standard" | "added";
}

export interface ScaleSetup {
  // parameters first tested at this scale, with their starting ranges
  own: SetupParameter[];
  // parameters carried from the scale before that this scale leaves out
  dropped: string[];
}

export interface SetupStation {
  code: string;
  name: string | null;
  channelId: number;
  channelName: string;
  position: ChannelPosition;
  areaKm2: number | null;
  firstDate: string;
  lastDate: string;
  // the baseflow index needs a subbasin outlet (its aquifers discharge there)
  subbasinOutlet: boolean;
  // the model's drainage area at the station's channel
  catchmentKm2: number;
  // floodplain aquifers that drain to the station: its simulated baseflow
  aquifers: number;
  // Eckhardt baseflow index of the observed daily flow
  observedBfi: number | null;
  rc: boolean;
  fit: boolean;
  bfi: boolean;
}

// The project's observed ET by landscape unit (monthly), when it has one.
export interface EtData {
  file: string;
  source: string; // modis, openet, et
  lsus: number;
  firstDate: string;
  lastDate: string;
}

export interface CalibrationSetup {
  // the project's observed stations paired with a channel, and what each is used for
  stations: SetupStation[];
  // the water volume (RC) is always scored
  criteria: { fit: boolean; bfi: boolean; et: boolean };
  et: EtData | null;
  window: { start: string; end: string };
  // the days the Run screen's model run prints (time.sim after the warm-up years)
  printed: { start: string; end: string } | null;
  // the calibration's warm-up: its runs simulate from that many years before the
  // period compared to its end, inside the Run screen's period (`run`)
  warmupYears: number;
  run: { start: string; end: string } | null;
  scales: Record<CalibrationScale, ScaleSetup>;
}

/** The first and last year the calibration's runs simulate, the warm-up included. */
export function simulatedYears(setup: CalibrationSetup): [number, number] {
  return [Number(setup.window.start.slice(0, 4)) - setup.warmupYears, Number(setup.window.end.slice(0, 4))];
}

export const SCALES: CalibrationScale[] = ["annual", "monthly", "daily"];

// ---- what the screen derives from a setup ----

/** A parameter as tested at one scale; `from` is the scale it is carried from. */
export interface ScaleRow {
  parameter: SetupParameter;
  from: CalibrationScale | null;
}

/** Every parameter of a scale: carried from the scale before (on unless dropped), then its own. */
export function scaleRows(setup: CalibrationSetup, scale: CalibrationScale): ScaleRow[] {
  const index = SCALES.indexOf(scale);
  const own = setup.scales[scale].own.map((parameter) => ({ parameter, from: null }));
  if (index === 0) return own;
  const before = SCALES[index - 1];
  const dropped = new Set(setup.scales[scale].dropped);
  const carried = activeParameters(setup, before).map((p) => ({
    parameter: { ...p, active: !dropped.has(p.key) },
    from: before,
  }));
  return [...carried, ...own];
}

/** The parameters switched on at a scale. */
export function activeParameters(setup: CalibrationSetup, scale: CalibrationScale): SetupParameter[] {
  return scaleRows(setup, scale)
    .filter((r) => r.parameter.active)
    .map((r) => r.parameter);
}

/** Add parameters from the list at a scale; later scales then carry them. */
export function addParameters(
  setup: CalibrationSetup,
  scale: CalibrationScale,
  chosen: CatalogParameter[]
): CalibrationSetup {
  const names = new Set(chosen.map((c) => c.name));
  const index = SCALES.indexOf(scale);
  const scales = { ...setup.scales };
  for (const s of SCALES.slice(index + 1)) {
    scales[s] = { ...scales[s], own: scales[s].own.filter((p) => !names.has(p.name)) };
  }
  const added: SetupParameter[] = chosen.map((c) => ({
    key: c.name,
    name: c.name,
    objType: c.objType,
    change: "absval",
    min: c.absMin,
    max: c.absMax,
    absMin: c.absMin,
    absMax: c.absMax,
    units: c.units,
    active: true,
    origin: "added",
  }));
  scales[scale] = { ...scales[scale], own: [...scales[scale].own, ...added] };
  return { ...setup, scales };
}

const overlaps = (first: string, last: string, start: string, end: string) => first <= end && last >= start;

/** Whether a station has observed days in the period compared. */
export function coversWindow(station: SetupStation, setup: CalibrationSetup): boolean {
  return overlaps(station.firstDate, station.lastDate, setup.window.start, setup.window.end);
}

/** Whether the observed ET has months in the period compared. */
export function etCoversWindow(et: EtData, setup: CalibrationSetup): boolean {
  return overlaps(et.firstDate, et.lastDate, setup.window.start, setup.window.end);
}

/** What must change in the observed data or the period before block 1 can start. */
export function dataIssues(setup: CalibrationSetup): string[] {
  const issues: string[] = [];
  if (setup.stations.length === 0) issues.push("Import the observed streamflow on Home.");
  if (!(setup.window.start < setup.window.end)) issues.push("The period compared must end after it starts.");
  const run = setup.run;
  const [first] = simulatedYears(setup);
  if (run && (first < Number(run.start.slice(0, 4)) || setup.window.end > run.end))
    issues.push(
      `The period compared, with its ${setup.warmupYears} warm-up years before it, must lie inside the Run screen's period, ${run.start} to ${run.end}: change it or the warm-up, or the run period on the Run screen.`
    );
  return issues;
}

/** What must change in the criteria before block 1 can start. */
export function criteriaIssues(setup: CalibrationSetup): string[] {
  const issues: string[] = [];
  const used = (role: "rc" | "fit" | "bfi") => setup.stations.filter((s) => s[role]);
  if (setup.stations.length > 0) {
    if (used("rc").length === 0) issues.push("Tick a station for the water volume (RC).");
    if (setup.criteria.fit && used("fit").length === 0)
      issues.push("Tick a station for the fit (NSE, KGE), or turn the fit off.");
    if (setup.criteria.bfi && used("bfi").length === 0)
      issues.push("Tick a station for the baseflow (BFI), or turn the baseflow off.");
    const uncovered = setup.stations.filter(
      (s) => (s.rc || (s.fit && setup.criteria.fit) || (s.bfi && setup.criteria.bfi)) && !coversWindow(s, setup)
    );
    for (const s of uncovered) issues.push(`Station ${s.code} has no observed days in the period compared.`);
  }
  if (setup.criteria.et) {
    if (!setup.et) issues.push("Import the observed ET on Home, or turn ET off.");
    else if (!etCoversWindow(setup.et, setup))
      issues.push("The observed ET has no months in the period compared: change the period or turn ET off.");
  }
  return issues;
}

// The Eckhardt filter tells baseflow by how fast the flow changes; in a large
// catchment, channel routing smooths the runoff of its far parts, so part of
// it reads as baseflow and the observed BFI comes out too high.
export const BFI_MAX_AREA_KM2 = 5000;

/** Worth a look in the criteria, but nothing to change before block 1 (shown with the issues). */
export function criteriaWarnings(setup: CalibrationSetup): string[] {
  if (!setup.criteria.bfi) return [];
  const warnings: string[] = [];
  for (const s of setup.stations.filter((x) => x.bfi)) {
    const area = s.areaKm2 ?? s.catchmentKm2;
    if (area > BFI_MAX_AREA_KM2)
      warnings.push(
        `Station ${s.code} drains ${formatNumber(area, 0)} km²: the baseflow index is recommended for catchments under ${formatNumber(BFI_MAX_AREA_KM2, 0)} km².`
      );
    if (s.aquifers === 0)
      warnings.push(
        `Station ${s.code}: no aquifer drains to ${s.channelName}, so its simulated baseflow index has no groundwater flow to compare.`
      );
  }
  return warnings;
}

/** What must change before the sensitivity analysis of a scale can start. */
export function parameterIssues(setup: CalibrationSetup, scale: CalibrationScale): string[] {
  const active = activeParameters(setup, scale);
  const issues: string[] = [];
  if (active.length === 0) issues.push("Switch on at least one parameter.");
  for (const p of active) {
    if (!(p.min < p.max)) issues.push(`${p.key}: the range must go from a smaller to a larger value.`);
  }
  return issues;
}

/** An absolute value outside the legal range of cal_parms.cal (SWAT+ keeps the value inside it). */
export function outsideLegalRange(p: SetupParameter): boolean {
  return p.change === "absval" && (p.min < p.absMin || p.max > p.absMax);
}

// ---- the calls ----

const MOCK = import.meta.env.VITE_USE_MOCK === "1";
const SETUP_PATH = "/api/calibration/setup";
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

const getJson = async <T>(path: string) =>
  answer<T>(await fetch(path, { headers: { accept: "application/json" } }), path);

const CATALOG = catalogData as CatalogParameter[];

function fromCatalog(
  name: string,
  change: ChangeType,
  min: number,
  max: number,
  key: string = name
): SetupParameter {
  const row = CATALOG.find((c) => c.name === name);
  return {
    key,
    name,
    objType: row?.objType ?? "hru",
    change,
    min,
    max,
    absMin: row?.absMin ?? min,
    absMax: row?.absMax ?? max,
    units: row?.units ?? null,
    active: true,
    origin: "standard",
  };
}

// The standard set (HMSCal): 14 parameters from the annual scale on, 4
// routing parameters added at the daily scale.
const STANDARD_ANNUAL: SetupParameter[] = [
  fromCatalog("cn2", "pctchg", -25, 25),
  fromCatalog("awc", "pctchg", -25, 25),
  fromCatalog("esco", "absval", 0.01, 1),
  fromCatalog("epco", "absval", 0.01, 1),
  fromCatalog("perco", "absval", 0.01, 1),
  fromCatalog("canmx", "absval", 0, 10),
  fromCatalog("latq_co", "absval", 0.01, 1),
  fromCatalog("petco", "absval", 0.8, 1.2),
  fromCatalog("revap_co", "absval", 0.02, 0.2),
  fromCatalog("cn3_swf", "absval", 0, 1),
  fromCatalog("flo_min", "absval", 0, 3),
  fromCatalog("bf_max", "absval", 0.1, 1.5),
  fromCatalog("revap_min", "absval", 0, 2),
  fromCatalog("alpha", "absval", 0.001, 0.3, "alpha_bf"),
];

const STANDARD_DAILY: SetupParameter[] = [
  fromCatalog("surlag", "absval", 1, 24),
  fromCatalog("lat_ttime", "absval", 0.5, 180, "lattime"),
  fromCatalog("chn", "absval", 0.02, 0.07),
  fromCatalog("ovn", "pctchg", -50, 50),
];

// The Robit example's one station, at its outlet: its observed flow and BFI.
const ROBIT_STATIONS: SetupStation[] = [
  {
    code: "syntheticDailyFlow",
    name: "syntheticDailyFlow",
    channelId: 63,
    channelName: "cha63",
    position: "outlet" as ChannelPosition,
    areaKm2: null,
    firstDate: "1993-01-01",
    lastDate: "1997-12-31",
    subbasinOutlet: true,
    catchmentKm2: 16.8,
    aquifers: 9,
    observedBfi: 0.281,
    rc: true,
    fit: true,
    bfi: true,
  },
];

function standardSetup(): CalibrationSetup {
  return {
    stations: ROBIT_STATIONS.map((s) => ({ ...s })),
    criteria: { fit: true, bfi: true, et: false },
    // the mock Home holds MODIS ET from 2001: outside Robit's 1993-1997 window
    et: { file: "et_monthly_lsu.csv", source: "modis", lsus: MOCK_ET_IMPORT.lsus, firstDate: "2001-01-01", lastDate: "2012-12-31" },
    window: { start: "1993-01-01", end: "1997-12-31" },
    printed: { start: "1993-01-01", end: "2013-12-31" },
    warmupYears: 3,
    run: { start: "1990-01-01", end: "2013-12-31" },
    scales: {
      annual: { own: STANDARD_ANNUAL.map((p) => ({ ...p })), dropped: [] },
      monthly: { own: [], dropped: [] },
      daily: { own: STANDARD_DAILY.map((p) => ({ ...p })), dropped: [] },
    },
  };
}

let mockSetup: CalibrationSetup = standardSetup();
// ?example=new (a new calibration) or ?example=progress in the address
// starts the mock setup again, as the mock calibration does.
let mockExample = "progress";

/** The calibration's setup, or the standard one while none was saved. */
export async function getCalibrationSetup(): Promise<CalibrationSetup> {
  if (!MOCK) return getJson<CalibrationSetup>(SETUP_PATH);
  await sleep(200);
  const asked = new URLSearchParams(window.location.search).get("example");
  if ((asked === "new" || asked === "progress") && asked !== mockExample) {
    mockExample = asked;
    mockSetup = standardSetup();
  }
  return mockSetup;
}

export async function saveCalibrationSetup(setup: CalibrationSetup): Promise<CalibrationSetup> {
  if (!MOCK) {
    const res = await fetch(SETUP_PATH, {
      method: "POST",
      headers: { "content-type": "application/json", accept: "application/json" },
      body: JSON.stringify(setup),
    });
    return answer<CalibrationSetup>(res, SETUP_PATH);
  }
  mockSetup = setup;
  return mockSetup;
}

/** The parameters SWAT+ can calibrate in this project (its cal_parms.cal). */
export async function getParameterCatalog(): Promise<CatalogParameter[]> {
  if (!MOCK) return getJson<CatalogParameter[]>("/api/calibration/parameters");
  await sleep(200);
  return CATALOG;
}
