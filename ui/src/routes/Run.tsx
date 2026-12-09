import { useEffect, useMemo, useRef, useState } from "react";
import StopButton from "@/components/StopButton";
import { Link } from "react-router-dom";
import {
  CalendarDays,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  FileCode2,
  FileText,
  Loader2,
  Play,
  SlidersHorizontal,
  Square,
  SquareTerminal,
  TriangleAlert,
  XCircle,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import PageHeader from "@/components/PageHeader";
import ModelOptionsCard, {
  optionIssues,
  precipitationAtOtherSteps,
  RequirementsDialog,
  switchValues,
  TIME_STEPS,
  type Requirement,
} from "@/components/ModelOptionsCard";
import NumberField from "@/components/NumberField";
import KeepCell, { KEEP_ALL, formatBytes, keptBytes } from "@/components/KeepPicker";
import { useProject } from "@/lib/project";
import { getRunSetup, getRunStatus, pickExecutable, saveRunDraft, startRun, stopRun } from "@/lib/client";
import type {
  KeepChoice,
  PrintObject,
  PrintOptions,
  RunDraft,
  RunSetup,
  RunStatus,
} from "@/lib/types";
import { cn } from "@/lib/utils";

// The Run tab: four white boxes on the gray page, each an icon, a title (its
// explanation on hover), one line of what it holds and "Details >". The
// simulation period first, as a bar of the warm-up and the printed years;
// then the SWAT+ program, what SWAT+ prints (the print.prt table, as the
// SWAT+ Editor offers it, opens under it) and the model options (they open
// under their line). One button runs SWAT+, with its state under it; the
// run's progress shows above the boxes.

type Step = "daily" | "monthly" | "yearly" | "avann";
const STEPS: { key: Step; label: string }[] = [
  { key: "daily", label: "Daily" },
  { key: "monthly", label: "Monthly" },
  { key: "yearly", label: "Yearly" },
  { key: "avann", label: "Avg. annual" },
];

// print.prt object rows, grouped as the SWAT+ Editor lists them.
const GROUPS: { label: string; match: (name: string) => boolean }[] = [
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

const SUFFIX: Record<string, string> = {
  wb: "water balance",
  nb: "nutrient balance",
  ls: "losses",
  pw: "plant and weather",
  aqu: "aquifers",
  res: "reservoirs",
  cha: "channels",
  sd_cha: "SWAT-DEG channels",
  psc: "point sources",
};
const NAMED: Record<string, string> = {
  channel: "channels (cha)",
  channel_sd: "SWAT-DEG channels (channel_sd, channel_sdmorph)",
  aquifer: "aquifers",
  reservoir: "reservoirs",
  recall: "point sources and inlets",
  hyd: "hydrographs of the objects",
  ru: "routing units",
  water_allo: "water allocation",
  pest: "pesticides",
};

function describe(name: string): string {
  if (NAMED[name]) return NAMED[name];
  const suffix = name.replace(/^(basin|region|lsunit|hru-lte|hru)_/, "");
  return SUFFIX[suffix] ?? "";
}

// What SWAT+ai reads from a run: gauge fits, balances, the Editor-check
// rules, ET by landscape unit, LAI curves, crop and management logs.
const SWATAI_READS: Record<string, Step[]> = {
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

const OPTIONS: { key: keyof PrintOptions; label: string; field: string }[] = [
  { key: "csvout", label: "CSV copies of the output files", field: "csvout" },
  { key: "cropYld", label: "Crop yields", field: "crop_yld" },
  { key: "mgtout", label: "Management operations log", field: "mgtout" },
  { key: "hydcon", label: "Hydrograph connections", field: "hydcon" },
  { key: "fdcout", label: "Flow duration curves", field: "fdcout" },
];

// The draft's rows over the project's print.prt rows (a row the project no longer has is left out).
function withDraft(rows: PrintObject[], draft: PrintObject[] | undefined): PrintObject[] {
  if (!draft) return rows;
  const kept = new Map(draft.map((r) => [r.name, r]));
  return rows.map((r) => kept.get(r.name) ?? r);
}

// How long the screen waits after a change before keeping it.
const DRAFT_DELAY_MS = 400;
// The runs of a calibration block by default, for the size of what a block keeps.
const BLOCK_RUNS = 250;

// Whether the print.prt table and the model options are open, remembered in this browser.
const OUTPUTS_KEY = "swatplusai.section.run-outputs.open";
const OPTIONS_KEY = "swatplusai.section.run-options.open";

function useOpenPart(key: string): [boolean, (open: boolean) => void] {
  const [open, setOpen] = useState(() => {
    try {
      return window.localStorage.getItem(key) === "1";
    } catch {
      return false;
    }
  });
  const set = (next: boolean) => {
    try {
      window.localStorage.setItem(key, next ? "1" : "0");
    } catch {
      // The part just starts closed again next time.
    }
    setOpen(next);
  };
  return [open, set];
}

// The options named in the line of Model options, with every switch that is on.
const SUMMARY_OPTIONS = ["gampt", "pet", "rte_cha"];

const PERIOD_HINT =
  "The years SWAT+ simulates (time.sim). The warm-up years are simulated but not printed: they let the model settle (print.prt nyskip). The time step is how often SWAT+ computes within a day.";
const PROGRAM_HINT =
  "The SWAT+ executable that runs the model. Browse to the one you use; the dialog opens in the SWAT+ Editor's executables when it is installed.";
const OUTPUTS_HINT =
  "SWAT+ only writes the results you ask for (print.prt). The recommended choice covers what the Evaluation screen, the balances and the plots of this app need.";
const OPTIONS_HINT =
  "The SWAT+ switches of codes.bsn and file.cio, written when SWAT+ runs. Hover a name for what it does. The files as they were first are kept in swatplusai/runs/simulation/original; the calibration and the sensitivity analysis run with the options as they are in the project.";

function stepText(step: number): string {
  if (step <= 1) return "daily time step";
  const known: Record<number, string> = {
    24: "hourly time step",
    48: "30-minute time step",
    96: "15-minute time step",
  };
  return known[step] ?? `${step} steps a day`;
}

const span = (a: number, b: number) => (a === b ? `${a}` : `${a} – ${b}`);
const yearsText = (n: number) => `${n} year${n === 1 ? "" : "s"}`;

function TextButton({ className, ...props }: React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      type="button"
      {...props}
      className={cn(
        "shrink-0 text-[12.5px] font-medium text-primary underline decoration-primary/30 underline-offset-4 transition-colors hover:decoration-primary disabled:pointer-events-none disabled:opacity-50",
        className
      )}
    />
  );
}

// What a part lacks, in an amber box.
function Callout({ children, title }: { children: React.ReactNode; title?: string }) {
  return (
    <div
      title={title}
      className="mt-3 flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[12.5px] text-amber-950 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-100"
    >
      <TriangleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-600 dark:text-amber-400" />
      <span>{children}</span>
    </div>
  );
}

// A small framed label: a name with its value or its count.
function Chip({ children, title }: { children: React.ReactNode; title?: string }) {
  return (
    <span
      title={title}
      className="inline-flex items-center gap-1.5 rounded-md border border-border/80 bg-background px-2 py-1 text-[12px]"
    >
      {children}
    </span>
  );
}

// A small rounded label of a state: green when right, amber when it needs a look.
function StateBadge({
  good,
  children,
  title,
}: {
  good: boolean;
  children: React.ReactNode;
  title?: string;
}) {
  return (
    <span
      title={title}
      className={cn(
        "inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium",
        good
          ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300"
          : "bg-amber-500/15 text-amber-800 dark:text-amber-300"
      )}
    >
      {good ? <Check className="h-3 w-3" /> : <TriangleAlert className="h-3 w-3" />}
      {children}
    </span>
  );
}

// One part of the Run tab: a white box with an icon, a title (its explanation on
// hover) and "Details >" on the right, which opens what is under the part's line
// (the ">" points down while it is open).
function Part({
  icon: Icon,
  title,
  hint,
  open,
  onOpen,
  disabled,
  summary,
  notes,
  children,
}: {
  icon: typeof Play;
  title: string;
  hint: string;
  open: boolean;
  onOpen: (open: boolean) => void;
  disabled?: boolean;
  summary: React.ReactNode;
  notes?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <section className="rounded-xl border border-border/70 bg-card p-5 shadow-card">
      <div className="flex items-center justify-between gap-4">
        <div className="flex min-w-0 items-center gap-2.5" title={hint}>
          <Icon className="h-4 w-4 shrink-0 text-muted-foreground" strokeWidth={1.75} />
          <h2 className="truncate text-[15px] font-semibold tracking-[-0.01em]">{title}</h2>
        </div>
        <Button
          variant="outline"
          size="sm"
          className="h-8 shrink-0 gap-1 px-3 text-[12.5px]"
          onClick={() => onOpen(!open)}
          disabled={disabled}
          aria-expanded={open}
          aria-label={`${title} details`}
        >
          Details
          <ChevronRight className={cn("h-3.5 w-3.5 transition-transform", open && "rotate-90")} />
        </Button>
      </div>
      <div className="mt-3">{summary}</div>
      {notes}
      {open ? <div className="mt-5 border-t pt-5">{children}</div> : null}
    </section>
  );
}

// The simulated years as one bar: the warm-up in gray, the printed years in green.
function PeriodBar({ first, years, warmup }: { first: number; years: number; warmup: number }) {
  const warm = Math.min(warmup, years);
  const printedFrom = first + warm;
  const last = first + years - 1;
  return (
    <>
      <div
        className="mt-4 flex h-2 gap-1.5"
        role="img"
        aria-label={`${warm ? `Warm-up ${span(first, printedFrom - 1)}, ` : ""}outputs ${span(printedFrom, last)}`}
      >
        {warm ? (
          <div
            className="h-full rounded-full bg-muted-foreground/25"
            style={{ width: `${(warm / years) * 100}%` }}
          />
        ) : null}
        <div className="h-full flex-1 rounded-full bg-emerald-600/85 dark:bg-emerald-500/80" />
      </div>
      <div className="mt-2.5 flex flex-wrap gap-x-8 gap-y-1 text-[12px] text-muted-foreground">
        {warm ? (
          <span className="flex items-center gap-1.5" title="Simulated but not printed: the years let the model settle.">
            <span className="h-2 w-2 rounded-full bg-muted-foreground/25" />
            <span>
              Warm-up: <span className="tabular-nums text-foreground">{span(first, printedFrom - 1)}</span>{" "}
              ({yearsText(warm)})
            </span>
          </span>
        ) : null}
        <span className="flex items-center gap-1.5" title="The years SWAT+ prints.">
          <span className="h-2 w-2 rounded-full bg-emerald-600/85 dark:bg-emerald-500/80" />
          <span>
            Outputs: <span className="tabular-nums text-foreground">{span(printedFrom, last)}</span>{" "}
            ({yearsText(years - warm)})
          </span>
        </span>
      </div>
    </>
  );
}

export default function Run() {
  const [setup, setSetup] = useState<RunSetup | null>(null);
  const [outputs, setOutputs] = useState<PrintObject[]>([]);
  const [options, setOptions] = useState<PrintOptions | null>(null);
  const [executable, setExecutable] = useState<string>("");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [warmup, setWarmup] = useState(0);
  const [step, setStep] = useState(0);
  const [modelValues, setModelValues] = useState<Record<string, string>>({});
  const [stepNotice, setStepNotice] = useState<{ title: string; intro: string; items: Requirement[] } | null>(null);
  const { project } = useProject();
  const [status, setStatus] = useState<RunStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [unfolded, setUnfolded] = useState<Record<string, boolean>>({});
  const [outputsOpen, setOutputsOpen] = useOpenPart(OUTPUTS_KEY);
  const [optionsOpen, setOptionsOpen] = useOpenPart(OPTIONS_KEY);
  const [editingPeriod, setEditingPeriod] = useState(false);
  const [programOpen, setProgramOpen] = useState(false);
  const poll = useRef<number | null>(null);
  // The screen is kept as it changes (a draft in the project's settings), so leaving
  // the tab loses nothing; the project's files change only when SWAT+ runs.
  const lastKept = useRef<string | null>(null);
  const pendingDraft = useRef<(RunDraft & { executable: string | null }) | null>(null);

  useEffect(() => {
    getRunSetup().then(
      (s) => {
        const d = s.draft ?? null;
        const known = new Set(s.modelOptions.map((o) => o.key));
        setSetup(s);
        setOutputs(withDraft(s.outputs, d?.outputs));
        setOptions(d?.options ?? s.options);
        setExecutable(s.executable ?? "");
        setStart(d?.start ?? s.start);
        setEnd(d?.end ?? s.end);
        setWarmup(d?.warmupYears ?? s.warmupYears);
        setStep(d?.step ?? s.step);
        setModelValues({
          ...Object.fromEntries(s.modelOptions.map((o) => [o.key, o.value])),
          ...Object.fromEntries(Object.entries(d?.modelOptions ?? {}).filter(([k]) => known.has(k))),
        });
      },
      (err: unknown) => setError(err instanceof Error ? err.message : String(err))
    );
    getRunStatus().then(setStatus, () => undefined);
  }, []);

  useEffect(() => {
    if (!setup || !options) return;
    const draft = {
      executable: executable || null,
      start,
      end,
      warmupYears: warmup,
      step,
      modelOptions: modelValues,
      outputs,
      options,
    };
    const text = JSON.stringify(draft);
    if (lastKept.current === null) {
      lastKept.current = text; // the screen as it was read
      return;
    }
    if (text === lastKept.current) return;
    pendingDraft.current = draft;
    const timer = window.setTimeout(() => {
      pendingDraft.current = null;
      saveRunDraft(draft).then(
        () => {
          lastKept.current = text;
        },
        () => undefined // a half-typed date: kept once it is whole again
      );
    }, DRAFT_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [setup, executable, start, end, warmup, step, modelValues, outputs, options]);

  // A change made just before leaving the tab is kept too.
  useEffect(
    () => () => {
      if (pendingDraft.current) void saveRunDraft(pendingDraft.current).catch(() => undefined);
    },
    []
  );

  const running = status?.state === "running" || status?.state === "reading";
  useEffect(() => {
    if (!running) return;
    poll.current = window.setInterval(() => {
      getRunStatus().then(setStatus, () => undefined);
    }, 1000);
    return () => {
      if (poll.current !== null) window.clearInterval(poll.current);
    };
  }, [running]);

  const toggle = (name: string, step: Step) =>
    setOutputs((rows) => rows.map((r) => (r.name === name ? { ...r, [step]: !r[step] } : r)));

  const setKeep = (name: string, keep: KeepChoice) =>
    setOutputs((rows) => rows.map((r) => (r.name === name ? { ...r, keep } : r)));

  const setColumn = (step: Step, value: boolean, names: string[]) =>
    setOutputs((rows) => rows.map((r) => (names.includes(r.name) ? { ...r, [step]: value } : r)));

  // The recommended outputs: what SWAT+ai reads after Run SWAT+. The runs of a batch keep
  // only the basin's averages of them (the Evaluation's balances, a few kB a run).
  const tickWhatWeRead = () => {
    setOutputs((rows) =>
      rows.map((r) => {
        const steps = SWATAI_READS[r.name];
        if (!steps) return r;
        const keep = r.keep ?? KEEP_ALL;
        return {
          ...r,
          ...Object.fromEntries(steps.map((s) => [s, true])),
          keep: { ...keep, kept: r.name.startsWith("basin_") },
        };
      })
    );
    setOptions((o) => (o ? { ...o, cropYld: true, mgtout: true } : o));
  };

  // SWAT+ai runs only the executable the user browses to here.
  const chooseExecutable = async () => {
    try {
      const path = await pickExecutable();
      if (path) setExecutable(path);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const years = start && end ? Number(end.slice(0, 4)) - Number(start.slice(0, 4)) + 1 : 0;
  const periodProblem = !start || !end
    ? "Give the first and the last day of the run."
    : end < start
      ? "The run ends before it starts."
      : warmup >= years
        ? `${warmup} warm-up year${warmup === 1 ? "" : "s"} leave no year to print.`
        : null;

  const initialValues = useMemo(
    () => Object.fromEntries((setup?.modelOptions ?? []).map((o) => [o.key, o.value])),
    [setup]
  );
  const otherSteps = precipitationAtOtherSteps(setup?.precipitation ?? [], step);
  const optionProblems = [
    ...optionIssues(setup?.modelOptions ?? [], modelValues, step),
    ...(otherSteps.length
      ? [`${otherSteps.length} precipitation file${otherSteps.length === 1 ? " is" : "s are"} not at the chosen time step.`]
      : []),
  ];

  // A sub-daily step needs every measured precipitation file at that step, and
  // Green-Ampt needs a sub-daily step: the choice is not taken until they are.
  const chooseStep = (next: number) => {
    const others = precipitationAtOtherSteps(setup?.precipitation ?? [], next);
    if (others.length) {
      setStepNotice({
        title: "A sub-daily time step needs sub-daily precipitation",
        intro: `SWAT+ reads each precipitation file at the run's time step (tstep ${next} in the file's header). These files are not at that step, so the time step stays as it was:`,
        items: [
          ...others.slice(0, 8).map((f) => ({
            file: f.file,
            text: f.tstep === 0 ? "daily values (tstep 0)" : `tstep ${f.tstep}`,
          })),
          ...(others.length > 8 ? [{ text: `and ${others.length - 8} more` }] : []),
        ],
      });
      return;
    }
    if (next <= 1 && modelValues.gampt === "1") {
      setStepNotice({
        title: "Green-Ampt needs a sub-daily time step",
        intro: "Surface runoff is set to Green-Ampt in Model options, which reads the rainfall of each step of the day. Set it to Curve number first, then choose a daily step.",
        items: [],
      });
      return;
    }
    setStep(next);
  };

  const run = async () => {
    if (!options || !executable || periodProblem || optionProblems.length) return;
    setError(null);
    try {
      setStatus(
        await startRun({
          executable,
          start,
          end,
          warmupYears: warmup,
          step,
          modelOptions: modelValues,
          outputs,
          options,
        })
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const stop = async () => {
    try {
      setStatus(await stopRun());
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const grouped = useMemo(() => {
    const used = new Set<string>();
    const groups = GROUPS.map((g) => {
      const rows = outputs.filter((r) => !used.has(r.name) && g.match(r.name));
      rows.forEach((r) => used.add(r.name));
      return { ...g, rows };
    });
    const other = outputs.filter((r) => !used.has(r.name));
    if (other.length) groups.push({ label: "Other", match: () => false, rows: other });
    return groups.filter((g) => g.rows.length);
  }, [outputs]);

  // How many objects are printed at each step, and what SWAT+ai reads that is not.
  const printed = useMemo(
    () => STEPS.map((s) => ({ ...s, count: outputs.filter((r) => r[s.key]).length })),
    [outputs]
  );
  const missingNames = useMemo(
    () => [
      ...outputs.flatMap((r) =>
        (SWATAI_READS[r.name] ?? [])
          .filter((step) => !r[step])
          .map((step) => `${r.name} ${STEPS.find((s) => s.key === step)?.label.toLowerCase()}`)
      ),
      ...(options && !options.cropYld ? ["crop yields (crop_yld)"] : []),
      ...(options && !options.mgtout ? ["management operations log (mgtout)"] : []),
    ],
    [outputs, options]
  );
  const missing = missingNames.length;
  const heavyDaily = outputs.some((r) => r.daily && /^(hru|lsunit|channel)/.test(r.name));
  const keepOptions = setup?.keepOptions;
  // What each run of a batch keeps, over the printed years, and a block of the standard 250 runs.
  const printedYears = Math.max(0, years - warmup);
  const keptPerRun = keepOptions
    ? outputs.reduce((n, r) => n + keptBytes(r, keepOptions[r.name], printedYears), 0)
    : 0;
  const keptPerBlock = keptPerRun * BLOCK_RUNS;

  const exeName = executable.split(/[\\/]/).pop() ?? executable;
  const exeRevision = /(?:rev|swatplus[-_]?)(\d+(?:\.\d+)+)/i.exec(exeName)?.[1] ?? null;
  const revisionMismatch =
    exeRevision && setup?.projectRevision && !exeRevision.startsWith(setup.projectRevision);

  // The labels of Model options: the main methods, every switch that is on, and how many changed here.
  const modelOptions = setup?.modelOptions ?? [];
  const valueOf = (key: string, fallback: string) => modelValues[key] ?? fallback;
  const optionChips = [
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
  const changedOptions = modelOptions.filter(
    (o) => valueOf(o.key, o.value) !== (initialValues[o.key] ?? o.value)
  ).length;

  const firstYear = start ? Number(start.slice(0, 4)) : null;
  const lastYear = end ? Number(end.slice(0, 4)) : null;
  const wholeYears = start.slice(5) === "01-01" && end.slice(5) === "12-31";
  const keepNote = `Keep: every run of a sensitivity analysis, a calibration or a validation keeps about ${formatBytes(keptPerRun)} of these outputs; a block of ${BLOCK_RUNS} runs about ${formatBytes(keptPerBlock)}.`;
  const revisionMatch =
    exeRevision && setup?.projectRevision && exeRevision.startsWith(setup.projectRevision);
  // What stops the run, if anything (the Run button's state under it).
  const blocker =
    periodProblem ?? optionProblems[0] ?? (!executable ? "Choose a SWAT+ program first." : null);

  return (
    <div className="mx-auto max-w-[1280px]">
      <PageHeader
        overline="Step 2 of 5"
        title="Run SWAT+"
        desc="Runs the model simulation one time."
        actions={
          <div className="flex flex-col items-end gap-2">
            {running ? (
              <StopButton onStop={stop} />
            ) : (
              <Button
                className="gap-1.5"
                onClick={() => void run()}
                disabled={!setup || blocker !== null}
                title={blocker ?? undefined}
              >
                <Play className="h-3.5 w-3.5" />
                Run SWAT+
              </Button>
            )}
            {setup && !running ? (
              <StateBadge good={blocker === null} title={blocker ?? undefined}>
                {blocker === null ? "Ready to run" : !executable ? "No SWAT+ program" : "Not ready"}
              </StateBadge>
            ) : null}
          </div>
        }
      />
      {error ? <p className="mt-3 text-[12.5px] text-destructive">{error}</p> : null}

      <div className="mt-6 space-y-3">
        {status && status.state !== "idle" ? <RunProgress status={status} /> : null}

        <Part
          icon={CalendarDays}
          title="Simulation period"
          hint={PERIOD_HINT}
          open={editingPeriod || periodProblem !== null}
          onOpen={setEditingPeriod}
          disabled={!setup || periodProblem !== null}
          summary={
            setup ? (
              <>
                <div className="flex flex-wrap items-center gap-3">
                  <span className="text-[24px] font-semibold leading-none tracking-[-0.02em] tabular-nums">
                    {firstYear ?? "…"} – {lastYear ?? "…"}
                  </span>
                  <span className="rounded-md bg-muted px-2 py-0.5 text-[11.5px] text-muted-foreground">
                    {!wholeYears && start && end ? `${start} to ${end} · ` : ""}
                    {years > 0 ? `${yearsText(years)} · ` : ""}
                    {stepText(step)}
                  </span>
                </div>
                {periodProblem ? (
                  <p className="mt-3 text-[12.5px] text-destructive">{periodProblem}</p>
                ) : firstYear !== null ? (
                  <PeriodBar first={firstYear} years={years} warmup={warmup} />
                ) : null}
              </>
            ) : (
              <p className="text-[12.5px] text-muted-foreground">Reading the project…</p>
            )
          }
        >
          <div className="grid max-w-[760px] grid-cols-[minmax(0,1fr)_minmax(0,1fr)_100px_minmax(0,0.9fr)] gap-3 text-[12.5px]">
            <label className="space-y-1">
              <span className="text-[11px] text-muted-foreground">First day</span>
              <input
                type="date"
                value={start}
                onChange={(e) => setStart(e.target.value)}
                disabled={running}
                className="h-9 w-full rounded-md border border-input bg-background px-2 font-mono text-[12px]"
              />
            </label>
            <label className="space-y-1">
              <span className="text-[11px] text-muted-foreground">Last day</span>
              <input
                type="date"
                value={end}
                onChange={(e) => setEnd(e.target.value)}
                disabled={running}
                className="h-9 w-full rounded-md border border-input bg-background px-2 font-mono text-[12px]"
              />
            </label>
            <label className="space-y-1">
              <span className="text-[11px] text-muted-foreground">Warm-up years</span>
              <NumberField
                integer
                value={warmup}
                onChange={(v) => setWarmup(Math.max(0, v))}
                disabled={running}
                label="Warm-up years"
                title="Years simulated before SWAT+ prints (print.prt nyskip)"
                className="h-9 w-full text-[12px]"
              />
            </label>
            <label className="space-y-1">
              <span className="text-[11px] text-muted-foreground">Time step</span>
              <select
                value={step <= 1 ? 0 : step}
                onChange={(e) => chooseStep(Number(e.target.value))}
                disabled={running}
                title="time.sim step: the number of steps in a day"
                className="h-9 w-full rounded-md border border-input bg-background px-2 text-[12px]"
              >
                {[...TIME_STEPS, ...(TIME_STEPS.some((t) => t.value === step) || step <= 1 ? [] : [{ value: step, label: `${step} steps a day` }])].map((t) => (
                  <option key={t.value} value={t.value}>
                    {t.label}
                  </option>
                ))}
              </select>
            </label>
          </div>
        </Part>

        <Part
          icon={SquareTerminal}
          title="SWAT+ program"
          hint={PROGRAM_HINT}
          open={programOpen}
          onOpen={setProgramOpen}
          summary={
            <div className="flex items-center gap-3">
              <FileCode2 className="h-5 w-5 shrink-0 text-muted-foreground" strokeWidth={1.5} />
              <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2">
                {executable ? (
                  <span className="truncate font-mono text-[13px] font-medium" title={executable}>
                    {exeName}
                  </span>
                ) : (
                  <span className="text-[13px] text-muted-foreground">
                    {setup ? "No SWAT+ executable chosen yet." : "Reading the project…"}
                  </span>
                )}
                {revisionMatch ? (
                  <StateBadge good>Rev. {exeRevision}, as the project</StateBadge>
                ) : revisionMismatch ? (
                  <StateBadge good={false}>
                    Rev. {exeRevision}; the project was written for rev. {setup?.projectRevision}
                  </StateBadge>
                ) : null}
              </div>
              <Button
                variant="outline"
                size="sm"
                className="h-8 shrink-0 px-3 text-[12.5px]"
                onClick={() => void chooseExecutable()}
                disabled={!setup || running}
              >
                Browse…
              </Button>
            </div>
          }
        >
          <div
            className={cn("text-[12px] text-muted-foreground", executable && "truncate")}
            title={executable || undefined}
          >
            {executable ? (
              <>
                File path: <span className="font-mono">{executable}</span>
              </>
            ) : (
              "Browse to the SWAT+ executable you use; the dialog opens in the SWAT+ Editor's executables when it is installed."
            )}
          </div>
        </Part>

        <Part
          icon={FileText}
          title="Outputs to print"
          hint={OUTPUTS_HINT}
          open={outputsOpen}
          onOpen={setOutputsOpen}
          summary={
            <div className="flex flex-wrap gap-2">
              {printed.map((s) => (
                <Chip key={s.key}>
                  {s.label}
                  <span
                    className={cn(
                      "rounded-full px-1.5 text-[11px] font-medium tabular-nums",
                      s.count ? "bg-primary/10 text-primary" : "bg-muted text-muted-foreground"
                    )}
                  >
                    {s.count}
                  </span>
                </Chip>
              ))}
            </div>
          }
          notes={
            missing ? (
              <Callout
                title={`Not ticked: ${missingNames.join(", ")}. SWAT+ai reads them after a run; without them some checks, balances or plots stay empty.`}
              >
                {missing} recommended {missing === 1 ? "output" : "outputs"} missing.
                <TextButton className="ml-2" onClick={tickWhatWeRead} disabled={running}>
                  Add missing outputs
                </TextButton>
              </Callout>
            ) : null
          }
        >
          <p className="text-[12px] text-muted-foreground">
            Tick a group to print all its objects, or open it to choose them. A dot marks what
            SWAT+ai reads.
            {keepOptions
              ? " Keep: what every run of a sensitivity analysis, a calibration or a validation keeps of a printed output (All unless you choose some)."
              : ""}
          </p>
          {keepOptions && keptPerRun > 0 ? (
            <p className="mt-1 text-[12px] text-muted-foreground">{keepNote}</p>
          ) : null}
          {heavyDaily ? (
            <p className="mt-1 text-[12px] text-muted-foreground">
              Daily outputs of every HRU, landscape unit or channel can take several GB on a large
              basin.
            </p>
          ) : null}
          <table className="mt-3 w-full text-[12.5px]">
            <thead>
              <tr className="border-b text-left text-[10.5px] uppercase tracking-[0.1em] text-muted-foreground">
                <th className="py-2 pr-3 font-medium">Object</th>
                {STEPS.map((s) => (
                  <th key={s.key} className="w-[96px] py-2 text-center font-medium">
                    {s.label}
                  </th>
                ))}
                {keepOptions ? <th className="w-[330px] py-2 pl-3 font-medium">Keep</th> : null}
              </tr>
            </thead>
            {grouped.map((g) => {
              const open = unfolded[g.label] ?? false;
              const names = g.rows.map((r) => r.name);
              return (
                <tbody key={g.label}>
                  <tr className="border-b bg-muted/30">
                    <td className="py-1.5 pr-3">
                      <button
                        type="button"
                        className="flex items-center gap-1 text-[11.5px] font-medium"
                        onClick={() => setUnfolded((u) => ({ ...u, [g.label]: !open }))}
                      >
                        {open ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
                        {g.label}
                        <span className="font-normal text-muted-foreground">· {g.rows.length}</span>
                      </button>
                    </td>
                    {STEPS.map((s) => {
                      const all = g.rows.every((r) => r[s.key]);
                      const some = g.rows.some((r) => r[s.key]);
                      return (
                        <td key={s.key} className="py-1.5 text-center">
                          <input
                            type="checkbox"
                            className="h-3.5 w-3.5 accent-[hsl(var(--primary))]"
                            ref={(el) => {
                              // Part of the group ticked: neither on nor off.
                              if (el) el.indeterminate = some && !all;
                            }}
                            checked={all}
                            onChange={() => setColumn(s.key, !all, names)}
                            disabled={running}
                            aria-label={`${s.label}: every ${g.label} object`}
                          />
                        </td>
                      );
                    })}
                    {keepOptions ? <td /> : null}
                  </tr>
                  {open
                    ? g.rows.map((r) => (
                        <tr key={r.name} className="border-b last:border-0">
                          <td className="py-1.5 pl-5 pr-3">
                            <span className="font-mono text-[12px]">{r.name}</span>
                            {SWATAI_READS[r.name] ? (
                              <span
                                className="ml-1.5 inline-block h-1.5 w-1.5 rounded-full bg-primary align-middle"
                                title={`SWAT+ai reads it (${SWATAI_READS[r.name].join(", ")})`}
                              />
                            ) : null}
                            <span className="ml-2 text-[11.5px] text-muted-foreground">{describe(r.name)}</span>
                          </td>
                          {STEPS.map((s) => (
                            <td key={s.key} className="py-1.5 text-center">
                              <input
                                type="checkbox"
                                className="h-3.5 w-3.5 accent-[hsl(var(--primary))]"
                                checked={r[s.key]}
                                onChange={() => toggle(r.name, s.key)}
                                disabled={running}
                                aria-label={`${r.name} ${s.label}`}
                              />
                            </td>
                          ))}
                          {keepOptions ? (
                            <td className="py-1 pl-3">
                              <KeepCell
                                row={r}
                                options={keepOptions[r.name]}
                                disabled={running}
                                onChange={(keep) => setKeep(r.name, keep)}
                              />
                            </td>
                          ) : null}
                        </tr>
                      ))
                    : null}
                </tbody>
              );
            })}
          </table>

          {options ? (
            <div className="mt-5">
              <div className="mb-2 text-[10.5px] font-medium uppercase tracking-[0.12em] text-muted-foreground">
                Other outputs
              </div>
              <div className="flex flex-wrap gap-x-6 gap-y-2">
                {OPTIONS.map((o) => (
                  <label key={o.key} className="flex cursor-pointer items-center gap-2 text-[12.5px]">
                    <input
                      type="checkbox"
                      className="h-3.5 w-3.5 accent-[hsl(var(--primary))]"
                      checked={options[o.key]}
                      onChange={() => setOptions({ ...options, [o.key]: !options[o.key] })}
                      disabled={running}
                    />
                    {o.label}
                    <span className="font-mono text-[11px] text-muted-foreground">{o.field}</span>
                  </label>
                ))}
              </div>
            </div>
          ) : null}
        </Part>

        <Part
          icon={SlidersHorizontal}
          title="Model options"
          hint={OPTIONS_HINT}
          open={optionsOpen}
          onOpen={setOptionsOpen}
          summary={
            setup ? (
              <div className="flex flex-wrap items-center gap-2">
                {optionChips.map((c) => (
                  <Chip key={c.label}>
                    <span className="text-muted-foreground">{c.label}:</span>
                    {c.value}
                  </Chip>
                ))}
                {changedOptions ? (
                  <span
                    className="ml-1 flex items-center gap-1.5 text-[12px] text-primary"
                    title="Changed here: written to codes.bsn and file.cio when SWAT+ runs"
                  >
                    <span className="h-1.5 w-1.5 rounded-full bg-primary" />
                    {changedOptions} changed
                  </span>
                ) : null}
              </div>
            ) : (
              <span className="text-[12.5px] text-muted-foreground">…</span>
            )
          }
          notes={optionProblems.map((p) => (
            <Callout key={p}>{p}</Callout>
          ))}
        >
          {setup ? (
            <ModelOptionsCard
              options={setup.modelOptions}
              values={modelValues}
              initial={initialValues}
              step={step}
              folder={project?.path ?? null}
              disabled={running}
              onChange={(key, value) => setModelValues((now) => ({ ...now, [key]: value }))}
            />
          ) : null}
        </Part>
      </div>

      {stepNotice ? (
        <RequirementsDialog
          title={stepNotice.title}
          intro={stepNotice.intro}
          items={stepNotice.items}
          folder={project?.path ?? null}
          onClose={() => setStepNotice(null)}
        />
      ) : null}
    </div>
  );
}

function elapsed(status: RunStatus): string {
  if (!status.startedAt) return "";
  const end = status.finishedAt ? Date.parse(status.finishedAt) : Date.now();
  const seconds = Math.max(0, Math.round((end - Date.parse(status.startedAt)) / 1000));
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return m ? `${m} min ${s} s` : `${s} s`;
}

function RunProgress({ status }: { status: RunStatus }) {
  const [showLog, setShowLog] = useState(false);
  const fraction =
    status.state === "done" || status.state === "reading" ? 1 : (status.fraction ?? 0);
  return (
    <section className="space-y-2 rounded-xl border border-border/70 bg-card p-5 shadow-card">
      <div className="flex items-center justify-between gap-3 text-[13px]">
        <div className="flex items-center gap-2 font-medium">
          {status.state === "running" ? (
            <>
              <Loader2 className="h-4 w-4 animate-spin text-primary" />
              Running SWAT+ · year {status.yearIndex} of {status.years}
              {status.year ? ` (${status.year})` : ""}
            </>
          ) : status.state === "reading" ? (
            <>
              <Loader2 className="h-4 w-4 animate-spin text-primary" />
              SWAT+ finished · reading the new outputs
            </>
          ) : status.state === "done" ? (
            <>
              <CheckCircle2 className="h-4 w-4 text-emerald-600" />
              SWAT+ finished in {elapsed(status)}
            </>
          ) : status.state === "stopped" ? (
            <>
              <Square className="h-4 w-4 text-muted-foreground" />
              Stopped after {elapsed(status)}
            </>
          ) : (
            <>
              <XCircle className="h-4 w-4 text-destructive" />
              SWAT+ stopped with an error
            </>
          )}
        </div>
        <div className="flex items-center gap-3">
          {status.state === "running" ? (
            <span className="font-mono text-[12px] tabular-nums text-muted-foreground">{elapsed(status)}</span>
          ) : null}
          {status.state === "done" ? (
            <Button asChild size="sm">
              <Link to="/evaluation/streamflow">Open Evaluation</Link>
            </Button>
          ) : null}
        </div>
      </div>
      <div className="h-1.5 overflow-hidden rounded-full bg-muted">
        <div
          className={cn(
            "h-full rounded-full transition-[width] duration-500",
            status.state === "failed" ? "bg-destructive" : "bg-primary"
          )}
          style={{ width: `${Math.max(2, fraction * 100)}%` }}
        />
      </div>
      {status.error ? <p className="text-[12px] text-destructive">{status.error}</p> : null}
      <button
        type="button"
        onClick={() => setShowLog((v) => !v)}
        className="text-[11.5px] text-muted-foreground underline-offset-2 hover:text-foreground hover:underline"
      >
        {showLog ? "Hide the SWAT+ messages" : "Show the SWAT+ messages"}
      </button>
      {showLog ? (
        <pre className="max-h-40 overflow-auto rounded-md bg-muted px-3 py-2 font-mono text-[11px] leading-relaxed">
          {status.log.join("\n")}
        </pre>
      ) : null}
    </section>
  );
}
