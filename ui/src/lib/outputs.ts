// Model outputs the user picks to plot on the Evaluation screen: the
// output files SWAT+ Studio reads by day or month, with their variables and
// objects (GET /api/outputs), and one variable of some objects over time
// (GET /api/outputs/series). The mock (VITE_USE_MOCK=1) draws seasonal
// curves for the Mobile Bay example.

export interface OutputVariable {
  name: string;
  unit: string | null;
}

export interface OutputFile {
  // e.g. "channel_sdmorph_mon"
  name: string;
  // e.g. "Channels (SWAT-DEG) · monthly"
  label: string;
  step: "daily" | "monthly";
  objects: string[];
  variables: OutputVariable[];
}

// One date and the variable's value for each object asked for.
export type OutputRow = { date: string } & Record<string, number | string | null>;

const MOCK = import.meta.env.VITE_USE_MOCK === "1";

async function getJson<T>(path: string): Promise<T> {
  const res = await fetch(path, { headers: { accept: "application/json" } });
  if (!res.ok) {
    const detail = await res
      .json()
      .then((b: { detail?: unknown }) => (typeof b.detail === "string" ? b.detail : null))
      .catch(() => null);
    throw new Error(detail ?? `${path} failed: ${res.status} ${res.statusText}`);
  }
  return (await res.json()) as T;
}

/** The output files of the last run that can be plotted. */
export async function getOutputFiles(): Promise<OutputFile[]> {
  if (MOCK) return mockFiles();
  return getJson<OutputFile[]>("/api/outputs");
}

/** ``variable`` of ``objects`` in ``file``, one row per date. */
export async function getOutputSeries(
  file: string,
  variable: string,
  objects: string[]
): Promise<OutputRow[]> {
  if (MOCK) return mockSeries(file, variable, objects);
  const query = new URLSearchParams({ file, variable, objects: objects.join(",") });
  return getJson<OutputRow[]>(`/api/outputs/series?${query.toString()}`);
}

// --- mock ------------------------------------------------------------------------------

const CHANNELS = [
  "cha033", "cha0019", "cha0124", "cha0847", "cha2170", "cha2306", "cha2312", "cha2412",
  "cha2471", "cha2485", "cha2546", ...Array.from({ length: 40 }, (_, i) => `cha${String(i + 1).padStart(4, "0")}`),
];
const AQUIFERS = Array.from({ length: 30 }, (_, i) => `aqu${String((i + 1) * 10 + 1).padStart(4, "0")}`);
const HRUS = Array.from({ length: 60 }, (_, i) => `hru${String(i + 1).padStart(5, "0")}`);

const VARIABLES: Record<string, OutputVariable[]> = {
  channel_sdmorph: [
    { name: "flo_out", unit: "m^3/s" },
    { name: "flo_in", unit: "m^3/s" },
    { name: "peakr", unit: "m^3/s" },
    { name: "sed_out", unit: "tons" },
    { name: "n_tot", unit: "kg" },
    { name: "p_tot", unit: "kg" },
  ],
  channel_sd: [
    { name: "flo_out", unit: "m^3/s" },
    { name: "sed_out", unit: "tons" },
    { name: "no3_out", unit: "kgN" },
    { name: "solp_out", unit: "kgP" },
    { name: "evap", unit: "m^3" },
    { name: "water_temp", unit: "degc" },
  ],
  aquifer: [
    { name: "flo", unit: "mm" },
    { name: "stor", unit: "mm" },
    { name: "rchrg", unit: "mm" },
    { name: "revap", unit: "mm" },
    { name: "dep_wt", unit: "m" },
  ],
  hru_pw: [
    { name: "lai", unit: "m**2/m**2" },
    { name: "bioms", unit: "kg/ha" },
    { name: "yield", unit: "kg/ha" },
    { name: "strsw", unit: null },
    { name: "tmpav", unit: "degc" },
  ],
};

const KINDS: [string, string, string[]][] = [
  ["channel_sdmorph", "Channels (SWAT-DEG)", CHANNELS],
  ["channel_sd", "Channels (SWAT-DEG), nutrients", CHANNELS],
  ["aquifer", "Aquifers", AQUIFERS],
  ["hru_pw", "HRUs, plants and weather", HRUS],
];

