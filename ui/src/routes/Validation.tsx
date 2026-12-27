import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { Boxes, CalendarDays, CheckCircle2, FileText, Loader2, Play, Square, XCircle } from "lucide-react";
import StopButton from "@/components/StopButton";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import PageHeader from "@/components/PageHeader";
import EndpointPlaceholder from "@/components/EndpointPlaceholder";
import NumberField from "@/components/NumberField";
import {
  Callout,
  Chip,
  OutputsTable,
  Part,
  span,
  StateBadge,
  stepText,
  TextButton,
  useOpenPart,
  yearsText,
} from "@/components/RunParts";
import { getValidation, getValidationJob, startValidation, stopValidation } from "@/lib/client";
import { missingOutputs, printedCounts, runYears, withRecommended, type Step } from "@/lib/runSetup";
import { keepEvaluationSource } from "@/lib/useEvaluationSource";
import type {
  KeepChoice,
  PrintObject,
  PrintOptions,
  ValidationJob,
  ValidationModel,
  ValidationPeriod,
} from "@/lib/types";
import { dataOf, useEndpoint } from "@/lib/useEndpoint";
import { cn } from "@/lib/utils";

// The Validation tab: a model (the last run, or every accepted set of a
// calibrated model, in parallel) run over years it was not fitted on. Three
// white boxes as on the Run screen: the model, the simulation period (a bar
// of the model's years, the warm-up and the validation years) and the
// outputs to print (the Run screen's choices to start from). The results are
// read on the Evaluation pages, where the validation is one more source.

const PERIOD_HINT =
  "The years the validation simulates. The warm-up years run first and are not compared; the validation years should be years the model was not fitted on.";
const MODEL_HINT =
  "The model to validate: the last Run SWAT+, or a calibrated model, whose accepted sets all run (in parallel, as many at a time as Settings allows).";
const OUTPUTS_HINT =
  "What SWAT+ prints in the validation runs (print.prt). It starts from the Run screen's choices; a change here applies to the validation only.";

const OUTPUTS_KEY = "swatplus_studio_v1.section.validation-outputs.open";

const year = (iso: string) => Number(iso.slice(0, 4));

/** The first day of the years compared: the period's first day plus the warm-up years. */
function comparedStart(period: ValidationPeriod): string {
  return `${year(period.start) + period.warmupYears}${period.start.slice(4)}`;
}

