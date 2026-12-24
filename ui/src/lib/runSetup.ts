// The rules of the Run screen, apart from how it looks: the period, what
// stops a run, the outputs SWAT+ Studio reads, the executable's revision and the
// summaries the boxes show. Pure functions, tested on their own
// (runSetup.test.ts); the screen (routes/Run.tsx) only draws them.
import { switchValues } from "@/components/ModelOptionsCard";
import { KEEP_ALL } from "@/components/KeepPicker";
import type { PrintObject, PrintOptions, RunSetup } from "./types";

export type Step = "daily" | "monthly" | "yearly" | "avann";
export const STEPS: { key: Step; label: string }[] = [
  { key: "daily", label: "Daily" },
  { key: "monthly", label: "Monthly" },
  { key: "yearly", label: "Yearly" },
  { key: "avann", label: "Avg. annual" },
];

// print.prt object rows, grouped as the SWAT+ Editor lists them.
export const GROUPS: { label: string; match: (name: string) => boolean }[] = [
  { label: "Basin", match: (n) => n.startsWith("basin_") && !/_(salt|cs)$/.test(n) },
  { label: "Regions", match: (n) => n.startsWith("region_") },
  { label: "Landscape units", match: (n) => n.startsWith("lsunit_") },
  { label: "HRUs", match: (n) => n.startsWith("hru_") && !/_(salt|cs)$/.test(n) },
  { label: "HRU-lte", match: (n) => n.startsWith("hru-lte_") },
  { label: "Channels", match: (n) => n === "channel" || n === "channel_sd" },
  { label: "Aquifers, reservoirs and point sources", match: (n) => ["aquifer", "reservoir", "recall"].includes(n) },
  { label: "Routing", match: (n) => ["hyd", "ru", "water_allo"].includes(n) },
  { label: "Pesticides", match: (n) => n === "pest" },
  { label: "Salts", match: (n) => n.endsWith("_salt") },
  { label: "Constituents", match: (n) => n.endsWith("_cs") },
  { label: "Groundwater flow (gwflow)", match: (n) => n.startsWith("gwflow_") },
];

// What SWAT+ Studio reads from a run: gauge fits, balances, the Editor-check
// rules, ET by landscape unit, LAI curves, crop and management logs.
export const SWATAI_READS: Record<string, Step[]> = {
  channel_sd: ["daily", "monthly", "avann"],
  aquifer: ["daily", "avann"],
  lsunit_wb: ["monthly"],
  hru_wb: ["avann"],
  hru_nb: ["avann"],
  hru_ls: ["avann"],
  hru_pw: ["monthly", "avann"],
  basin_wb: ["avann"],
  basin_nb: ["avann"],
  basin_ls: ["avann"],
  basin_pw: ["avann"],
  basin_aqu: ["avann"],
  basin_res: ["avann"],
  basin_sd_cha: ["avann"],
  basin_psc: ["avann"],
  reservoir: ["avann"],
  recall: ["avann"],
};

// The main methods the Model options box names on its line.
const SUMMARY_OPTIONS = ["gampt", "pet", "rte_cha"];

/** The draft's rows over the project's print.prt rows (a row the project no longer has is left out). */
export function withDraft(rows: PrintObject[], draft: PrintObject[] | undefined): PrintObject[] {
  if (!draft) return rows;
  const kept = new Map(draft.map((r) => [r.name, r]));
  return rows.map((r) => kept.get(r.name) ?? r);
}

/** Calendar years from the first to the last day's year (0 without both). */
export function runYears(start: string, end: string): number {
  return start && end ? Number(end.slice(0, 4)) - Number(start.slice(0, 4)) + 1 : 0;
}

/** What is wrong with the period, or null. */
export function periodProblem(start: string, end: string, warmup: number): string | null {
  if (!start || !end) return "Give the first and the last day of the run.";
  if (end < start) return "The run ends before it starts.";
  if (warmup >= runYears(start, end)) {
    return `${warmup} warm-up year${warmup === 1 ? "" : "s"} leave no year to print.`;
  }
  return null;
}

