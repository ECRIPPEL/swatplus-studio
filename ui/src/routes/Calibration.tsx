import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import StopButton from "@/components/StopButton";
import CalibrationFinalCard from "@/components/CalibrationFinalCard";
import { Link } from "react-router-dom";
import { AlertTriangle, ArrowRight, ChevronDown, ChevronRight, Loader2, Lock, Play, RotateCcw, Sliders } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import PageHeader from "@/components/PageHeader";
import { ProgressRing } from "@/components/ProgressRing";
import EndpointPlaceholder from "@/components/EndpointPlaceholder";
import CalibrationRunsPanel from "@/components/CalibrationRunsPanel";
import {
  CriteriaStep,
  DataStep,
  ParametersStep,
  SCALE_TITLE,
  StepBar,
  StepCard,
  WIZARD_STEPS,
  type SetupLocks,
  type StepState,
  type WizardStep,
} from "@/components/CalibrationSetupSteps";
import {
  getCalibration,
  getCalibrationJob,
  newCalibration,
  startCalibrationBlock,
  stopCalibrationBlock,
  resetCalibrationBlock,
} from "@/lib/client";
import {
  activeParameters,
  criteriaIssues,
  criteriaWarnings,
  dataIssues,
  getCalibrationSetup,
  parameterIssues,
  saveCalibrationSetup,
  scaleRows,
  SCALES,
  type CalibrationSetup,
} from "@/lib/calibrationSetup";
import { getCalibrationOptions, type CalibrationOptionsView, type MethodValues } from "@/lib/calibrationOptions";
import type {
  Block,
  BlockParameter,
  BlockStatus,
  CalibrationBlock,
  CalibrationJob,
  CalibrationScale,
  CalibrationStep,
  CalibrationView,
  MorrisGroup,
  SensitivityBlock,
} from "@/lib/types";
import { dataOf, useEndpoint } from "@/lib/useEndpoint";
import { cn, formatNumber } from "@/lib/utils";

// Module 2, as four steps with Back and Next: 1 the observed data (imported
// on Home) and the period compared, 2 the criteria and the station each
// uses, 3 the parameters of each scale, 4 the six blocks (a sensitivity
// analysis and a calibration per scale). A block opens when the one before
// it has finished, and after a calibration only if it accepted parameter
// sets; the open block shows its plan and a Run button, a running one a
// Stop button, a stopped one Resume. A setup step locks once a block has
// run with it; "Set up a new calibration" starts over in a new folder. A
// calibration started from the command line shows its blocks only.

const MOCK = import.meta.env.VITE_USE_MOCK === "1";

const GROUP_ORDER: MorrisGroup[] = [
  "High importance + interaction",
  "High importance",
  "Low importance",
  "Not screened",
];

const GROUP_STYLE: Record<MorrisGroup, { label: string; variant: "warning" | "info" | "muted" | "outline" }> = {
  "High importance + interaction": { label: "high + interaction", variant: "warning" },
  "High importance": { label: "high", variant: "info" },
  "Low importance": { label: "low", variant: "muted" },
  "Not screened": { label: "not screened", variant: "outline" },
};

const SCALE_LABEL: Record<CalibrationScale, string> = {
  annual: "annual water balance",
  monthly: "monthly",
  daily: "daily",
};

const STATUS_STYLE: Record<BlockStatus, { label: string; variant: "success" | "warning" | "destructive" | "muted" }> = {
  finished: { label: "finished", variant: "success" },
  running: { label: "running", variant: "warning" },
  stopped: { label: "stopped", variant: "destructive" },
  waiting: { label: "not run yet", variant: "muted" },
};

// The criteria of a calibration, spelled out where their short names show.
const TERMS = {
  rc: "Runoff coefficient: the share of the rain that becomes streamflow over the whole period (the long-term water volume).",
  bfi: "Baseflow index: the share of the streamflow that comes from groundwater.",
  et: "Evapotranspiration, compared with the observed ET of the subbasins.",
  nse: "Nash-Sutcliffe efficiency of the simulated flow: 1 is a perfect fit.",
  kge: "Kling-Gupta efficiency of the simulated flow: 1 is a perfect fit.",
  eagg: "Aggregate error: the sum of the errors above, the smaller the better. The sensitivity analysis ranks the parameters on it.",
  trajectories: "How many times the Morris method walks through the parameter space; each walk changes one parameter at a time.",
  delta: "The size of each change, as a share of the parameter's range.",
} as const;

/** A short name with its meaning on hover. */
function Term({ title, children }: { title: string; children: ReactNode }) {
  return (
    <abbr title={title} className="cursor-help no-underline decoration-dotted underline-offset-2 hover:underline">
      {children}
    </abbr>
  );
}