export default function Validation() {
  const [reload, setReload] = useState(0);
  const state = useEndpoint(() => getValidation(), String(reload), { keepPrevious: true });
  const view = dataOf(state);
  const [modelId, setModelId] = useState<string | null>(null);
  const [period, setPeriod] = useState<ValidationPeriod | null>(null);
  const [outputs, setOutputs] = useState<PrintObject[] | null>(null);
  const [options, setOptions] = useState<PrintOptions | null>(null);
  const [job, setJob] = useState<ValidationJob | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [editingPeriod, setEditingPeriod] = useState(false);
  const [outputsOpen, setOutputsOpen] = useOpenPart(OUTPUTS_KEY);
  const poll = useRef<number | null>(null);

  // The setup's proposal, once loaded (the user's choices stay after a reload).
  // A validation started earlier shows its own model and period instead.
  useEffect(() => {
    if (!view) return;
    const job = view.job;
    const ran = job.state !== "idle" ? (view.setup.models.find((m) => m.id === job.model) ?? null) : null;
    const first = ran ?? view.setup.models.at(-1) ?? null;
    setModelId((m) => m ?? first?.id ?? null);
    setPeriod((p) => p ?? (ran && job.period ? job.period : first?.proposed) ?? null);
    setOutputs((o) => o ?? view.setup.outputs);
    setOptions((o) => o ?? view.setup.options);
    setJob(view.job);
  }, [view]);

  const running = job?.state === "running";
  useEffect(() => {
    if (!running) return;
    poll.current = window.setInterval(() => {
      getValidationJob().then((next) => {
        setJob(next);
        if (next.state !== "running") setReload((n) => n + 1);
      }, () => undefined);
    }, 1000);
    return () => {
      if (poll.current !== null) window.clearInterval(poll.current);
    };
  }, [running]);

  const model = view?.setup.models.find((m) => m.id === modelId) ?? null;
  const problems = useMemo(
    () =>
      view && period
        ? periodProblems(period, model, view.setup.simulated)
        : { errors: [], warnings: [], overlap: null, drawable: false },
    [view, period, model]
  );
  const printed = useMemo(() => printedCounts(outputs ?? []), [outputs]);
  const missingNames = useMemo(() => missingOutputs(outputs ?? [], options), [outputs, options]);

  if (!view || !period || !outputs || !options) {
    return (
      <div className="mx-auto max-w-[1280px] space-y-6">
        <Header />
        <EndpointPlaceholder state={state} label="Validation" skeleton={<Skeleton className="h-[420px] w-full" />} />
      </div>
    );
  }

  const blocker =
    (!model && "Run SWAT+ or finish a calibration first.") ||
    (!view.setup.executable && "Choose the SWAT+ program on the Run screen first.") ||
    problems.errors[0] ||
    problems.overlap ||
    null;

  const chooseModel = (id: string) => {
    setModelId(id);
    const next = view.setup.models.find((m) => m.id === id);
    if (next) setPeriod(next.proposed);
  };
  const toggle = (name: string, step: Step) =>
    setOutputs((rows) => (rows ?? []).map((r) => (r.name === name ? { ...r, [step]: !r[step] } : r)));
  const setColumn = (step: Step, value: boolean, names: string[]) =>
    setOutputs((rows) => (rows ?? []).map((r) => (names.includes(r.name) ? { ...r, [step]: value } : r)));
  const setKeep = (name: string, keep: KeepChoice) =>
    setOutputs((rows) => (rows ?? []).map((r) => (r.name === name ? { ...r, keep } : r)));
  const tickWhatWeRead = () => {
    setOutputs((rows) => withRecommended(rows ?? []));
    setOptions((o) => (o ? { ...o, cropYld: true, mgtout: true } : o));
  };

  const start = async () => {
    if (!model || blocker) return;
    setError(null);
    try {
      setJob(await startValidation({ model: model.id, period, outputs, options }));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };
  const stop = async () => {
    try {
      setJob(await stopValidation());
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const years = runYears(period.start, period.end);
  const wholeYears = period.start.slice(5) === "01-01" && period.end.slice(5) === "12-31";
  const runsText = model ? (model.runs === 1 ? "1 run" : `${model.runs} runs`) : "";

  return (
    <div className="mx-auto max-w-[1280px]">
      <Header
        actions={
          <div className="flex flex-col items-end gap-2">
            {running ? (
              <StopButton onStop={stop} />
            ) : (
              <Button className="gap-1.5" onClick={() => void start()} disabled={blocker !== null} title={blocker ?? undefined}>
                <Play className="h-3.5 w-3.5" />
                Validate
              </Button>
            )}
            {!running ? (
              <StateBadge good={blocker === null} title={blocker ?? undefined}>
                {blocker === null ? `Ready: ${runsText}` : "Not ready"}
              </StateBadge>
            ) : null}
          </div>
        }
      />
      {error ? <p className="mt-3 text-[12.5px] text-destructive">{error}</p> : null}

      <div className="mt-6 space-y-3">
        {job && job.state !== "idle" ? <JobProgress job={job} /> : null}

        <Part
          icon={Boxes}
          title="Model"
          hint={MODEL_HINT}
          open={false}
          summary={
            view.setup.models.length ? (
              <div className="flex flex-wrap items-center gap-3">
                <select
                  value={modelId ?? ""}
                  onChange={(e) => chooseModel(e.target.value)}
                  disabled={running}
                  className="h-9 min-w-[280px] rounded-md border border-input bg-background px-2 text-[13px]"
                  aria-label="Model to validate"
                >
                  {view.setup.models.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.label}
                    </option>
                  ))}
                </select>
                {model ? (
                  <Chip>
                    {runsText}
                    {model.runs > 1 ? <span className="text-muted-foreground">in parallel</span> : null}
                  </Chip>
                ) : null}
              </div>
            ) : (
              <p className="text-[12.5px] text-muted-foreground">
                Nothing to validate yet: run SWAT+ on the{" "}
                <Link to="/run" className="text-primary underline-offset-2 hover:underline">
                  Run
                </Link>{" "}
                screen or finish a calibration.
              </p>
            )
          }
        />

        <Part
          icon={CalendarDays}
          title="Simulation period"
          hint={PERIOD_HINT}
          open={editingPeriod || problems.errors.length > 0}
          onOpen={setEditingPeriod}
          disabled={problems.errors.length > 0}
          summary={
            <>
              <div className="flex flex-wrap items-center gap-3">
                <span className="text-[24px] font-semibold leading-none tracking-[-0.02em] tabular-nums">
                  {year(period.start)} – {year(period.end)}
                </span>
                <span className="rounded-md bg-muted px-2 py-0.5 text-[11.5px] text-muted-foreground">
                  {!wholeYears ? `${period.start} to ${period.end} · ` : ""}
                  {years > 0 ? `${yearsText(years)} · ` : ""}
                  {stepText(view.setup.step)}
                </span>
              </div>
              {model && problems.drawable ? <ValidationBar model={model} period={period} /> : null}
              {problems.errors.map((p) => (
                <p key={p} className="mt-3 text-[12.5px] text-destructive">
                  {p}
                </p>
              ))}
            </>
          }
          notes={[...(problems.overlap ? [problems.overlap] : []), ...problems.warnings].map((w) => (
            <Callout key={w}>{w}</Callout>
          ))}
        >
          <div className="grid max-w-[560px] grid-cols-[minmax(0,1fr)_minmax(0,1fr)_100px] gap-3 text-[12.5px]">
            <label className="space-y-1">
              <span className="text-[11px] text-muted-foreground">First day</span>
              <input
                type="date"
                value={period.start}
                onChange={(e) => setPeriod({ ...period, start: e.target.value })}
                disabled={running}
                className="h-9 w-full rounded-md border border-input bg-background px-2 font-mono text-[12px]"
              />
            </label>
            <label className="space-y-1">
              <span className="text-[11px] text-muted-foreground">Last day</span>
              <input
                type="date"
                value={period.end}
                onChange={(e) => setPeriod({ ...period, end: e.target.value })}
                disabled={running}
                className="h-9 w-full rounded-md border border-input bg-background px-2 font-mono text-[12px]"
              />
            </label>
            <label className="space-y-1">
              <span className="text-[11px] text-muted-foreground">Warm-up years</span>
              <NumberField
                integer
                value={period.warmupYears}
                onChange={(v) => setPeriod({ ...period, warmupYears: Math.max(0, v) })}
                disabled={running}
                label="Warm-up years"
                title="Years simulated before the validation years, not compared"
                className="h-9 w-full text-[12px]"
              />
            </label>
          </div>
          <p className="mt-3 text-[12px] text-muted-foreground">
            The time step is the Run screen&apos;s.
          </p>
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
            missingNames.length ? (
              <Callout
                title={`Not ticked: ${missingNames.join(", ")}. SWAT+ Studio reads them after a run; without them some balances or plots stay empty.`}
              >
                {missingNames.length} recommended {missingNames.length === 1 ? "output" : "outputs"} missing.
                <TextButton className="ml-2" onClick={tickWhatWeRead} disabled={running}>
                  Add missing outputs
                </TextButton>
              </Callout>
            ) : null
          }
        >
          <p className="text-[12px] text-muted-foreground">
            Starts from the Run screen&apos;s choices; a change here applies to this validation only.
          </p>
          <OutputsTable
            outputs={outputs}
            options={options}
            keepOptions={view.setup.keepOptions}
            disabled={running}
            onToggle={toggle}
            onColumn={setColumn}
            onKeep={setKeep}
            onOptions={setOptions}
          />
        </Part>
      </div>
    </div>
  );
}