/** What stops the run, if anything: the period, the model options, then the program. */
export function runBlocker(
  period: string | null,
  optionProblems: string[],
  executable: string
): string | null {
  return period ?? optionProblems[0] ?? (!executable ? "Choose a SWAT+ program first." : null);
}

/** The outputs SWAT+ Studio reads that the run would not print ("channel_sd daily"...). */
export function missingOutputs(outputs: PrintObject[], options: PrintOptions | null): string[] {
  return [
    ...outputs.flatMap((r) =>
      (SWATAI_READS[r.name] ?? [])
        .filter((step) => !r[step])
        .map((step) => `${r.name} ${STEPS.find((s) => s.key === step)?.label.toLowerCase()}`)
    ),
    ...(options && !options.cropYld ? ["crop yields (crop_yld)"] : []),
    ...(options && !options.mgtout ? ["management operations log (mgtout)"] : []),
  ];
}

/**
 * The recommended outputs ticked: what SWAT+ Studio reads after Run SWAT+. The
 * runs of a batch keep only the basin's averages of them (the Evaluation's
 * balances, a few kB a run).
 */
export function withRecommended(rows: PrintObject[]): PrintObject[] {
  return rows.map((r) => {
    const steps = SWATAI_READS[r.name];
    if (!steps) return r;
    const keep = r.keep ?? KEEP_ALL;
    return {
      ...r,
      ...Object.fromEntries(steps.map((s) => [s, true])),
      keep: { ...keep, kept: r.name.startsWith("basin_") },
    };
  });
}

/** How many objects are printed at each step. */
export function printedCounts(outputs: PrintObject[]): (typeof STEPS[number] & { count: number })[] {
  return STEPS.map((s) => ({ ...s, count: outputs.filter((r) => r[s.key]).length }));
}

/** The print.prt rows in the Editor's groups, "Other" last, empty groups left out. */
export function groupOutputs(
  outputs: PrintObject[]
): { label: string; match: (name: string) => boolean; rows: PrintObject[] }[] {
  const used = new Set<string>();
  const groups = GROUPS.map((g) => {
    const rows = outputs.filter((r) => !used.has(r.name) && g.match(r.name));
    rows.forEach((r) => used.add(r.name));
    return { ...g, rows };
  });
  const other = outputs.filter((r) => !used.has(r.name));
  if (other.length) groups.push({ label: "Other", match: () => false, rows: other });
  return groups.filter((g) => g.rows.length);
}

/** The SWAT+ revision in an executable's file name ("rev61.0.2.61" or "swatplus-61.0.2.61"), or null. */
export function executableRevision(path: string): string | null {
  const name = path.split(/[\\/]/).pop() ?? path;
  return /(?:rev|swatplus[-_]?)(\d+(?:\.\d+)+)/i.exec(name)?.[1] ?? null;
}

/** The Model options line: the main methods, then every switch that is on. */
export function optionChips(
  modelOptions: RunSetup["modelOptions"],
  values: Record<string, string>
): { label: string; value: string }[] {
  const valueOf = (key: string, fallback: string) => values[key] ?? fallback;
  return [
    ...SUMMARY_OPTIONS.flatMap((key) => {
      const o = modelOptions.find((m) => m.key === key);
      const value = o?.choices.find((c) => c.value === valueOf(o.key, o.value))?.label;
      return o && value ? [{ label: o.label, value }] : [];
    }),
    ...modelOptions.flatMap((o) => {
      const toggle = switchValues(o);
      return toggle && valueOf(o.key, o.value) === toggle.on ? [{ label: o.label, value: "On" }] : [];
    }),
  ];
}

/** How many model options differ from the values the screen was opened with. */
export function changedOptionCount(
  modelOptions: RunSetup["modelOptions"],
  values: Record<string, string>,
  initial: Record<string, string>
): number {
  return modelOptions.filter((o) => (values[o.key] ?? o.value) !== (initial[o.key] ?? o.value))
    .length;
}