function mockFiles(): OutputFile[] {
  return KINDS.flatMap(([kind, label, objects]) =>
    (["mon", "day"] as const).map((suffix) => ({
      name: `${kind}_${suffix}`,
      label: `${label} · ${suffix === "mon" ? "monthly" : "daily"}`,
      step: suffix === "mon" ? ("monthly" as const) : ("daily" as const),
      objects,
      variables: VARIABLES[kind],
    }))
  );
}

function seed(text: string): number {
  let h = 2166136261;
  for (let i = 0; i < text.length; i++) h = Math.imul(h ^ text.charCodeAt(i), 16777619);
  return ((h >>> 0) % 1000) / 1000;
}

async function mockSeries(file: string, variable: string, objects: string[]): Promise<OutputRow[]> {
  await new Promise((r) => setTimeout(r, 250));
  const daily = file.endsWith("_day");
  const rows: OutputRow[] = [];
  const start = Date.UTC(2020, 0, 1);
  const steps = daily ? 731 : 24;
  // Storm runoff of each object: random events that recede day by day.
  const quick: Record<string, number> = Object.fromEntries(objects.map((n) => [n, 0]));
  for (let i = 0; i < steps; i++) {
    const when = daily ? new Date(start + i * 86400000) : new Date(Date.UTC(2020, i + 1, 0));
    const doy = (when.getUTCMonth() * 30.4 + when.getUTCDate()) / 365;
    const row: OutputRow = { date: when.toISOString().slice(0, 10) };
    for (const name of objects) {
      const s = seed(`${name}:${variable}`);
      const scale = 2 + s * 30;
      const season = 1 + 0.8 * Math.cos(2 * Math.PI * (doy - 0.12 - s * 0.1));
      if (daily) {
        const rain = seed(`${name}:${i}`);
        quick[name] = quick[name] * 0.72 + (rain > 0.93 ? (rain - 0.93) * 60 * season : 0);
      }
      row[name] = Math.round(scale * (season * 0.6 + quick[name]) * 1000) / 1000;
    }
    rows.push(row);
  }
  return rows;
}

/**
 * Save a CSV: the desktop app asks where, in a Windows dialog that opens in
 * the project's swatplus_studio_v1/exports folder, and returns the path written (null
 * when the dialog is closed); in a browser it is downloaded under ``filename``.
 */
export async function saveCsv(filename: string, content: string): Promise<string | null> {
  const bridge = window.pywebview?.api;
  if (bridge?.save_csv) return (await bridge.save_csv(filename, content)) ?? null;
  const url = URL.createObjectURL(new Blob([content], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
  return filename;
}

// Short names of the output files for the CSV file name ("cha" + "mon").
const OUTPUT_CODE: Record<string, string> = {
  channel_sdmorph: "cha",
  channel_sd: "chasd",
  aquifer: "aqu",
  reservoir: "res",
  basin_wb: "bsnwb",
  basin_nb: "bsnnb",
  basin_ls: "bsnls",
  basin_pw: "bsnpw",
  lsunit_wb: "lsuwb",
  lsunit_nb: "lsunb",
  lsunit_ls: "lsuls",
  lsunit_pw: "lsupw",
  hru_wb: "hruwb",
  hru_nb: "hrunb",
  hru_ls: "hruls",
  hru_pw: "hrupw",
};

/** "mobile18_chamon_floout.csv": the project, the output file and the variable. */
export function exportFilename(project: string, file: string, variable: string): string {
  const cut = file.lastIndexOf("_");
  const kind = cut > 0 ? file.slice(0, cut) : file;
  const step = cut > 0 ? file.slice(cut + 1) : "";
  const output = `${OUTPUT_CODE[kind] ?? kind.replace(/_/g, "")}${step}`;
  const name = project.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "") || "project";
  return `${name}_${output}_${variable.replace(/[^A-Za-z0-9]/g, "").toLowerCase()}.csv`;
}

/** One ``Date`` column, then one column per object, in the order given; empty cells for no value. */
export function rowsToCsv(rows: OutputRow[], objects: string[]): string {
  const cell = (v: number | string | null | undefined) =>
    v === null || v === undefined ? "" : String(v);
  const lines = [["Date", ...objects].join(",")];
  for (const row of rows) lines.push([row.date, ...objects.map((o) => cell(row[o]))].join(","));
  return `${lines.join("\n")}\n`;
}