function Header({ actions }: { actions?: React.ReactNode }) {
  return <PageHeader overline="Step 4 of 5" title="Validation" actions={actions} />;
}

function periodProblems(
  period: ValidationPeriod,
  model: ValidationModel | null,
  simulated: { start: string; end: string } | null
): { errors: string[]; warnings: string[]; overlap: string | null; drawable: boolean } {
  const errors: string[] = [];
  const warnings: string[] = [];
  if (!period.start || !period.end) errors.push("Give the first and the last day of the validation.");
  else if (period.end < period.start) errors.push("The validation ends before it starts.");
  else if (comparedStart(period) > period.end) errors.push("The period has no year left after the warm-up.");
  if (simulated && period.start && period.end && (period.start < simulated.start || period.end > simulated.end)) {
    errors.push(`The weather covers ${year(simulated.start)} to ${year(simulated.end)} only.`);
  }
  // The validation years may not fall on the model's (the warm-up may): an
  // amber notice in the box, and Validate stays off until they do not.
  const what = model?.id === "last" ? "the last run's period" : "the calibration period";
  const overlap =
    model && errors.length === 0 && comparedStart(period) <= model.window.end && period.end >= model.window.start
      ? `Validation can't overlap ${what} (${year(model.window.start)} to ${year(model.window.end)}). Choose years before or after it.`
      : null;
  if (period.warmupYears < 1) warnings.push("Without a warm-up year the first months start from the initial storages.");
  // The bar is drawn when the dates make sense, the overlap included (it shows where).
  const drawable = Boolean(period.start && period.end) && comparedStart(period) <= period.end;
  return { errors, warnings, overlap, drawable };
}

