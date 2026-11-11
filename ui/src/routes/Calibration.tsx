import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, ChevronDown, ChevronRight, Loader2, Lock, Play, Sliders } from "lucide-react";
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
import KpiCard from "@/components/KpiCard";
import { ProgressRing } from "@/components/ProgressRing";
import EndpointPlaceholder from "@/components/EndpointPlaceholder";
import CalibrationRunsPanel from "@/components/CalibrationRunsPanel";
import CalibrationSetupPanel, { SCALE_TITLE, type SetupLocks } from "@/components/CalibrationSetupPanel";
import { getCalibration, startCalibrationBlock } from "@/lib/client";
import {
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
  CalibrationScale,
  CalibrationStep,
  CalibrationView,
  MorrisGroup,
  SensitivityBlock,
} from "@/lib/types";
import { dataOf, useEndpoint } from "@/lib/useEndpoint";
import { cn, formatNumber } from "@/lib/utils";

// Module 2. At the top, the setup of the calibration (what the runs are
// judged on, which parameters they change at each scale), in groups that
// open and fold. Below, the six blocks (a sensitivity analysis and a
// calibration per scale): a block opens when the one before it has
// finished, and after a calibration only if it accepted parameter sets.
// The open block shows its plan and a Run button; a block that ran shows
// its progress and results.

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
  storageKey,
  children,
}: {
  title: string;
  hint?: string;
  defaultOpen?: boolean;
  /** Remember the choice in this browser under this key. */
  storageKey?: string;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(() => {
    if (!storageKey) return defaultOpen;
    try {
      const stored = window.localStorage.getItem(storageKey);
      return stored === null ? defaultOpen : stored === "1";
    } catch {
      return defaultOpen;
    }
  });
  const toggle = () => {
    if (storageKey) {
      try {
        window.localStorage.setItem(storageKey, open ? "0" : "1");
      } catch {
        // It just starts as by default next time.
      }
    }
    setOpen(!open);
  };
  const Chevron = open ? ChevronDown : ChevronRight;
  return (
    <div>
      <button
        type="button"
        onClick={toggle}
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
  const state = useEndpoint(getCalibration, `${tick}|${started}`);
  const view = dataOf(state);
  const setupState = useEndpoint(getCalibrationSetup);
  const options = dataOf(useEndpoint(getCalibrationOptions));
  useEffect(() => {
    setRunning(Boolean(view?.blocks.some((b) => b.status === "running")));
  }, [view]);

  return (
    <div className="mx-auto max-w-[1280px] space-y-6">
      <PageHeader
        overline="Step 3 of 4 · Calibrate"
        title="Calibration"
        desc="Finds parameter values that make the model match the observed data, one scale at a time: the annual water balance first, then monthly and daily streamflow."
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
      <Disclosure
        title="How this works"
        hint="set up, then six blocks over three scales"
        storageKey="swatplusai.section.calibration-how.open"
      >
        <ol className="max-w-3xl list-decimal space-y-1.5 pl-5 text-[12.5px] leading-relaxed text-muted-foreground">
          <li>
            <span className="text-foreground">Set up</span> first: which observed station is used for
            which criterion, the period compared, and the parameters of each scale. The observed
            data themselves are imported on Home.
          </li>
          <li>
            Each scale then has two blocks. The <span className="text-foreground">sensitivity analysis</span>{" "}
            runs the model a few hundred times to see which parameters change the results most; the{" "}
            <span className="text-foreground">calibration</span> runs many parameter sets and accepts
            the ones whose errors stay within the limits (in Settings).
          </li>
          <li>
            A block opens when the one before it has finished, and after a calibration only when it
            accepted at least one set. The ranges of the accepted sets become the starting ranges of
            the next scale, so the search narrows from annual to monthly to daily.
          </li>
          <li>
            At the end, the <span className="text-foreground">validation</span> runs the final
            accepted sets over other years, to see whether they still hold.
          </li>
        </ol>
      </Disclosure>
      {view ? (
        <CalibrationBody
          view={view}
          initialSetup={dataOf(setupState)}
          setupLoading={setupState.status === "loading"}
          options={options}
          onStarted={() => setStarted((n) => n + 1)}
        />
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
              A calibration needs observed streamflow and a short settings file (the parameters to
              test, the gauges, the limits). For now it is started from the command line, and this
              screen follows it while it runs and shows its results:
            </p>
            <div className="mt-3 inline-block rounded-md bg-muted px-3 py-1.5 font-mono text-[12px]">
              swatplus-ai calibrate my_calibration.yaml
            </div>
            <p className="mt-3 text-[12px] text-muted-foreground">
              The settings file is described, with a full example, in docs/calibration.md of the
              SWAT+ai repository.
            </p>
          </CardContent>
        </Card>
      ) : (
        <EndpointPlaceholder
          state={state}
          label="Calibration"
          className="h-[320px]"
          skeleton={
            <div className="space-y-4">
              <Skeleton className="h-[120px] w-full rounded-xl" />
              <div className="grid grid-cols-2 gap-2 md:grid-cols-3 xl:grid-cols-6">
                {Array.from({ length: 6 }).map((_, i) => (
                  <Skeleton key={i} className="h-[72px] w-full rounded-lg" />
                ))}
              </div>
              <Skeleton className="h-[320px] w-full rounded-xl" />
            </div>
          }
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
  if (before.kind === "calibration" && (before.accepted ?? 0) === 0) {
    return `Block ${index} accepted no parameter set, so the next scale has no range to start from.`;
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

function useAutosave(setup: CalibrationSetup | null): "saving" | "saved" | "error" | null {
  const [saved, setSaved] = useState<"saving" | "saved" | "error" | null>(null);
  // The setup as read or last saved: only a change from it is saved.
  const last = useRef<CalibrationSetup | null>(null);
  useEffect(() => {
    if (!setup) return;
    if (last.current === null) last.current = setup;
    if (setup === last.current) return;
    setSaved("saving");
    const id = window.setTimeout(() => {
      last.current = setup;
      saveCalibrationSetup(setup).then(
        () => setSaved("saved"),
        () => setSaved("error")
      );
    }, 500);
    return () => window.clearTimeout(id);
  }, [setup]);
  return saved;
}

function CalibrationBody({
  view,
  initialSetup,
  setupLoading,
  options,
  onStarted,
}: {
  view: CalibrationView;
  initialSetup: CalibrationSetup | null;
  setupLoading: boolean;
  options: CalibrationOptionsView | null;
  onStarted: () => void;
}) {
  const [setup, setSetup] = useState<CalibrationSetup | null>(initialSetup);
  useEffect(() => {
    if (initialSetup) setSetup((now) => now ?? initialSetup);
  }, [initialSetup]);
  const saved = useAutosave(setup);
  // The method values of Settings apply to the blocks this screen sets up;
  // a calibration started from the command line runs with its YAML.
  const method = setup ? methodOf(options) : null;

  const raw = view.blocks;
  const blocks = useMemo(() => raw.map((b) => plannedBlock(b, raw, setup, method)), [raw, setup, method]);
  const numbers = blockNumbers(raw);
  const closed = raw.map((_, i) => closedReason(raw, i));
  const nextIndex = raw.findIndex((b, i) => b.status === "waiting" && closed[i] === null);

  const running = raw.findIndex((b) => b.status === "running");
  const stopped = raw.findIndex((b) => b.status === "stopped");
  const nothingRan = raw.every((b) => b.status === "waiting");
  // ?block=N opens block N (1-based); otherwise the running, the stopped, the next one, the first.
  const linked = Number(new URLSearchParams(window.location.search).get("block")) - 1;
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
  const block = blocks[selected];

  const lockText = (scale: CalibrationScale) => {
    const sa = raw.find((b) => b.scale === scale && b.kind === "sensitivity");
    if (!sa || sa.status === "waiting") return null;
    const n = raw.indexOf(sa) + 1;
    return sa.status === "running"
      ? `Block ${n} is running with these choices.`
      : `Block ${n} ran with these choices.`;
  };
  const locks: SetupLocks = {
    criteria: lockText("annual"),
    annual: lockText("annual"),
    monthly: lockText("monthly"),
    daily: lockText("daily"),
  };

  /** What must change in the setup before block `index` can run. */
  const issuesOf = (index: number): string[] => {
    const b = raw[index];
    if (!setup || b.kind !== "sensitivity") return [];
    return [...(index === 0 ? dataIssues(setup) : []), ...parameterIssues(setup, b.scale)];
  };

  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState<string | null>(null);
  const run = async (index: number) => {
    setStarting(true);
    setStartError(null);
    try {
      await startCalibrationBlock(raw[index].id);
      onStarted();
    } catch (err) {
      setStartError(err instanceof Error ? err.message : String(err));
    } finally {
      setStarting(false);
    }
  };

  const finished = raw.filter((b) => b.status === "finished").length;
  const steps = raw.flatMap((b) => (b.progress ? [b.progress] : []));
  const done = steps.reduce((n, s) => n + s.ok + s.failed + s.timeout, 0);
  const problems = steps.reduce((n, s) => n + s.failed + s.timeout, 0);
  const planned = blocks.reduce((n, b) => n + (b.progress ? b.progress.total : plannedRuns(b)), 0);
  const lastCal = [...raw]
    .reverse()
    .find((b): b is CalibrationBlock => b.kind === "calibration" && b.status === "finished");
  const current = running >= 0 ? raw[running].progress : null;
  const left = current ? hoursLeft(current, view.workers) : null;

  return (
    <>
      {setup ? (
        <div id="calibration-setup" className="scroll-mt-4">
          <CalibrationSetupPanel
            setup={setup}
            onChange={setSetup}
            locks={locks}
            narrowed={(scale, key) => narrowedRange(raw, scale, key)}
            blocks={numbers}
            defaultOpen={nothingRan}
            saved={saved}
          />
        </div>
      ) : setupLoading ? (
        <Skeleton className="h-[120px] w-full rounded-xl" />
      ) : null}

      {steps.length ? (
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          <KpiCard
            label="Blocks finished"
            value={`${finished} of ${raw.length}`}
            sub={
              running >= 0
                ? `now: block ${running + 1}, ${kindLabel(raw[running]).toLowerCase()}`
                : stopped >= 0
                  ? `block ${stopped + 1} stopped`
                  : nextIndex >= 0
                    ? `next: block ${nextIndex + 1}`
                    : "none running"
            }
          />
          <KpiCard
            label="Model runs done"
            value={done.toLocaleString()}
            sub={`of about ${planned.toLocaleString()}${problems ? ` · ${problems} failed or timed out` : ""}`}
          />
          <KpiCard
            label="Accepted sets"
            value={lastCal?.accepted != null ? `${lastCal.accepted} of ${lastCal.settings.runs}` : "–"}
            sub={
              lastCal
                ? `within the limits, in block ${raw.indexOf(lastCal) + 1} (the last calibration finished)`
                : "no calibration finished yet"
            }
          />
          <KpiCard
            label="Time left"
            value={left === null ? "–" : `≈ ${formatNumber(left, 1)} h`}
            sub={
              current
                ? `${current.pending} runs pending in block ${running + 1}`
                : stopped >= 0
                  ? "resume with swatplus-ai calibrate"
                  : "nothing running"
            }
          />
        </div>
      ) : null}

      <div>
        <div className="mb-2 text-[10.5px] font-medium uppercase tracking-[0.14em] text-muted-foreground">
          Calibrate, block by block
        </div>
        <Stepper blocks={raw} closed={closed} next={nextIndex} selected={selected} onSelect={setSelected} />
      </div>

      {block ? (
        <BlockCard
          key={block.id}
          index={selected}
          block={withScreenedParameters(blocks, selected)}
          before={blocks[selected - 1] ?? null}
          screening={lastScreening(blocks, selected)}
          workers={view.workers}
          criteria={setup?.criteria ?? null}
          isNext={selected === nextIndex}
          issues={issuesOf(selected)}
          canStart={MOCK && setup !== null}
          starting={starting}
          startError={selected === nextIndex ? startError : null}
          onRun={() => void run(selected)}
        />
      ) : null}

      {view.validation ? <ValidationCard view={view} /> : null}

      <Disclosure title="Where this calibration runs" hint={view.folder}>
        <dl className="grid max-w-3xl grid-cols-[max-content_1fr] gap-x-6 gap-y-1.5 text-[12.5px]">
          <dt className="text-muted-foreground">Folder</dt>
          <dd className="break-all font-mono text-[12px]">{view.folder}</dd>
          <dt className="text-muted-foreground">Sampling</dt>
          <dd>
            {view.sampling === "lhs" ? "Latin hypercube" : "simple random"}, seed {view.seed}
          </dd>
          <dt className="text-muted-foreground">Runs at a time</dt>
          <dd>{view.workers}</dd>
        </dl>
        <p className="mt-3 text-[12px] text-muted-foreground">
          The method's own options (runs per block, sampling, sensitivity analysis, acceptance
          limits, range narrowing) are in{" "}
          <Link to="/settings?tab=calibration" className="text-primary underline-offset-2 hover:underline">
            Settings, Calibration advanced options
          </Link>
          .
        </p>
      </Disclosure>
    </>
  );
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

function BlockCard({
  index,
  block,
  before,
  screening,
  workers,
  criteria,
  isNext,
  issues,
  canStart,
  starting,
  startError,
  onRun,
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
  /** What must change in the setup before it can run. */
  issues: string[];
  /** Whether this screen can start a block (the mock only, for now). */
  canStart: boolean;
  starting: boolean;
  startError: string | null;
  onRun: () => void;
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
  // A finished sensitivity analysis: its parameter table is the result.
  const tableIsResult = block.kind === "sensitivity" && block.status === "finished";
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

  return (
    <Card className={cn("shadow-card", isNext && "border-primary/40")}>
      <CardHeader className="space-y-2 pb-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <CardTitle className="text-[15px] font-semibold">
            Block {index + 1} · {kindLabel(block)} · {SCALE_LABEL[block.scale]}
          </CardTitle>
          <div className="flex items-center gap-2">
            {isNext ? (
              canStart ? (
                <Button
                  size="sm"
                  className="h-8 gap-1.5"
                  onClick={onRun}
                  disabled={blocked || starting}
                  title={blocked ? "Fix the setup first" : undefined}
                >
                  {starting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
                  Run block {index + 1}
                </Button>
              ) : (
                <Badge variant="default">ready to run</Badge>
              )
            ) : (
              <Badge variant={status.variant}>{status.label}</Badge>
            )}
          </div>
        </div>
        <div className="text-[12px] text-muted-foreground">
          {block.status === "stopped" ? (
            <span className="text-red-700 dark:text-red-300">{RESUME_HINT}</span>
          ) : isNext ? (
            <>
              {block.kind === "sensitivity"
                ? `Screens ${active} parameters (${SCALE_TITLE[block.scale].toLowerCase()}, from the setup above) in about ${runs.toLocaleString()} runs.`
                : reusesClasses
                  ? `Runs ${runs.toLocaleString()} parameter sets with the Morris classes of block ${screening ?? "–"} and the ${active} ranges narrowed in block ${index}.`
                  : `Runs ${runs.toLocaleString()} parameter sets of the same ${active} parameters and ranges as block ${index}, and keeps the sets within the limits.`}
              {canStart ? "" : " Starting it from this screen comes later; for now run swatplus-ai calibrate."}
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
              Before block {index + 1} can run, in{" "}
              <a href="#calibration-setup" className="underline underline-offset-2">
                the setup above
              </a>
              :
            </div>
            <ul className="mt-1 list-disc space-y-0.5 pl-6">
              {issues.map((text) => (
                <li key={text}>{text}</li>
              ))}
            </ul>
          </div>
        ) : null}
        {startError ? <p className="text-[12px] text-destructive">{startError}</p> : null}
      </CardHeader>
      <CardContent className="space-y-4">
        {block.progress ? (
          <ProgressRow step={block.progress} workers={workers} running={block.status === "running"} />
        ) : null}
        {block.kind === "calibration" ? <CalibrationSummary block={block} /> : <SensitivitySummary block={block} />}
        <PlanRow block={block} criteria={criteria} waiting={block.status === "waiting" && criteria !== null} />
        {block.kind === "calibration" && block.status === "finished" ? (
          <CalibrationRunsPanel block={block} />
        ) : null}
        <Disclosure
          title={
            tableIsResult
              ? `Parameters ranked by importance (${active})`
              : `Parameters and ranges (${active})`
          }
          hint={
            block.status === "waiting"
              ? "chosen in the setup above"
              : tableIsResult
                ? "the result of this sensitivity analysis"
                : block.kind === "calibration"
                  ? "what was tested and what the accepted sets narrowed it to"
                  : undefined
          }
          defaultOpen={tableIsResult}
        >
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Parameter</TableHead>
                <TableHead>Change</TableHead>
                <TableHead>Range to test</TableHead>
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
        {block.kind === "sensitivity" && block.status === "finished" ? (
          <CalibrationRunsPanel block={block} />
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
  const item = (node: ReactNode, key: string) => (
    <span key={key} className="whitespace-nowrap">
      {node}
    </span>
  );
  if (block.kind === "sensitivity") {
    const s = block.settings;
    return (
      <div className="flex flex-wrap items-center gap-x-5 gap-y-1.5 rounded-lg bg-muted/30 px-3 py-2 text-[12px] text-muted-foreground">
        {item(<><Term title={TERMS.trajectories}>Morris trajectories</Term> <span className="font-mono text-foreground">{s.trajectories}</span></>, "t")}
        {item(<><Term title={TERMS.delta}>step</Term> <span className="font-mono text-foreground">{s.delta}</span></>, "d")}
        {item(<>parameters ranked on the <Term title={TERMS.eagg}>aggregate error</Term></>, "e")}
        {settingsLink}
      </div>
    );
  }
  const s = block.settings;
  const on = (key: "bfi" | "et" | "fit") => criteria === null || criteria[key];
  const limits = [
    item(<><Term title={TERMS.rc}>water volume (RC)</Term> error ≤ <span className="font-mono text-foreground">{s.rcPct}%</span></>, "rc"),
    on("bfi") ? item(<><Term title={TERMS.bfi}>baseflow (BFI)</Term> error ≤ <span className="font-mono text-foreground">{s.bfiPct}%</span></>, "bfi") : null,
    on("et") ? item(<><Term title={TERMS.et}>ET</Term> error ≤ <span className="font-mono text-foreground">{s.etPct}%</span></>, "et") : null,
    on("fit") && s.nseMin !== null ? item(<><Term title={TERMS.nse}>NSE</Term> ≥ <span className="font-mono text-foreground">{formatNumber(s.nseMin, 2)}</span></>, "nse") : null,
    on("fit") && s.kgeMin !== null ? item(<><Term title={TERMS.kge}>KGE</Term> ≥ <span className="font-mono text-foreground">{formatNumber(s.kgeMin, 2)}</span></>, "kge") : null,
  ];
  return (
    <div className="flex flex-wrap items-center gap-x-5 gap-y-1.5 rounded-lg bg-muted/30 px-3 py-2 text-[12px] text-muted-foreground">
      {item(<><span className="font-mono text-foreground">{s.runs}</span> runs</>, "runs")}
      <span className="font-medium text-foreground">a set is accepted when:</span>
      {limits}
      {block.scale === "annual" ? <span>no NSE / KGE at the annual scale</span> : null}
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
    <div className="flex flex-wrap gap-2 text-[12.5px]">
      {GROUP_ORDER.slice(0, 3).map((g) => (
        <Badge key={g} variant={GROUP_STYLE[g].variant}>
          {count(g)} {GROUP_STYLE[g].label}
        </Badge>
      ))}
      <span className="text-muted-foreground">
        importance of the parameters; the more a parameter matters, the less the next calibration
        narrows its range (Q5-Q95, Q10-Q90, Q25-Q75).
      </span>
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
            {block.accepted > 0
              ? "sets within the limits; their ranges start the next block"
              : "no set within the limits: the next scale cannot start from here"}
          </div>
        </div>
      </div>
      {best ? (
        <div className="text-[12.5px]">
          <div className="mb-0.5 text-[11px] uppercase tracking-wide text-muted-foreground">Best accepted run</div>
          <div className="flex flex-wrap gap-x-4">
            <span><Term title={TERMS.rc}>RC</Term> error {pct(best.eRc)}</span>
            <span><Term title={TERMS.bfi}>BFI</Term> error {pct(best.eBfi)}</span>
            <span><Term title={TERMS.et}>ET</Term> error {pct(best.eEt)}</span>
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
    <Card className="shadow-card">
      <CardHeader className="pb-2">
        <CardTitle className="text-[14px] font-semibold">Validation</CardTitle>
        <div className="text-[11.5px] text-muted-foreground">
          Split-sample test after block {view.blocks.length}: its accepted sets run over {v.firstYear} to {v.lastYear} (
          {v.warmupYears} warm-up years, so {v.firstYear + v.warmupYears} to {v.lastYear} is evaluated), judged with the
          same criteria and the observed targets of those years.
        </div>
      </CardHeader>
      <CardContent className="text-[12.5px]">
        {v.status === "finished" && v.accepted !== null && v.runs !== null ? (
          <span>
            <span className="font-medium">
              {v.accepted} of {v.runs}
            </span>{" "}
            accepted sets are still accepted.
          </span>
        ) : (
          <span className="text-muted-foreground">
            {v.status === "running"
              ? "Running."
              : v.status === "stopped"
                ? RESUME_HINT
                : "Waiting for the last block to finish."}
          </span>
        )}
      </CardContent>
    </Card>
  );
}