/** A small in-page disclosure: a line that opens what is under it. */
function Disclosure({
  title,
  hint,
  defaultOpen = false,
  children,
}: {
  title: string;
  hint?: string;
  defaultOpen?: boolean;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const Chevron = open ? ChevronDown : ChevronRight;
  return (
    <div>
      <button
        type="button"
        onClick={() => setOpen(!open)}
        aria-expanded={open}
        className="flex w-full items-center gap-1.5 text-left text-[12.5px] font-medium text-muted-foreground transition-colors hover:text-foreground"
      >
        <Chevron className="h-3.5 w-3.5 shrink-0" />
        {title}
        {hint ? <span className="truncate font-normal">· {hint}</span> : null}
      </button>
      {open ? <div className="mt-3">{children}</div> : null}
    </div>
  );
}

const RESUME_HINT =
  "No run was saved for a while: run swatplus-ai calibrate with the same YAML to resume where it stopped.";
const OWN_RESUME_HINT = "Stopped. Resume it to go on from the runs already saved.";

const kindLabel = (block: Block) => (block.kind === "sensitivity" ? "Sensitivity analysis" : "Calibration");

function hoursLeft(step: CalibrationStep, workers: number): number | null {
  if (step.meanSeconds === null || step.pending === 0) return null;
  return (Math.ceil(step.pending / workers) * step.meanSeconds) / 3600;
}

function plannedRuns(block: Block): number {
  if (block.kind === "calibration") return block.settings.runs;
  const active = block.parameters.filter((p) => p.active).length;
  return block.settings.trajectories * (active + 1);
}

const pct = (value: number | null) => (value === null ? "–" : `${formatNumber(value * 100, 1)}%`);

/** Seconds between refreshes while a block runs; nothing is asked while none does or the tab is hidden. */
const REFRESH_SECONDS = MOCK ? 3 : 30;

/** A counter that ticks every REFRESH_SECONDS while `active` and the page is visible. */
function useRefresh(active: boolean): [number, Date | null] {
  const [tick, setTick] = useState(0);
  const [at, setAt] = useState<Date | null>(null);
  useEffect(() => {
    if (!active) return;
    const id = window.setInterval(() => {
      if (document.visibilityState === "visible") {
        setTick((t) => t + 1);
        setAt(new Date());
      }
    }, REFRESH_SECONDS * 1000);
    return () => window.clearInterval(id);
  }, [active]);
  return [tick, at];
}

export default function Calibration() {
  const [running, setRunning] = useState(false);
  const [tick, refreshedAt] = useRefresh(running);
  // Bumped after a block is started, to read the calibration again at once.
  const [started, setStarted] = useState(0);
  // The tick reads the same calibration again: its last answer stays meanwhile.
  const state = useEndpoint(getCalibration, `${tick}|${started}`, { keepPrevious: true });
  const view = dataOf(state);
  const setupState = useEndpoint(getCalibrationSetup);
  const options = dataOf(useEndpoint(getCalibrationOptions));
  const job = dataOf(
    useEndpoint(getCalibrationJob, `${tick}|${started}`, { keepPrevious: true })
  );
  useEffect(() => {
    setRunning(Boolean(view?.blocks.some((b) => b.status === "running")));
  }, [view]);

  return (
    <div className="mx-auto max-w-[1280px] space-y-5">
      <PageHeader
        overline="Step 3 of 5"
        title="Calibration"
        desc="Choose the data, the criteria and the parameters, then calibrate one scale at a time: the annual water balance, then monthly and daily streamflow."
        status={
          view ? (
            <div className="flex items-center gap-2">
              <RunBadge blocks={view.blocks} />
              {running ? (
                <span className="text-[11.5px] text-muted-foreground">
                  live · every {REFRESH_SECONDS} s
                  {refreshedAt ? ` · updated ${refreshedAt.toLocaleTimeString()}` : ""}
                </span>
              ) : null}
            </div>
          ) : null
        }
      />
      {view ? (
        setupState.status === "loading" ? (
          <Skeleton className="h-[320px] w-full rounded-xl" />
        ) : (
          <CalibrationBody
            view={view}
            initialSetup={dataOf(setupState)}
            options={options}
            job={job}
            onStarted={() => setStarted((n) => n + 1)}
          />
        )
      ) : state.status === "unavailable" ? (
        <Card className="shadow-card">
          <CardContent className="mx-auto max-w-[580px] px-6 py-12 text-center">
            <div className="mx-auto flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10 text-primary">
              <Sliders className="h-5 w-5" />
            </div>
            <h2 className="mt-4 text-[16px] font-semibold tracking-tight">
              No calibration in this project yet
            </h2>
            <p className="mt-2 text-[13px] leading-relaxed text-muted-foreground">
              For now a calibration is started from the command line, with a short settings file;
              this screen then follows it and shows its results:
            </p>
            <div className="mt-3 inline-block rounded-md bg-muted px-3 py-1.5 font-mono text-[12px]">
              swatplus-ai calibrate my_calibration.yaml
            </div>
            <p className="mt-3 text-[12px] text-muted-foreground">
              The settings file is described in docs/calibration.md of the SWAT+ai repository.
            </p>
          </CardContent>
        </Card>
      ) : (
        <EndpointPlaceholder
          state={state}
          label="Calibration"
          className="h-[320px]"
          skeleton={<Skeleton className="h-[320px] w-full rounded-xl" />}
        />
      )}
    </div>
  );
}

function RunBadge({ blocks }: { blocks: Block[] }) {
  const index = blocks.findIndex((b) => b.status === "running");
  if (index >= 0) {
    return (
      <Badge variant="warning" className="gap-1.5">
        <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-amber-500" />
        running · block {index + 1}
      </Badge>
    );
  }
  const stopped = blocks.findIndex((b) => b.status === "stopped");
  if (stopped >= 0) return <Badge variant="destructive">stopped · block {stopped + 1}</Badge>;
  const done = blocks.every((b) => b.status === "finished");
  const any = blocks.some((b) => b.status !== "waiting");
  return (
    <Badge variant={done ? "success" : "muted"}>{done ? "finished" : any ? "paused between blocks" : "not started"}</Badge>
  );
}

/** The method values a waiting block will run with: the standard ones, or the user's (Settings). */
function methodOf(options: CalibrationOptionsView | null): MethodValues | null {
  if (!options) return null;
  return options.standard ? options.defaults : options.values;
}

/** Why block `index` cannot open yet, or null when it is open (it ran, or it can run now). */
function closedReason(blocks: Block[], index: number): string | null {
  const block = blocks[index];
  if (block.status !== "waiting" || index === 0) return null;
  const before = blocks[index - 1];
  if (before.status !== "finished") return `Opens when block ${index} has finished.`;
  if (before.kind === "calibration" && (before.accepted ?? 0) < 2) {
    return `Block ${index} accepted fewer than two parameter sets, so the next scale has no ranges to start from.`;
  }
  return null;
}

/** Block numbers (1-based) of each scale: [sensitivity analysis, calibration]. */
function blockNumbers(blocks: Block[]): Record<CalibrationScale, [number, number]> {
  const find = (scale: CalibrationScale, kind: Block["kind"]) =>
    blocks.findIndex((b) => b.scale === scale && b.kind === kind) + 1;
  return {
    annual: [find("annual", "sensitivity"), find("annual", "calibration")],
    monthly: [find("monthly", "sensitivity"), find("monthly", "calibration")],
    daily: [find("daily", "sensitivity"), find("daily", "calibration")],
  };
}

/** The calibration block of the scale before `scale`, whose accepted sets narrow its ranges. */
function narrowingBlock(blocks: Block[], scale: CalibrationScale): CalibrationBlock | null {
  const index = SCALES.indexOf(scale);
  if (index === 0) return null;
  const before = SCALES[index - 1];
  return (
    blocks.find((b): b is CalibrationBlock => b.kind === "calibration" && b.scale === before) ?? null
  );
}

function narrowedRange(blocks: Block[], scale: CalibrationScale, key: string): { min: number; max: number } | null {
  const block = narrowingBlock(blocks, scale);
  if (!block || block.status !== "finished") return null;
  const p = block.parameters.find((q) => q.key === key);
  return p && p.newMin !== null && p.newMax !== null ? { min: p.newMin, max: p.newMax } : null;
}

/** The parameters a waiting block will test, from the setup. */
function plannedParameters(setup: CalibrationSetup, scale: CalibrationScale, blocks: Block[]): BlockParameter[] {
  return scaleRows(setup, scale)
    .filter((r) => r.parameter.active)
    .map(({ parameter: p, from }) => {
      const range = from ? narrowedRange(blocks, scale, p.key) : null;
      return {
        key: p.key,
        name: p.name,
        change: p.change,
        min: range?.min ?? p.min,
        max: range?.max ?? p.max,
        active: true,
        rangeFrom: from ? "previous" : "initial",
        muStar: null,
        sigma: null,
        group: null,
        newMin: null,
        newMax: null,
      };
    });
}

/** A waiting block as it will run: the setup's parameters and the method values of Settings. */
function plannedBlock(block: Block, blocks: Block[], setup: CalibrationSetup | null, method: MethodValues | null): Block {
  if (block.status !== "waiting") return block;
  const parameters = setup ? plannedParameters(setup, block.scale, blocks) : block.parameters;
  if (block.kind === "sensitivity") {
    const settings = method ? { trajectories: method.trajectories, delta: method.delta } : block.settings;
    return { ...block, parameters, settings };
  }
  const fit = block.scale === "annual" || !method ? null : method.fit[block.scale];
  const settings = method
    ? {
        runs: method.runs,
        rcPct: method.tolerances.rc,
        bfiPct: method.tolerances.bfi,
        etPct: method.tolerances.et,
        nseMin: fit?.nse ?? null,
        kgeMin: fit?.kge ?? null,
      }
    : block.settings;
  return { ...block, parameters, settings };
}

function useAutosave(setup: CalibrationSetup | null): void {
  // The setup as read or last saved: only a change from it is saved.
  const last = useRef<CalibrationSetup | null>(null);
  useEffect(() => {
    if (!setup) return;
    if (last.current === null) last.current = setup;
    if (setup === last.current) return;
    const id = window.setTimeout(() => {
      last.current = setup;
      void saveCalibrationSetup(setup).catch(() => undefined);
    }, 500);
    return () => window.clearTimeout(id);
  }, [setup]);
}

/** Something to change before a block can run, and the step where it is changed. */
interface Issue {
  text: string;
  step: WizardStep;
}

function CalibrationBody({
  view,
  initialSetup,
  options,
  job,
  onStarted,
}: {
  view: CalibrationView;
  initialSetup: CalibrationSetup | null;
  options: CalibrationOptionsView | null;
  job: CalibrationJob | null;
  onStarted: () => void;
}) {
  const [setup, setSetup] = useState<CalibrationSetup | null>(initialSetup);
  useAutosave(setup);
  // The calibration set up on this screen ("app"), which it can run; one
  // started from the command line is only followed here.
  const own = setup !== null && (MOCK || view.name === "app");
  // The method values of Settings apply to the blocks this screen sets up;
  // a calibration started from the command line runs with its YAML.
  const method = own ? methodOf(options) : null;

  const raw = view.blocks;
  const planned = own ? setup : null;
  const blocks = useMemo(() => raw.map((b) => plannedBlock(b, raw, planned, method)), [raw, planned, method]);
  const numbers = blockNumbers(raw);
  const closed = raw.map((_, i) => closedReason(raw, i));
  const nextIndex = raw.findIndex((b, i) => b.status === "waiting" && closed[i] === null);
  const running = raw.findIndex((b) => b.status === "running");
  const stopped = raw.findIndex((b) => b.status === "stopped");
  const nothingRan = raw.every((b) => b.status === "waiting");

  const lockText = (scale: CalibrationScale) => {
    const sa = raw.find((b) => b.scale === scale && b.kind === "sensitivity");
    if (!sa || sa.status === "waiting") return null;
    const n = raw.indexOf(sa) + 1;
    return sa.status === "running" ? `Block ${n} is running with these choices.` : `Block ${n} ran with these choices.`;
  };
  const locks: SetupLocks = {
    criteria: lockText("annual"),
    annual: lockText("annual"),
    monthly: lockText("monthly"),
    daily: lockText("daily"),
  };

  const params = new URLSearchParams(window.location.search);
  const linked = Number(params.get("block")) - 1;
  const askedStep = WIZARD_STEPS.find((s) => s.id === params.get("step"))?.id;
  const [step, setStep] = useState<WizardStep>(
    askedStep ?? (linked >= 0 || !nothingRan || !own ? "calibrate" : "data")
  );
  const [scale, setScale] = useState<CalibrationScale>(SCALES.find((s) => locks[s] === null) ?? "daily");
  // ?block=N opens block N (1-based); otherwise the running, the stopped, the next one, the first.
  const [selected, setSelected] = useState(
    linked >= 0 && linked < raw.length && closed[linked] === null
      ? linked
      : running >= 0
        ? running
        : stopped >= 0
          ? stopped
          : nextIndex >= 0
            ? nextIndex
            : 0
  );
  const top = useRef<HTMLDivElement>(null);
  const go = (next: WizardStep, nextScale?: CalibrationScale) => {
    setStep(next);
    if (nextScale) setScale(nextScale);
    top.current?.scrollIntoView({ block: "start" });
  };

  const dIssues = setup ? dataIssues(setup) : [];
  const cIssues = setup ? criteriaIssues(setup) : [];
  const cWarnings = setup ? criteriaWarnings(setup) : [];
  const pIssues = Object.fromEntries(
    SCALES.map((s) => [s, setup ? parameterIssues(setup, s) : []])
  ) as Record<CalibrationScale, string[]>;

  /** What must change in the setup before block `index` can run. */
  const issuesOf = (index: number): Issue[] => {
    const b = raw[index];
    if (!setup || b.kind !== "sensitivity") return [];
    const list: Issue[] = [];
    if (index === 0) {
      list.push(...dIssues.map((text) => ({ text, step: "data" as const })));
      list.push(...cIssues.map((text) => ({ text, step: "criteria" as const })));
    }
    list.push(...pIssues[b.scale].map((text) => ({ text: `${SCALE_TITLE[b.scale]}: ${text}`, step: "parameters" as const })));
    return list;
  };

  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState<string | null>(null);
  const run = async (index: number) => {
    setStarting(true);
    setStartError(null);
    try {
      if (setup) await saveCalibrationSetup(setup); // an edit made a moment ago counts
      await startCalibrationBlock(raw[index].id);
      onStarted();
    } catch (err) {
      setStartError(err instanceof Error ? err.message : String(err));
    } finally {
      setStarting(false);
    }
  };
  const stop = async () => {
    setStartError(null);
    try {
      await stopCalibrationBlock();
      onStarted();
    } catch (err) {
      setStartError(err instanceof Error ? err.message : String(err));
    }
  };
  const reset = async (index: number) => {
    setStartError(null);
    await resetCalibrationBlock(raw[index].id);
    onStarted();
  };
  const startOver = async () => {
    await newCalibration();
    setSelected(0);
    setStep("data");
    setScale("annual");
    onStarted();
  };
  // The block that goes on when asked: the next one, or the one stopped here.
  const resumable = own && stopped >= 0 && running < 0 ? stopped : -1;
  const actionable = resumable >= 0 ? resumable : nextIndex;
  const jobRuns = job?.state === "running";

  const block = blocks[selected];
  const calibrate = (
    <div className="space-y-4">
      <StatusLine view={view} blocks={blocks} running={running} stopped={stopped} next={nextIndex} />
      {own ? null : (
        <p className="text-[12px] text-muted-foreground">
          This calibration was started from the command line (swatplus-ai calibrate); the screen
          follows it.
        </p>
      )}
      <Stepper blocks={raw} closed={closed} next={nextIndex} selected={selected} onSelect={setSelected} />
      {block ? (
        <BlockCard
          key={block.id}
          index={selected}
          block={withScreenedParameters(blocks, selected)}
          before={blocks[selected - 1] ?? null}
          screening={lastScreening(blocks, selected)}
          workers={view.workers}
          criteria={planned?.criteria ?? null}
          isNext={selected === nextIndex}
          resumable={selected === resumable}
          issues={own ? issuesOf(selected) : []}
          canStart={own}
          starting={starting}
          error={
            (selected === actionable || selected === running ? startError : null) ??
            (job?.state === "failed" && job.block === block.id ? job.error : null)
          }
          onRun={() => void run(selected)}
          onStop={own && jobRuns && selected === running ? () => void stop() : null}
          onReset={
            own && running < 0 && (block.status === "stopped" || block.status === "finished")
              ? () => reset(selected)
              : null
          }
          blockCount={raw.length}
          onGoStep={own ? go : null}
        />
      ) : null}
      {view.validation ? <ValidationCard view={view} /> : null}
      {/* After the last block; always on the mock data, whose last block never ends. */}
      {own && raw.length && (MOCK || raw[raw.length - 1].status === "finished") ? (
        <CalibrationFinalCard
          finishedAt={`${raw.length}|${job?.state ?? ""}|${job?.block ?? ""}`}
          disabled={running >= 0}
        />
      ) : null}
      {setup !== null && !nothingRan ? (
        <NewCalibration folder={view.folder} disabled={running >= 0} onConfirm={startOver} />
      ) : null}
    </div>
  );

  if (!setup || !own) return calibrate;

  const on = [true, setup.criteria.fit, setup.criteria.bfi, setup.criteria.et];
  const items: Record<WizardStep, StepState> = {
    data: {
      summary: `${setup.stations.length} station${setup.stations.length === 1 ? "" : "s"} · ${setup.window.start.slice(0, 4)}–${setup.window.end.slice(0, 4)}`,
      state: locks.criteria ? "locked" : dIssues.length ? "todo" : "done",
    },
    criteria: {
      summary: ["RC", "fit", "BFI", "ET"].filter((_, i) => on[i]).join(", "),
      state: locks.criteria ? "locked" : cIssues.length ? "todo" : "done",
    },
    parameters: {
      summary: `${SCALES.map((s) => activeParameters(setup, s).length).join(" · ")} parameters`,
      state: SCALES.every((s) => locks[s])
        ? "locked"
        : SCALES.some((s) => !locks[s] && pIssues[s].length)
          ? "todo"
          : "done",
    },
    calibrate: {
      summary:
        running >= 0
          ? `block ${running + 1} running`
          : stopped >= 0
            ? `block ${stopped + 1} stopped`
            : raw.every((b) => b.status === "finished")
              ? "all blocks finished"
              : nextIndex >= 0
                ? `block ${nextIndex + 1} ready to run`
                : "not started",
      state: running >= 0 ? "running" : raw.every((b) => b.status === "finished") ? "done" : "open",
    },
  };

  return (
    <div ref={top} className="scroll-mt-4 space-y-5">
      <StepBar current={step} items={items} onGo={(s) => go(s)} />
      {step === "data" ? (
        <StepCard
          index={1}
          title="Data"
          desc="The observed streamflow imported on Home, and the days the runs are scored on."
          lock={locks.criteria}
          issues={dIssues}
          onBack={null}
          onNext={() => go("criteria")}
          nextLabel="Next: Criteria"
        >
          <DataStep setup={setup} onChange={setSetup} locked={locks.criteria !== null} />
        </StepCard>
      ) : step === "criteria" ? (
        <StepCard
          index={2}
          title="Criteria"
          desc="What the runs are judged on, and at which stations. Hover a criterion for its meaning."
          lock={locks.criteria}
          issues={cIssues}
          warnings={cWarnings}
          onBack={() => go("data")}
          onNext={() => go("parameters")}
          nextLabel="Next: Parameters"
        >
          <CriteriaStep setup={setup} onChange={setSetup} locked={locks.criteria !== null} />
        </StepCard>
      ) : step === "parameters" ? (
        <StepCard
          index={3}
          title="Parameters"
          desc="What the runs change at each scale; the standard set comes ticked. Hover a name for its meaning."
          lock={null}
          issues={[]}
          onBack={() => go("criteria")}
          onNext={() => go("calibrate")}
          nextLabel="Next: Calibrate"
        >
          <ParametersStep
            setup={setup}
            onChange={setSetup}
            locks={locks}
            issues={pIssues}
            narrowed={(s, key) => narrowedRange(raw, s, key)}
            blocks={numbers}
            scale={scale}
            onScale={setScale}
          />
        </StepCard>
      ) : (
        calibrate
      )}
    </div>
  );
}

/** One line on where the calibration stands; it replaces a row of cards. */
function StatusLine({
  view,
  blocks,
  running,
  stopped,
  next,
}: {
  view: CalibrationView;
  blocks: Block[];
  running: number;
  stopped: number;
  next: number;
}) {
  const steps = blocks.flatMap((b) => (b.progress ? [b.progress] : []));
  const finished = blocks.filter((b) => b.status === "finished").length;
  const done = steps.reduce((n, s) => n + s.ok + s.failed + s.timeout, 0);
  const problems = steps.reduce((n, s) => n + s.failed + s.timeout, 0);
  const planned = blocks.reduce((n, b) => n + (b.progress ? b.progress.total : plannedRuns(b)), 0);
  const current = running >= 0 ? blocks[running].progress : null;
  const left = current ? hoursLeft(current, view.workers) : null;
  const parts = [
    view.root ? view.folder : null,
    `${finished} of ${blocks.length} blocks finished`,
    `${done.toLocaleString()} of about ${planned.toLocaleString()} runs${problems ? ` (${problems} failed or timed out)` : ""}`,
    left !== null
      ? `≈ ${formatNumber(left, 1)} h left in block ${running + 1}`
      : stopped >= 0
        ? `block ${stopped + 1} stopped`
        : next >= 0
          ? `next: block ${next + 1}`
          : null,
  ].filter(Boolean);
  return <div className="text-[12.5px] text-muted-foreground">{parts.join(" · ")}</div>;
}

/**
 * A calibration block uses the parameters and ranges of the sensitivity block
 * before it (same scale); only its narrowed ranges are its own. Once the
 * screening ran, a parameter it left out (Morris auto-drop) is off here.
 */
function withScreenedParameters(blocks: Block[], index: number): Block {
  const block = blocks[index];
  const screen = blocks[index - 1];
  if (block.kind !== "calibration" || !screen || screen.kind !== "sensitivity") return block;
  const own = new Map(block.parameters.map((p) => [p.key, p]));
  const parameters = screen.parameters.map((p) => ({
    ...p,
    active: p.active && (screen.status === "waiting" || own.has(p.key)),
    muStar: null,
    sigma: null,
    group: null,
    newMin: own.get(p.key)?.newMin ?? null,
    newMax: own.get(p.key)?.newMax ?? null,
  }));
  return { ...block, parameters };
}

/** Block number (1-based) of the last sensitivity analysis up to `index`, or null. */
function lastScreening(blocks: Block[], index: number): number | null {
  for (let i = index; i >= 0; i--) if (blocks[i].kind === "sensitivity") return i + 1;
  return null;
}

function Stepper({
  blocks,
  closed,
  next,
  selected,
  onSelect,
}: {
  blocks: Block[];
  closed: (string | null)[];
  next: number;
  selected: number;
  onSelect: (index: number) => void;
}) {
  return (
    <div className="grid grid-cols-2 gap-2 md:grid-cols-3 xl:grid-cols-6">
      {blocks.map((b, i) => {
        const locked = closed[i] !== null;
        const ready = i === next;
        const tone =
          b.status === "finished"
            ? "bg-emerald-500"
            : b.status === "running"
              ? "bg-amber-500"
              : b.status === "stopped"
                ? "bg-red-500"
                : ready
                  ? "bg-primary"
                  : "bg-muted-foreground/40";
        return (
          <button
            key={b.id}
            type="button"
            onClick={() => onSelect(i)}
            disabled={locked}
            title={closed[i] ?? undefined}
            className={cn(
              "rounded-lg border px-3 py-2.5 text-left transition-colors",
              locked
                ? "cursor-not-allowed border-dashed bg-muted/20 opacity-60"
                : i === selected
                  ? "border-primary/50 bg-primary/5"
                  : "border-border hover:bg-muted/40",
              ready && i !== selected && "border-primary/40"
            )}
          >
            <div className="flex items-center gap-2 text-[11px] text-muted-foreground">
              {locked ? (
                <Lock className="h-3 w-3" />
              ) : (
                <span className={cn("h-2 w-2 rounded-full", tone, b.status === "running" && "animate-pulse")} />
              )}
              Block {i + 1}
              <span className={cn("ml-auto", ready && "font-medium text-primary")}>
                {locked ? "locked" : ready ? "ready to run" : STATUS_STYLE[b.status].label}
              </span>
            </div>
            <div className="mt-0.5 text-[13px] font-medium leading-tight">{kindLabel(b)}</div>
            <div className="text-[11.5px] text-muted-foreground">{SCALE_LABEL[b.scale]}</div>
          </button>
        );
      })}
    </div>
  );
}

/** "Set up a new calibration", asked twice: the results so far stay in their folder. */
// Reset block N: asks first, since the block's runs (and the later blocks') are deleted.
function ResetBlock({
  index,
  blockCount,
  onReset,
  disabled,
}: {
  index: number;
  blockCount: number;
  onReset: () => Promise<void>;
  disabled: boolean;
}) {
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const after = blockCount - index - 1; // the blocks after this one
  const later =
    after <= 0
      ? ""
      : after === 1
        ? `, and those of block ${blockCount}`
        : after === 2
          ? `, and those of blocks ${index + 2} and ${blockCount}`
          : `, and those of blocks ${index + 2} to ${blockCount}`;
  const kept = index === 0 ? "" : index === 1 ? " Block 1 stays." : ` Blocks 1 to ${index} stay.`;
  const confirm = async () => {
    setBusy(true);
    setError(null);
    try {
      await onReset();
      setAsking(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };
  if (!asking) {
    return (
      <Button
        size="sm"
        variant="outline"
        className="h-8 gap-1.5"
        onClick={() => setAsking(true)}
        disabled={disabled}
        title="Start this block again with the setup and Settings as they are now"
      >
        <RotateCcw className="h-3.5 w-3.5" />
        Reset block {index + 1}
      </Button>
    );
  }
  return (
    <div className="flex max-w-[520px] flex-wrap items-center justify-end gap-2 rounded-md border border-destructive/40 bg-destructive/5 px-2.5 py-1.5 text-[12px]">
      <span>
        Reset block {index + 1}? Its runs so far are deleted{later}; it starts again with the setup and
        Settings as they are now.{kept}
      </span>
      {error ? <span className="text-destructive">{error}</span> : null}
      <Button size="sm" variant="destructive" className="h-7 text-[12px]" onClick={() => void confirm()} disabled={busy}>
        {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}
        Yes, reset
      </Button>
      <Button size="sm" variant="outline" className="h-7 text-[12px]" onClick={() => setAsking(false)} disabled={busy}>
        Cancel
      </Button>
    </div>
  );
}

function NewCalibration({
  folder,
  disabled,
  onConfirm,
}: {
  folder: string;
  disabled: boolean;
  onConfirm: () => Promise<void>;
}) {
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const confirm = async () => {
    setError(null);
    try {
      await onConfirm();
      setAsking(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };
  return (
    <div className="flex flex-wrap items-center gap-2 text-[12px] text-muted-foreground">
      {asking ? (
        <>
          <span>
            Set up a new calibration? The results so far stay in the folder{" "}
            <span className="font-mono">{folder}</span>.
          </span>
          <Button size="sm" className="h-7 text-[12px]" onClick={() => void confirm()}>
            Yes, a new one
          </Button>
          <Button size="sm" variant="outline" className="h-7 text-[12px]" onClick={() => setAsking(false)}>
            Cancel
          </Button>
        </>
      ) : (
        <button
          type="button"
          disabled={disabled}
          title={disabled ? "Stop the block running first" : undefined}
          onClick={() => setAsking(true)}
          className="underline-offset-2 hover:text-foreground hover:underline disabled:opacity-50"
        >
          Set up a new calibration
        </button>
      )}
      {error ? <span className="text-destructive">{error}</span> : null}
    </div>
  );
}

const STEP_NUMBER: Record<WizardStep, number> = { data: 1, criteria: 2, parameters: 3, calibrate: 4 };

function BlockCard({
  index,
  block,
  before,
  screening,
  workers,
  criteria,
  isNext,
  resumable,
  issues,
  canStart,
  starting,
  error,
  onRun,
  onStop,
  onReset,
  blockCount,
  onGoStep,
}: {
  index: number;
  block: Block;
  /** The block before this one, whose ranges this one starts from. */
  before: Block | null;
  /** Block number of the sensitivity analysis whose Morris classes this block uses. */
  screening: number | null;
  workers: number;
  /** The criteria the setup turned on; null shows every limit. */
  criteria: CalibrationSetup["criteria"] | null;
  /** The block that can run now. */
  isNext: boolean;
  /** A block stopped here, which goes on when asked. */
  resumable: boolean;
  /** What must change in the setup before it can run. */
  issues: Issue[];
  /** Whether this screen runs the calibration (it set it up). */
  canStart: boolean;
  starting: boolean;
  /** Why the block did not start, or why it ended. */
  error: string | null;
  onRun: () => void;
  /** Stop the block (null when it is not running here). */
  onStop: (() => void) | null;
  /** Start the block again, deleting its runs and the later blocks' (null: not now). */
  onReset: (() => Promise<void>) | null;
  /** How many blocks the calibration has, for what a reset deletes. */
  blockCount: number;
  /** Open a setup step (null without a setup). */
  onGoStep: ((step: WizardStep, scale?: CalibrationScale) => void) | null;
}) {
  // Ranges come from the block before: as in it (the screening), or narrowed by it (a calibration).
  const reusesClasses = block.kind === "calibration" && before?.kind === "calibration";
  const fromLabel =
    block.kind === "calibration" && !reusesClasses
      ? `as in block ${index}`
      : before === null
        ? "initial"
        : before.status === "finished"
          ? `narrowed in block ${index}`
          : `to be narrowed in block ${index}`;
  const active = block.parameters.filter((p) => p.active).length;
  const status = STATUS_STYLE[block.status];
  const finished = block.status === "finished";
  const parameters = useMemo(
    () =>
      [...block.parameters].sort((a, b) => {
        if (block.kind !== "sensitivity" || block.status === "waiting") return 0;
        return (
          GROUP_ORDER.indexOf(a.group ?? "Not screened") - GROUP_ORDER.indexOf(b.group ?? "Not screened") ||
          (b.muStar ?? -1) - (a.muStar ?? -1)
        );
      }),
    [block]
  );
  const runs = plannedRuns(block);
  const blocked = issues.length > 0;
  const scaleName = SCALE_TITLE[block.scale].toLowerCase();

  return (
    <Card result className={cn("shadow-card", isNext && "border-primary/40")}>
      <CardHeader className="space-y-2 pb-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <CardTitle className="text-[15px] font-semibold">
            Block {index + 1} · {kindLabel(block)} · {SCALE_LABEL[block.scale]}
          </CardTitle>
          {(isNext || resumable) && canStart ? (
            <div className="flex items-center gap-2">
              {onReset ? (
                <ResetBlock index={index} blockCount={blockCount} onReset={onReset} disabled={starting} />
              ) : null}
              <Button size="sm" className="h-8 gap-1.5" onClick={onRun} disabled={blocked || starting}>
                {starting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
                {resumable ? "Resume" : "Run"} block {index + 1}
              </Button>
            </div>
          ) : (
            <div className="flex items-center gap-2">
              <Badge variant={isNext ? "default" : status.variant}>{isNext ? "ready to run" : status.label}</Badge>
              {onStop ? (
                <StopButton size="sm" className="h-8" onStop={onStop} />
              ) : null}
              {onReset ? (
                <ResetBlock index={index} blockCount={blockCount} onReset={onReset} disabled={false} />
              ) : null}
            </div>
          )}
        </div>
        <div className="text-[12.5px] text-muted-foreground">
          {block.status === "stopped" ? (
            <span className="text-red-700 dark:text-red-300">{canStart ? OWN_RESUME_HINT : RESUME_HINT}</span>
          ) : isNext ? (
            <>
              {block.kind === "sensitivity"
                ? `Ranks the ${active} ${scaleName} parameters by importance, in about ${runs.toLocaleString()} runs.`
                : reusesClasses
                  ? `Runs ${runs.toLocaleString()} parameter sets with the classes of block ${screening ?? "–"} and the ranges of block ${index}, and keeps the sets within the limits.`
                  : `Runs ${runs.toLocaleString()} parameter sets of the ${active} parameters of block ${index}, and keeps the sets within the limits.`}
              {canStart ? "" : " It goes on from the command line (swatplus-ai calibrate)."}
            </>
          ) : (
            <span className="flex items-center gap-1.5">
              <Lock className="h-3.5 w-3.5" />
              {block.status === "running" ? "Running" : "Ran"} with {active} parameters, {runs.toLocaleString()} runs.
            </span>
          )}
        </div>
        {isNext && blocked ? (
          <div className="rounded-md border border-amber-500/30 bg-amber-500/5 px-3 py-2 text-[12px] text-amber-800 dark:text-amber-200">
            <div className="flex items-center gap-1.5 font-medium">
              <AlertTriangle className="h-3.5 w-3.5" />
              Before block {index + 1} can run:
            </div>
            <ul className="mt-1 space-y-0.5 pl-5">
              {issues.map((issue) => (
                <li key={issue.text} className="flex flex-wrap items-baseline gap-x-2">
                  <span>{issue.text}</span>
                  {onGoStep ? (
                    <button
                      type="button"
                      onClick={() => onGoStep(issue.step, block.scale)}
                      className="font-medium underline underline-offset-2"
                    >
                      go to step {STEP_NUMBER[issue.step]}
                    </button>
                  ) : null}
                </li>
              ))}
            </ul>
          </div>
        ) : null}
        {error ? <p className="text-[12px] text-destructive">{error}</p> : null}
      </CardHeader>
      <CardContent className="space-y-4">
        {block.progress ? (
          <ProgressRow step={block.progress} workers={workers} running={block.status === "running"} />
        ) : null}
        {block.kind === "calibration" ? <CalibrationSummary block={block} /> : <SensitivitySummary block={block} />}
        <PlanRow block={block} criteria={criteria} waiting={block.status === "waiting" && criteria !== null} />
        {finished ? <CalibrationRunsPanel block={block} /> : null}
        {finished ? (
          <Disclosure
            title={
              block.kind === "sensitivity"
                ? `Parameters ranked by importance (${active})`
                : `Ranges tested and narrowed (${active})`
            }
            defaultOpen={block.kind === "sensitivity"}
          >
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Parameter</TableHead>
                  <TableHead>Change</TableHead>
                  <TableHead>Range tested</TableHead>
                  {block.kind === "sensitivity" ? (
                    <>
                      <TableHead>Morris class</TableHead>
                      <TableHead className="text-right">μ*</TableHead>
                      <TableHead className="text-right">σ</TableHead>
                    </>
                  ) : (
                    <TableHead className="w-[30%]">Narrowed to</TableHead>
                  )}
                </TableRow>
              </TableHeader>
              <TableBody>
                {parameters.map((p) => (
                  <ParameterRow key={p.key} parameter={p} kind={block.kind} fromLabel={fromLabel} />
                ))}
              </TableBody>
            </Table>
          </Disclosure>
        ) : onGoStep ? (
          <button
            type="button"
            onClick={() => onGoStep("parameters", block.scale)}
            className="flex items-center gap-1.5 text-[12.5px] font-medium text-primary underline-offset-2 hover:underline"
          >
            The {active} {scaleName} parameters are in step 3
            <ArrowRight className="h-3.5 w-3.5" />
          </button>
        ) : null}
      </CardContent>
    </Card>
  );
}

/** The method values of a block, read-only: they are set in Settings (advanced options). */
function PlanRow({
  block,
  criteria,
  waiting,
}: {
  block: Block;
  criteria: CalibrationSetup["criteria"] | null;
  waiting: boolean;
}) {
  const settingsLink = waiting ? (
    <Link to="/settings?tab=calibration" className="ml-auto text-primary underline-offset-2 hover:underline">
      change in Settings
    </Link>
  ) : null;
  const value = (text: ReactNode) => <span className="font-mono text-foreground">{text}</span>;
  if (block.kind === "sensitivity") {
    const s = block.settings;
    return (
      <div className="flex flex-wrap items-center gap-x-5 gap-y-1.5 rounded-lg bg-muted/30 px-3 py-2 text-[12px] text-muted-foreground">
        <span>
          <Term title={TERMS.trajectories}>Morris trajectories</Term> {value(s.trajectories)}
        </span>
        <span>
          <Term title={TERMS.delta}>step</Term> {value(s.delta)}
        </span>
        <span>
          ranked on the <Term title={TERMS.eagg}>aggregate error</Term>
        </span>
        {settingsLink}
      </div>
    );
  }
  const s = block.settings;
  const on = (key: "bfi" | "et" | "fit") => criteria === null || criteria[key];
  return (
    <div className="flex flex-wrap items-center gap-x-5 gap-y-1.5 rounded-lg bg-muted/30 px-3 py-2 text-[12px] text-muted-foreground">
      <span>{value(s.runs)} runs</span>
      <span className="font-medium text-foreground">accepted when:</span>
      <span>
        <Term title={TERMS.rc}>RC</Term> error ≤ {value(`${s.rcPct}%`)}
      </span>
      {on("bfi") ? (
        <span>
          <Term title={TERMS.bfi}>BFI</Term> error ≤ {value(`${s.bfiPct}%`)}
        </span>
      ) : null}
      {on("et") ? (
        <span>
          <Term title={TERMS.et}>ET</Term> error ≤ {value(`${s.etPct}%`)}
        </span>
      ) : null}
      {on("fit") && s.nseMin !== null ? (
        <span>
          <Term title={TERMS.nse}>NSE</Term> ≥ {value(formatNumber(s.nseMin, 2))}
        </span>
      ) : null}
      {on("fit") && s.kgeMin !== null ? (
        <span>
          <Term title={TERMS.kge}>KGE</Term> ≥ {value(formatNumber(s.kgeMin, 2))}
        </span>
      ) : null}
      {settingsLink}
    </div>
  );
}

function ProgressRow({ step, workers, running }: { step: CalibrationStep; workers: number; running: boolean }) {
  const share = (n: number) => `${(n / Math.max(step.total, 1)) * 100}%`;
  const left = running ? hoursLeft(step, workers) : null;
  return (
    <div className="flex items-center gap-3 text-[12.5px]">
      <div className="flex h-2 flex-1 overflow-hidden rounded-full bg-muted">
        <div className="bg-emerald-500" style={{ width: share(step.ok) }} />
        <div className="bg-red-500" style={{ width: share(step.failed) }} />
        <div className="bg-amber-500" style={{ width: share(step.timeout) }} />
      </div>
      <span className="shrink-0 text-muted-foreground">
        {step.ok} ok
        {step.failed ? ` · ${step.failed} failed` : ""}
        {step.timeout ? ` · ${step.timeout} timed out` : ""}
        {step.pending ? ` · ${step.pending} pending` : ""}
        {step.meanSeconds !== null ? ` · ${formatNumber(step.meanSeconds / 60, 1)} min per run` : ""}
        {left !== null ? ` · ≈ ${formatNumber(left, 1)} h left` : ""}
      </span>
    </div>
  );
}

function SensitivitySummary({ block }: { block: SensitivityBlock }) {
  if (block.status !== "finished") return null;
  const count = (g: MorrisGroup) => block.parameters.filter((p) => p.active && p.group === g).length;
  return (
    <div className="flex flex-wrap items-center gap-2 text-[12.5px]">
      {GROUP_ORDER.slice(0, 3).map((g) => (
        <Badge key={g} variant={GROUP_STYLE[g].variant}>
          {count(g)} {GROUP_STYLE[g].label}
        </Badge>
      ))}
      <span className="text-muted-foreground">the more a parameter matters, the less its range is narrowed next</span>
    </div>
  );
}

function CalibrationSummary({ block }: { block: CalibrationBlock }) {
  if (block.status !== "finished" || block.accepted === null) return null;
  const share = block.accepted / Math.max(block.settings.runs, 1);
  const best = block.best;
  return (
    <div className="flex flex-wrap items-center gap-6">
      <div className="flex items-center gap-3">
        <div className="relative">
          <ProgressRing value={share * 100} size={60} />
          <div className="absolute inset-0 flex items-center justify-center text-[12px] font-semibold">
            {Math.round(share * 100)}%
          </div>
        </div>
        <div className="text-[12.5px]">
          <div className="font-medium">
            {block.accepted} of {block.settings.runs} accepted
          </div>
          <div className="text-muted-foreground">
            {block.accepted > 0 ? "their ranges start the next block" : "none within the limits: the next scale cannot start"}
          </div>
        </div>
      </div>
      {best ? (
        <div className="text-[12.5px]">
          <div className="mb-0.5 text-[11px] uppercase tracking-wide text-muted-foreground">Best accepted run</div>
          <div className="flex flex-wrap gap-x-4">
            <span><Term title={TERMS.rc}>RC</Term> error {pct(best.eRc)}</span>
            <span><Term title={TERMS.bfi}>BFI</Term> error {pct(best.eBfi)}</span>
            {best.eEt !== null ? <span><Term title={TERMS.et}>ET</Term> error {pct(best.eEt)}</span> : null}
            {best.nse !== null ? <span><Term title={TERMS.nse}>NSE</Term> {formatNumber(best.nse, 2)}</span> : null}
            {best.kge !== null ? <span><Term title={TERMS.kge}>KGE</Term> {formatNumber(best.kge, 2)}</span> : null}
            <span className="font-medium">
              <Term title={TERMS.eagg}>aggregate error</Term> {best.eAgg === null ? "–" : formatNumber(best.eAgg, 3)}
            </span>
          </div>
        </div>
      ) : null}
    </div>
  );
}

function ParameterRow({
  parameter: p,
  kind,
  fromLabel,
}: {
  parameter: BlockParameter;
  kind: Block["kind"];
  fromLabel: string;
}) {
  // A calibration block after its screening shows every range as in that block.
  const origin =
    kind === "calibration" && fromLabel.startsWith("as in")
      ? fromLabel
      : p.rangeFrom === "edited"
        ? "edited"
        : p.rangeFrom === "previous"
          ? fromLabel
          : "initial";
  return (
    <TableRow className={cn(!p.active && "opacity-45")}>
      <TableCell className="font-mono text-[12px]">
        {p.key}
        {p.name !== p.key ? <span className="ml-1.5 text-muted-foreground">({p.name})</span> : null}
      </TableCell>
      <TableCell className="text-[12px] text-muted-foreground">{p.change}</TableCell>
      <TableCell>
        <span className="whitespace-nowrap font-mono text-[12px] tabular-nums">
          {formatNumber(p.min, 3)} to {formatNumber(p.max, 3)}
        </span>
        <span className="ml-2 text-[11px] text-muted-foreground">{origin}</span>
      </TableCell>
      {kind === "sensitivity" ? (
        <>
          <TableCell>
            {p.group ? <Badge variant={GROUP_STYLE[p.group].variant}>{GROUP_STYLE[p.group].label}</Badge> : <span className="text-muted-foreground">–</span>}
          </TableCell>
          <TableCell className="text-right font-mono text-[12px]">{p.muStar === null ? "–" : formatNumber(p.muStar, 3)}</TableCell>
          <TableCell className="text-right font-mono text-[12px]">{p.sigma === null ? "–" : formatNumber(p.sigma, 3)}</TableCell>
        </>
      ) : (
        <TableCell>
          <NarrowedBar parameter={p} />
        </TableCell>
      )}
    </TableRow>
  );
}

function NarrowedBar({ parameter: p }: { parameter: BlockParameter }) {
  if (p.newMin === null || p.newMax === null) {
    return <span className="text-[12px] text-muted-foreground">once the block is scored</span>;
  }
  const span = p.max - p.min || 1;
  const left = ((p.newMin - p.min) / span) * 100;
  const width = ((p.newMax - p.newMin) / span) * 100;
  return (
    <div>
      <div className="relative h-2 rounded-full bg-muted">
        <div className="absolute inset-y-0 rounded-full bg-primary" style={{ left: `${left}%`, width: `${Math.max(width, 1.5)}%` }} />
      </div>
      <div className="mt-1 font-mono text-[11px]">
        {formatNumber(p.newMin, 3)} to {formatNumber(p.newMax, 3)}
      </div>
    </div>
  );
}

function ValidationCard({ view }: { view: CalibrationView }) {
  const v = view.validation!;
  return (
    <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 border px-4 py-3 text-[12.5px]">
      <span className="font-semibold">Validation</span>
      <span className="text-muted-foreground">
        after block {view.blocks.length}, over {v.firstYear + v.warmupYears} to {v.lastYear} ({v.warmupYears} warm-up years before)
      </span>
      <span className="ml-auto">
        {v.status === "finished" && v.accepted !== null && v.runs !== null ? (
          <>
            <span className="font-medium">
              {v.accepted} of {v.runs}
            </span>{" "}
            accepted sets still accepted
          </>
        ) : (
          <span className="text-muted-foreground">
            {v.status === "running" ? "running" : v.status === "stopped" ? RESUME_HINT : "waits for the last block"}
          </span>
        )}
      </span>
    </div>
  );
}