// --- The period bar ---------------------------------------------------------------
// One bar over all the years shown: the model's years in green (the
// calibration's window, or the last run's printed years; not editable), the
// warm-up in gray and the validation years in red. Where the warm-up or the
// validation falls on the model's years the two colours alternate in thick
// diagonal stripes.

const GREEN = "rgb(5 150 105 / 0.85)";
const GRAY = "hsl(var(--muted-foreground) / 0.3)";
const RED = "rgb(220 38 38 / 0.85)";
const stripes = (a: string, b: string) => `repeating-linear-gradient(135deg, ${a} 0 6px, ${b} 6px 12px)`;

type Piece = "model" | "warm" | "val" | "warm-model" | "val-model";

const PIECE_STYLE: Record<Piece, string> = {
  model: GREEN,
  warm: GRAY,
  val: RED,
  "warm-model": stripes(GREEN, GRAY),
  "val-model": stripes(RED, GREEN),
};

const day = (iso: string) => Date.parse(`${iso}T00:00:00Z`);
const DAY_MS = 86_400_000;

function ValidationBar({ model, period }: { model: ValidationModel; period: ValidationPeriod }) {
  const m: [number, number] = [day(model.window.start), day(model.window.end) + DAY_MS];
  const w: [number, number] = [day(period.start), day(comparedStart(period))];
  const v: [number, number] = [day(comparedStart(period)), day(period.end) + DAY_MS];
  const t0 = Math.min(m[0], w[0]);
  const t1 = Math.max(m[1], v[1]);
  const inside = (t: number, [a, b]: [number, number]) => t >= a && t < b;
  const cuts = [...new Set([t0, t1, ...m, ...w, ...v])].filter((t) => t >= t0 && t <= t1).sort((a, b) => a - b);
  const pieces: { kind: Piece; from: number; to: number }[] = [];
  for (let i = 0; i + 1 < cuts.length; i++) {
    const mid = (cuts[i] + cuts[i + 1]) / 2;
    const inModel = inside(mid, m);
    const kind: Piece | null = inside(mid, v)
      ? inModel
        ? "val-model"
        : "val"
      : inside(mid, w)
        ? inModel
          ? "warm-model"
          : "warm"
        : inModel
          ? "model"
          : null;
    if (!kind) continue;
    const last = pieces.at(-1);
    if (last && last.kind === kind && last.to === cuts[i]) last.to = cuts[i + 1];
    else pieces.push({ kind, from: cuts[i], to: cuts[i + 1] });
  }
  const pct = (t: number) => ((t - t0) / (t1 - t0)) * 100;
  const modelName = model.id === "last" ? "Last run" : "Calibration";
  const lastYear = (end: number) => new Date(end - DAY_MS).getUTCFullYear();
  const legend: { label: string; color: string; from: number; to: number; title: string }[] = [
    { label: modelName, color: GREEN, from: m[0], to: m[1], title: model.id === "last" ? "The years the last run printed." : "The years the calibration compared; fixed." },
    ...(period.warmupYears > 0
      ? [{ label: "Warm-up", color: GRAY, from: w[0], to: w[1], title: "Simulated first, not compared: the years let the model settle." }]
      : []),
    { label: "Validation", color: RED, from: v[0], to: v[1], title: "The years compared with the observed data." },
  ];

  return (
    <>
      <div
        className="relative mt-4 h-4 rounded-full bg-muted/50"
        role="img"
        aria-label={legend.map((l) => `${l.label} ${span(new Date(l.from).getUTCFullYear(), lastYear(l.to))}`).join(", ")}
      >
        {pieces.map((p) => (
          <div
            key={`${p.kind}-${p.from}`}
            className="absolute inset-y-0 rounded-full"
            style={{
              left: `calc(${pct(p.from)}% + 2px)`,
              width: `max(0px, calc(${pct(p.to) - pct(p.from)}% - 4px))`,
              background: PIECE_STYLE[p.kind],
            }}
          />
        ))}
      </div>
      <div className="mt-2.5 flex flex-wrap gap-x-8 gap-y-1 text-[12px] text-muted-foreground">
        {legend.map((l) => {
          const a = new Date(l.from).getUTCFullYear();
          const b = lastYear(l.to);
          return (
            <span key={l.label} className="flex items-center gap-1.5" title={l.title}>
              <span className="h-2 w-2 rounded-full" style={{ background: l.color }} />
              <span>
                {l.label}: <span className="tabular-nums text-foreground">{span(a, b)}</span> ({yearsText(b - a + 1)})
              </span>
            </span>
          );
        })}
      </div>
    </>
  );
}

