import { useEffect, useMemo, useRef, useState } from "react";
import StopButton from "@/components/StopButton";
import { Link } from "react-router-dom";
import {
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Loader2,
  Play,
  Square,
  TriangleAlert,
  XCircle,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import PageHeader from "@/components/PageHeader";
import ModelOptionsCard, {
  optionIssues,
  precipitationAtOtherSteps,
  RequirementsDialog,
  TIME_STEPS,
  type Requirement,
} from "@/components/ModelOptionsCard";
import NumberField from "@/components/NumberField";
import KeepCell, {
  DAILY_ALL_WARNING,
  KEEP_ALL,
  formatBytes,
  keepsAllDaily,
  keptBytes,
} from "@/components/KeepPicker";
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

// The Run tab, in the order of work: the SWAT+ program of this computer,
// the period, what SWAT+ prints (a summary and one recommended choice; the
// print.prt table, as the SWAT+ Editor offers it, opens on demand), one
// button and the run's progress.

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
// What a block may keep before the screen warns about the size.
const LARGE_BLOCK_BYTES = 1e9;

// Whether the print.prt table is shown, remembered in this browser.
const DETAIL_KEY = "swatplusai.section.run-outputs.open";

function readDetailOpen(): boolean {
  try {
    return window.localStorage.getItem(DETAIL_KEY) === "1";
  } catch {
    return false;
  }
}

function StepTitle({ n, children }: { n: number; children: React.ReactNode }) {
  return (
    <CardTitle className="flex items-center gap-2 text-[14px] font-semibold">
      <span className="flex h-5 w-5 items-center justify-center rounded-full bg-muted font-mono text-[10.5px] text-muted-foreground">
        {n}
      </span>
      {children}
    </CardTitle>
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
  const [detailOpen, setDetailOpen] = useState(readDetailOpen);
  const toggleDetail = () => {
    try {
      window.localStorage.setItem(DETAIL_KEY, detailOpen ? "0" : "1");
    } catch {
      // The table just starts closed again next time.
    }
    setDetailOpen(!detailOpen);
  };
  const poll = useRef<number | null>(null);
  // The screen is kept as it changes (a draft in the project's settings), so leaving
  // the tab loses nothing; the project's files change only when SWAT+ runs.
  const [draftKept, setDraftKept] = useState(false);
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
        setDraftKept(d !== null);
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
          setDraftKept(true);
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
  const missing = useMemo(() => {
    const steps = outputs.reduce(
      (n, r) => n + (SWATAI_READS[r.name] ?? []).filter((step) => !r[step]).length,
      0
    );
    return steps + (options && !options.cropYld ? 1 : 0) + (options && !options.mgtout ? 1 : 0);
  }, [outputs, options]);
  const heavyDaily = outputs.some((r) => r.daily && /^(hru|lsunit|channel)/.test(r.name));
  const keepOptions = setup?.keepOptions;
  const dailyAll = keepOptions
    ? outputs.filter((r) => keepsAllDaily(r, keepOptions[r.name])).map((r) => r.name)
    : [];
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

  return (
    <div className="mx-auto max-w-[1280px] space-y-6">
      <PageHeader
        overline="Step 2 of 5"
        title="Run SWAT+"
        desc="Runs the model simulation one time."
        actions={
          running ? (
            <StopButton onStop={stop} />
          ) : (
            <Button
              className="gap-1.5"
              onClick={() => void run()}
              disabled={!setup || !executable || periodProblem !== null || optionProblems.length > 0}
              title={
                periodProblem ??
                optionProblems[0] ??
                (!executable ? "Choose a SWAT+ program first." : undefined)
              }
            >
              <Play className="h-3.5 w-3.5" />
              Run SWAT+
            </Button>
          )
        }
      />

      {draftKept ? (
        <p className="-mt-3 text-[12px] text-muted-foreground">
          Your changes are kept as you make them. They are written to the project&apos;s files
          (time.sim, print.prt, codes.bsn) when SWAT+ runs here.
        </p>
      ) : null}
      {error ? <p className="text-[12.5px] text-destructive">{error}</p> : null}
      {status && status.state !== "idle" ? <RunProgress status={status} /> : null}

      <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
        <Card className="min-w-0 shadow-card">
          <CardHeader className="pb-2">
            <StepTitle n={1}>SWAT+ program</StepTitle>
            <div className="text-[11.5px] text-muted-foreground">
              The SWAT+ executable that runs the model. Browse to the one you use; the dialog
              opens in the SWAT+ Editor&apos;s executables when it is installed.
            </div>
          </CardHeader>
          <CardContent className="space-y-2">
            <div className="flex items-center gap-2">
              {executable ? (
                <div className="min-w-0 flex-1">
                  <div className="truncate text-[12.5px] font-medium">{exeName}</div>
                  <div className="truncate font-mono text-[11px] text-muted-foreground" title={executable}>
                    {executable}
                  </div>
                </div>
              ) : (
                <p className="flex-1 text-[12.5px] text-muted-foreground">
                  {setup ? "No SWAT+ executable chosen yet." : "Reading the project…"}
                </p>
              )}
              <Button
                size="sm"
                variant="outline"
                className="h-9 shrink-0"
                onClick={() => void chooseExecutable()}
                disabled={running}
              >
                Browse…
              </Button>
            </div>
            {revisionMismatch ? (
              <div className="flex items-start gap-1.5 text-[12px] text-amber-700 dark:text-amber-300">
                <TriangleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                The project was written for SWAT+ rev. {setup?.projectRevision}; this executable is
                rev. {exeRevision}.
              </div>
            ) : null}
          </CardContent>
        </Card>
        <Card className="min-w-0 shadow-card">
          <CardHeader className="pb-2">
            <StepTitle n={2}>Period</StepTitle>
            <div className="text-[11.5px] text-muted-foreground">
              The warm-up years are simulated but not printed: they let the model settle. The
              time step is how often SWAT+ computes within a day.
            </div>
          </CardHeader>
          <CardContent className="space-y-2 text-[12.5px]">
            {setup ? (
              <>
                <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)_88px_minmax(0,0.9fr)] gap-2">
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
                {periodProblem ? (
                  <div className="text-[12px] text-destructive">{periodProblem}</div>
                ) : (
                  <div className="text-muted-foreground">
                    {years} year{years === 1 ? "" : "s"} simulated
                    {step > 1 ? `, ${step} steps a day` : ", daily"}; outputs printed from{" "}
                    {Number(start.slice(0, 4)) + warmup}.
                  </div>
                )}
              </>
            ) : (
              <div className="text-muted-foreground">…</div>
            )}
          </CardContent>
        </Card>
      </div>

      <Card className="shadow-card">
        <CardHeader className="pb-2">
          <StepTitle n={3}>Model options</StepTitle>
          <div className="text-[11.5px] text-muted-foreground" title="The files as they were first are kept in swatplusai/runs/simulation/original. The calibration and the sensitivity analysis run with the options as they are in the project.">
            Written to codes.bsn and file.cio when SWAT+ runs. Hover a name for what it does.
          </div>
        </CardHeader>
        <CardContent className="space-y-3">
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
          ) : (
            <div className="text-[12.5px] text-muted-foreground">…</div>
          )}
          {optionProblems.length ? (
            <ul className="space-y-0.5 text-[12px] text-amber-700 dark:text-amber-300">
              {optionProblems.map((p) => (
                <li key={p}>{p}</li>
              ))}
            </ul>
          ) : null}
        </CardContent>
      </Card>

      <Card className="shadow-card">
        <CardHeader className="pb-2">
          <StepTitle n={4}>Outputs to print</StepTitle>
          <div className="text-[11.5px] text-muted-foreground">
            SWAT+ only writes the results you ask for. The recommended choice covers what the
            Evaluation screen, the balances and the plots of this app need.
          </div>
        </CardHeader>
        <CardContent>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-3 rounded-lg border border-border/70 bg-muted/30 px-4 py-3">
            {missing === 0 ? (
              <div className="flex min-w-[240px] flex-1 items-center gap-2 text-[12.5px]">
                <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
                Everything SWAT+ai reads will be printed.
              </div>
            ) : (
              <div className="flex min-w-[240px] flex-1 items-start gap-2 text-[12.5px]">
                <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
                <span>
                  {missing} {missing === 1 ? "output" : "outputs"} that SWAT+ai reads{" "}
                  {missing === 1 ? "is" : "are"} not ticked: some checks, balances or plots would
                  stay empty after this run.
                </span>
              </div>
            )}
            <Button
              size="sm"
              variant={missing === 0 ? "outline" : "default"}
              className="shrink-0"
              onClick={tickWhatWeRead}
              disabled={running || missing === 0}
            >
              {missing === 0 ? "Recommended outputs ticked" : "Tick the recommended outputs"}
            </Button>
          </div>

          <div className="mt-3 flex flex-wrap items-center gap-x-5 gap-y-1 text-[12px] text-muted-foreground">
            <span>Objects printed:</span>
            {printed.map((s) => (
              <span key={s.key}>
                {s.label.toLowerCase()}{" "}
                <span className="font-mono tabular-nums text-foreground">{s.count}</span>
              </span>
            ))}
          </div>
          {heavyDaily ? (
            <p className="mt-1.5 text-[11.5px] text-amber-700 dark:text-amber-300">
              Daily outputs of every HRU, landscape unit or channel can take several GB on a large
              basin.
            </p>
          ) : null}
          {keepOptions && keptPerRun > 0 ? (
            <p
              className={cn(
                "mt-1.5 flex items-start gap-1.5 text-[11.5px]",
                keptPerBlock > LARGE_BLOCK_BYTES
                  ? "text-amber-700 dark:text-amber-300"
                  : "text-muted-foreground"
              )}
            >
              {keptPerBlock > LARGE_BLOCK_BYTES ? (
                <TriangleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
              ) : null}
              <span>
                Keep: every run of a sensitivity analysis, a calibration or a validation keeps about{" "}
                {formatBytes(keptPerRun)} of these outputs; a block of {BLOCK_RUNS} runs about{" "}
                {formatBytes(keptPerBlock)}.
                {keptPerBlock > LARGE_BLOCK_BYTES
                  ? " That is a lot of disk: choose fewer variables or objects in the Keep column if you do not need them all."
                  : ""}
              </span>
            </p>
          ) : null}
          {dailyAll.length ? (
            <p className="mt-1.5 flex items-start gap-1.5 text-[11.5px] text-amber-700 dark:text-amber-300">
              <TriangleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
              <span>
                {dailyAll.length} daily {dailyAll.length === 1 ? "output keeps" : "outputs keep"} All (
                {dailyAll.join(", ")}). {DAILY_ALL_WARNING}
              </span>
            </p>
          ) : null}

          <button
            type="button"
            onClick={toggleDetail}
            aria-expanded={detailOpen}
            className="mt-4 flex w-full items-center gap-1.5 border-t pt-3 text-left text-[12.5px] font-medium text-muted-foreground transition-colors hover:text-foreground"
          >
            {detailOpen ? (
              <ChevronDown className="h-3.5 w-3.5" />
            ) : (
              <ChevronRight className="h-3.5 w-3.5" />
            )}
            {detailOpen ? "Hide the full list" : "Choose the outputs one by one"}
            <span className="font-normal">
              · every object of print.prt, as in the SWAT+ Editor
            </span>
          </button>

          {detailOpen ? (
            <>
              <p className="mb-1 mt-3 text-[11.5px] text-muted-foreground">
                Tick a group to print all its objects, or open it to choose them. A dot marks what
                SWAT+ai reads.
                {keepOptions
                  ? " Keep: what every run of a sensitivity analysis, a calibration or a validation keeps of a printed output (All unless you choose some)."
                  : ""}
              </p>
              <table className="w-full text-[12.5px]">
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
                <div className="mt-4 border-t pt-3">
                  <div className="mb-2 text-[11.5px] font-medium">Other outputs</div>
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
            </>
          ) : null}
        </CardContent>
      </Card>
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
    <Card className="shadow-card">
      <CardContent className="space-y-2 p-4">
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
      </CardContent>
    </Card>
  );
}
