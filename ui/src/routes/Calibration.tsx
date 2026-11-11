import { useEffect, useMemo, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { ChevronDown, ChevronRight, Lock, RotateCcw, Sliders } from "lucide-react";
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
import { getCalibration } from "@/lib/client";
import type {
  Block,
  BlockParameter,
  BlockStatus,
  CalibrationBlock,
  CalibrationStep,
  CalibrationView,
  MorrisGroup,
  SensitivityBlock,
} from "@/lib/types";
import { dataOf, useEndpoint } from "@/lib/useEndpoint";
import { cn, formatNumber } from "@/lib/utils";

// Module 2: the blocks of a calibration (a sensitivity analysis and a
// calibration per scale) with their progress and results. A block that has
// not run yet can be edited here; the edits stay on this page for now.
// What a first-time user needs is shown first (where the calibration stands,
// the results of the selected block); explanations, the calibration's
// settings and read-only parameter tables open on demand.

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

const SCALE_LABEL: Record<Block["scale"], string> = {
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
  et: "Evapotranspiration, compared with the observed ET of the subbasins when it is given.",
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
const REFRESH_SECONDS = 30;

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
  const state = useEndpoint(getCalibration, String(tick));
  const view = dataOf(state);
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
        hint="six blocks, three scales"
        storageKey="swatplusai.section.calibration-how.open"
      >
        <ol className="max-w-3xl list-decimal space-y-1.5 pl-5 text-[12.5px] leading-relaxed text-muted-foreground">
          <li>
            Each scale has two blocks. The <span className="text-foreground">sensitivity analysis</span>{" "}
            runs the model a few hundred times to see which parameters change the results most.
          </li>
          <li>
            The <span className="text-foreground">calibration</span> then runs many parameter sets
            and accepts the ones whose errors stay within the limits you set.
          </li>
          <li>
            The ranges of the accepted sets become the starting ranges of the next scale, so the
            search narrows from annual to monthly to daily.
          </li>
          <li>
            At the end, the <span className="text-foreground">validation</span> runs the final
            accepted sets over other years, to see whether they still hold.
          </li>
        </ol>
      </Disclosure>
      {view ? (
        <CalibrationBody view={view} />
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
              <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                {Array.from({ length: 4 }).map((_, i) => (
                  <Skeleton key={i} className="h-[110px] w-full rounded-xl" />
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
  return <Badge variant={done ? "success" : "muted"}>{done ? "finished" : "not started"}</Badge>;
}

function CalibrationBody({ view }: { view: CalibrationView }) {
  const [blocks, setBlocks] = useState<Block[]>(view.blocks);
  // A refresh brings new progress and results; a block still waiting keeps the edits made on the page.
  useEffect(() => {
    setBlocks((current) =>
      view.blocks.map((b) => {
        const old = current.find((c) => c.id === b.id);
        return b.status === "waiting" && old?.status === "waiting" ? old : b;
      })
    );
  }, [view]);
  const running = blocks.findIndex((b) => b.status === "running");
  const stopped = blocks.findIndex((b) => b.status === "stopped");
  // ?block=N opens block N (1-based); otherwise the running, then the stopped, then the first block.
  const linked = Number(new URLSearchParams(window.location.search).get("block")) - 1;
  const [selected, setSelected] = useState(
    linked >= 0 && linked < blocks.length ? linked : running >= 0 ? running : stopped >= 0 ? stopped : 0
  );
  const block = blocks[selected];

  const finished = blocks.filter((b) => b.status === "finished").length;
  const steps = blocks.flatMap((b) => (b.progress ? [b.progress] : []));
  const done = steps.reduce((n, s) => n + s.ok + s.failed + s.timeout, 0);
  const problems = steps.reduce((n, s) => n + s.failed + s.timeout, 0);
  const planned = blocks.reduce((n, b) => n + (b.progress ? b.progress.total : plannedRuns(b)), 0);
  const lastCal = [...blocks]
    .reverse()
    .find((b): b is CalibrationBlock => b.kind === "calibration" && b.status === "finished");
  const current = running >= 0 ? blocks[running].progress : null;
  const left = current ? hoursLeft(current, view.workers) : null;

  /** Change one parameter of sensitivity block `index` (its calibration block uses the same ones). */
  const update = (index: number, key: string, patch: Partial<BlockParameter>) => {
    setBlocks((all) =>
      all.map((b, i) =>
        i === index
          ? ({ ...b, parameters: b.parameters.map((p) => (p.key === key ? { ...p, ...patch } : p)) } as Block)
          : b
      )
    );
  };
  const updateSettings = (index: number, patch: Record<string, number | null>) =>
    setBlocks((all) => all.map((b, i) => (i === index ? ({ ...b, settings: { ...b.settings, ...patch } } as Block) : b)));
  const resetBlock = (index: number) => setBlocks((all) => all.map((b, i) => (i === index ? view.blocks[index] : b)));

  return (
    <>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <KpiCard
          label="Blocks finished"
          value={`${finished} of ${blocks.length}`}
          sub={
            running >= 0
              ? `now: block ${running + 1}, ${kindLabel(blocks[running]).toLowerCase()}`
              : stopped >= 0
                ? `block ${stopped + 1} stopped`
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
              ? `within the limits, in block ${blocks.indexOf(lastCal) + 1} (the last calibration finished)`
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

      <Stepper blocks={blocks} selected={selected} onSelect={setSelected} />

      {block ? (
        <BlockCard
          key={block.id}
          index={selected}
          block={withScreenedParameters(blocks, selected)}
          original={withScreenedParameters(view.blocks, selected)}
          before={blocks[selected - 1] ?? null}
          screening={lastScreening(blocks, selected)}
          workers={view.workers}
          onParameter={(key, patch) => update(selected, key, patch)}
          onSettings={(patch) => updateSettings(selected, patch)}
          onReset={() => resetBlock(selected)}
        />
      ) : null}

      {view.validation ? <ValidationCard view={view} /> : null}

      <Disclosure title="Settings of this calibration" hint={view.folder}>
        <dl className="grid max-w-3xl grid-cols-[max-content_1fr] gap-x-6 gap-y-1.5 text-[12.5px]">
          <dt className="text-muted-foreground">Folder</dt>
          <dd className="break-all font-mono text-[12px]">{view.folder}</dd>
          <dt className="text-muted-foreground">Period compared</dt>
          <dd>
            {view.window.start ?? "the start of the run"} to {view.window.end ?? "the end of the run"}
          </dd>
          <dt className="text-muted-foreground">Water volume (RC) gauges</dt>
          <dd className="font-mono text-[12px]">{view.gauges.rc.join(", ")}</dd>
          <dt className="text-muted-foreground">Fit (NSE, KGE) gauges</dt>
          <dd className="font-mono text-[12px]">{view.gauges.fit.join(", ") || "none"}</dd>
          <dt className="text-muted-foreground">Baseflow (BFI) gauges</dt>
          <dd className="font-mono text-[12px]">{view.gauges.bfi.join(", ") || "none"}</dd>
          <dt className="text-muted-foreground">Sampling</dt>
          <dd>
            {view.sampling === "lhs" ? "Latin hypercube" : view.sampling}, seed {view.seed}
          </dd>
          <dt className="text-muted-foreground">Runs at a time</dt>
          <dd>{view.workers}</dd>
        </dl>
        <p className="mt-3 text-[12px] text-muted-foreground">
          The method's own options (runs per block, sampling, sensitivity analysis, acceptance
          limits, range narrowing) are in{" "}
          <Link
            to="/settings?tab=calibration"
            className="text-primary underline-offset-2 hover:underline"
          >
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
  selected,
  onSelect,
}: {
  blocks: Block[];
  selected: number;
  onSelect: (index: number) => void;
}) {
  return (
    <div className="grid grid-cols-2 gap-2 md:grid-cols-3 xl:grid-cols-6">
      {blocks.map((b, i) => {
        const tone =
          b.status === "finished"
            ? "bg-emerald-500"
            : b.status === "running"
              ? "bg-amber-500"
              : b.status === "stopped"
                ? "bg-red-500"
                : "bg-muted-foreground/40";
        return (
          <button
            key={b.id}
            type="button"
            onClick={() => onSelect(i)}
            className={cn(
              "rounded-lg border px-3 py-2.5 text-left transition-colors",
              i === selected ? "border-primary/50 bg-primary/5" : "border-border hover:bg-muted/40"
            )}
          >
            <div className="flex items-center gap-2 text-[11px] text-muted-foreground">
              <span className={cn("h-2 w-2 rounded-full", tone, b.status === "running" && "animate-pulse")} />
              Block {i + 1}
              <span className="ml-auto">{STATUS_STYLE[b.status].label}</span>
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
  original,
  before,
  screening,
  workers,
  onParameter,
  onSettings,
  onReset,
}: {
  index: number;
  block: Block;
  original: Block;
  /** The block before this one, whose ranges this one starts from. */
  before: Block | null;
  /** Block number of the sensitivity analysis whose Morris classes this block uses. */
  screening: number | null;
  workers: number;
  onParameter: (key: string, patch: Partial<BlockParameter>) => void;
  onSettings: (patch: Record<string, number | null>) => void;
  onReset: () => void;
}) {
  const editable = block.status === "waiting";
  const editableParameters = editable && block.kind === "sensitivity";
  // A calibration block's own edits are its settings; its parameters follow the sensitivity block.
  const edited =
    block.kind === "calibration"
      ? JSON.stringify(block.settings) !== JSON.stringify(original.settings)
      : JSON.stringify(block) !== JSON.stringify(original);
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

  return (
    <Card className="shadow-card">
      <CardHeader className="space-y-2 pb-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <CardTitle className="text-[15px] font-semibold">
            Block {index + 1} · {kindLabel(block)} · {SCALE_LABEL[block.scale]}
          </CardTitle>
          <div className="flex items-center gap-2">
            {edited ? (
              <Button variant="outline" size="sm" className="h-7 gap-1.5 text-[12px]" onClick={onReset}>
                <RotateCcw className="h-3.5 w-3.5" />
                Undo edits
              </Button>
            ) : null}
            <Badge variant={status.variant}>{status.label}</Badge>
          </div>
        </div>
        <div className="flex items-center gap-1.5 text-[12px] text-muted-foreground">
          {block.status === "stopped" ? (
            <span className="text-red-700 dark:text-red-300">{RESUME_HINT}</span>
          ) : block.kind === "calibration" && block.status === "waiting" && reusesClasses ? (
            <>
              <Lock className="h-3.5 w-3.5" />
              No new sensitivity analysis: uses the Morris classes of block {screening ?? "–"} and the {active}{" "}
              ranges narrowed in block {index}. Here: the runs and the acceptance limits
              {edited ? " · edited (kept on this page only for now)" : ""}.
            </>
          ) : block.kind === "calibration" && block.status === "waiting" ? (
            <>
              <Lock className="h-3.5 w-3.5" />
              Same {active} parameters and ranges as block {index} (sensitivity analysis): set them there. Here:
              the runs and the acceptance limits{edited ? " · edited (kept on this page only for now)" : ""}.
            </>
          ) : editable ? (
            <>
              {active} of {block.parameters.length} parameters on · {plannedRuns(block).toLocaleString()} runs · the
              calibration in block {index + 2} uses the same parameters and ranges
              {edited ? " · edited (kept on this page only for now)" : ""}
            </>
          ) : (
            <>
              <Lock className="h-3.5 w-3.5" />
              {block.status === "running" ? "Running" : "Ran"} with these settings: {active} parameters,{" "}
              {plannedRuns(block).toLocaleString()} runs.
            </>
          )}
        </div>
      </CardHeader>
      <CardContent className="space-y-4">
        {block.progress ? (
          <ProgressRow step={block.progress} workers={workers} running={block.status === "running"} />
        ) : null}
        {block.kind === "calibration" ? <CalibrationSummary block={block} /> : <SensitivitySummary block={block} />}
        <SettingsRow block={block} editable={editable} onSettings={onSettings} />
        {block.kind === "calibration" && block.status === "finished" ? (
          <CalibrationRunsPanel block={block} />
        ) : null}
        <Disclosure
          title={
            tableIsResult
              ? `Parameters ranked by importance (${active})`
              : `Parameters and ranges (${active} on)`
          }
          hint={
            editableParameters
              ? "switch them on or off and set the ranges to test"
              : tableIsResult
                ? "the result of this sensitivity analysis"
                : block.kind === "calibration"
                  ? "what was tested and what the accepted sets narrowed it to"
                  : undefined
          }
          defaultOpen={editable || tableIsResult}
        >
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="w-[44px]">On</TableHead>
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
                <ParameterRow
                  key={p.key}
                  parameter={p}
                  original={original.parameters.find((o) => o.key === p.key) ?? p}
                  kind={block.kind}
                  editable={editableParameters}
                  fromLabel={fromLabel}
                  onChange={(patch) => onParameter(p.key, patch)}
                />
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

function NumberField({
  value,
  onChange,
  disabled,
  invalid,
  step = "any",
  width = "w-[84px]",
}: {
  value: number | null;
  onChange: (value: number | null) => void;
  disabled?: boolean;
  invalid?: boolean;
  step?: string;
  width?: string;
}) {
  return (
    <input
      type="number"
      step={step}
      value={value ?? ""}
      disabled={disabled}
      onChange={(e) => onChange(e.target.value === "" ? null : Number(e.target.value))}
      className={cn(
        "h-7 rounded-md border bg-background px-2 font-mono text-[12px] tabular-nums outline-none focus:ring-1 focus:ring-primary disabled:cursor-default disabled:border-transparent disabled:bg-transparent",
        invalid ? "border-red-500" : "border-input",
        width
      )}
    />
  );
}

function SettingsRow({
  block,
  editable,
  onSettings,
}: {
  block: Block;
  editable: boolean;
  onSettings: (patch: Record<string, number | null>) => void;
}) {
  const field = (label: ReactNode, node: ReactNode) => (
    <label className="flex items-center gap-2 text-[12px] text-muted-foreground">
      {label}
      {node}
    </label>
  );
  if (block.kind === "sensitivity") {
    const s = block.settings;
    return (
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2 rounded-lg bg-muted/30 px-3 py-2">
        {field(
          <Term title={TERMS.trajectories}>Morris trajectories</Term>,
          <NumberField value={s.trajectories} step="1" width="w-[64px]" disabled={!editable} onChange={(v) => onSettings({ trajectories: v })} />
        )}
        {field(
          <Term title={TERMS.delta}>step (delta)</Term>,
          <NumberField value={s.delta} step="0.05" width="w-[64px]" disabled={!editable} onChange={(v) => onSettings({ delta: v })} />
        )}
        <span className="text-[12px] text-muted-foreground">
          parameters ranked on the <Term title={TERMS.eagg}>aggregate error</Term>
        </span>
      </div>
    );
  }
  const s = block.settings;
  const fits = block.scale !== "annual";
  return (
    <div className="flex flex-wrap items-center gap-x-6 gap-y-2 rounded-lg bg-muted/30 px-3 py-2">
      {field("Runs", <NumberField value={s.runs} step="1" width="w-[72px]" disabled={!editable} onChange={(v) => onSettings({ runs: v })} />)}
      <span className="text-[12px] font-medium">A run is accepted when:</span>
      {field(<><Term title={TERMS.rc}>water volume (RC)</Term> error ≤</>, <><NumberField value={s.rcPct} width="w-[56px]" disabled={!editable} onChange={(v) => onSettings({ rcPct: v })} />%</>)}
      {field(<><Term title={TERMS.bfi}>baseflow (BFI)</Term> error ≤</>, <><NumberField value={s.bfiPct} width="w-[56px]" disabled={!editable} onChange={(v) => onSettings({ bfiPct: v })} />%</>)}
      {field(<><Term title={TERMS.et}>ET</Term> error ≤</>, <><NumberField value={s.etPct} width="w-[56px]" disabled={!editable} onChange={(v) => onSettings({ etPct: v })} />%</>)}
      {fits ? (
        <>
          {field(<><Term title={TERMS.nse}>NSE</Term> ≥</>, <NumberField value={s.nseMin} step="0.05" width="w-[60px]" disabled={!editable} onChange={(v) => onSettings({ nseMin: v })} />)}
          {field(<><Term title={TERMS.kge}>KGE</Term> ≥</>, <NumberField value={s.kgeMin} step="0.05" width="w-[60px]" disabled={!editable} onChange={(v) => onSettings({ kgeMin: v })} />)}
        </>
      ) : (
        <span className="text-[12px] text-muted-foreground">no NSE / KGE at the annual scale</span>
      )}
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
            sets within the limits; their ranges start the next block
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
  original,
  kind,
  editable,
  fromLabel,
  onChange,
}: {
  parameter: BlockParameter;
  original: BlockParameter;
  kind: Block["kind"];
  editable: boolean;
  fromLabel: string;
  onChange: (patch: Partial<BlockParameter>) => void;
}) {
  const invalid = !(p.min < p.max);
  const setRange = (patch: Partial<BlockParameter>) => onChange({ ...patch, rangeFrom: "edited" });
  const restore = () => onChange({ min: original.min, max: original.max, rangeFrom: original.rangeFrom });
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
      <TableCell>
        <input
          type="checkbox"
          checked={p.active}
          disabled={!editable}
          onChange={(e) => onChange({ active: e.target.checked })}
          className="h-3.5 w-3.5 accent-[hsl(var(--primary))]"
          aria-label={`use ${p.key}`}
        />
      </TableCell>
      <TableCell className="font-mono text-[12px]">
        {p.key}
        {p.name !== p.key ? <span className="ml-1.5 text-muted-foreground">({p.name})</span> : null}
      </TableCell>
      <TableCell className="text-[12px] text-muted-foreground">{p.change}</TableCell>
      <TableCell>
        <div className="flex items-center gap-1.5">
          <NumberField value={p.min} invalid={invalid} disabled={!editable || !p.active} onChange={(v) => setRange({ min: v ?? p.min })} />
          <span className="text-muted-foreground">to</span>
          <NumberField value={p.max} invalid={invalid} disabled={!editable || !p.active} onChange={(v) => setRange({ max: v ?? p.max })} />
          <span
            className={cn(
              "ml-1 text-[11px]",
              p.rangeFrom === "edited" ? "text-amber-600 dark:text-amber-400" : "text-muted-foreground"
            )}
          >
            {origin}
          </span>
          {editable && p.rangeFrom === "edited" ? (
            <button type="button" onClick={restore} className="text-muted-foreground hover:text-foreground" aria-label="restore range">
              <RotateCcw className="h-3 w-3" />
            </button>
          ) : null}
        </div>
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