// "less than a minute", "1 min", "12 min", "1 h 05 min": how long the job
// has run (the poll re-renders it every second, so it keeps moving).
export function elapsed(startedAt: string, now: number = Date.now()): string {
  const minutes = Math.max(0, Math.floor((now - Date.parse(startedAt)) / 60000));
  if (minutes < 1) return "less than a minute";
  if (minutes < 60) return `${minutes} min`;
  return `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, "0")} min`;
}

function JobProgress({ job }: { job: ValidationJob }) {
  const fraction = job.total ? job.done / job.total : 0;
  return (
    <section className="space-y-2 rounded-xl border border-border/70 bg-card p-5 shadow-card">
      <div className="flex items-center justify-between gap-3 text-[13px]">
        <div className="flex items-center gap-2 font-medium">
          {job.state === "running" ? (
            <>
              <Loader2 className="h-4 w-4 animate-spin text-primary" />
              Validating · {job.done} of {job.total} {job.total === 1 ? "run" : "runs"}
              {job.startedAt ? (
                <span className="font-normal text-muted-foreground">· running for {elapsed(job.startedAt)}</span>
              ) : null}
            </>
          ) : job.state === "done" ? (
            <>
              <CheckCircle2 className="h-4 w-4 text-emerald-600" />
              Validation finished · {job.ok} of {job.total} {job.total === 1 ? "run" : "runs"} ended without an error
            </>
          ) : job.state === "stopped" ? (
            <>
              <Square className="h-4 w-4 text-muted-foreground" />
              Stopped after {job.done} of {job.total} runs: Validate again resumes it
            </>
          ) : (
            <>
              <XCircle className="h-4 w-4 text-destructive" />
              The validation stopped with an error
            </>
          )}
        </div>
        {job.state === "done" && job.source ? (
          <Button asChild size="sm">
            <Link
              to={`/evaluation/balance?source=${encodeURIComponent(job.source)}`}
              onClick={() => keepEvaluationSource(job.source!)}
            >
              Open Evaluation
            </Link>
          </Button>
        ) : null}
      </div>
      <div className="h-1.5 overflow-hidden rounded-full bg-muted">
        <div
          className={cn(
            "h-full rounded-full transition-[width] duration-500",
            job.state === "failed" ? "bg-destructive" : "bg-primary"
          )}
          style={{ width: `${Math.max(2, fraction * 100)}%` }}
        />
      </div>
      {job.message ? <p className="text-[12px] text-destructive">{job.message}</p> : null}
    </section>
  );
}
