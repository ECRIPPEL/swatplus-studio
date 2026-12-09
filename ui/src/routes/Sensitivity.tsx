import { useEffect, useMemo, useState } from "react";
import StopButton from "@/components/StopButton";
import { Link } from "react-router-dom";
import {
  ChartScatter,
  CheckCircle2,
  ListPlus,
  Loader2,
  Play,
  RotateCcw,
  Settings,
  Square,
  X,
  XCircle,
} from "lucide-react";
import {
  CartesianGrid,
  LabelList,
  ReferenceLine,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip as RTooltip,
  XAxis,
  YAxis,
  ZAxis,
  type LabelProps,
} from "recharts";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import PageHeader from "@/components/PageHeader";
import NumberField from "@/components/NumberField";
import ParameterPickerDialog from "@/components/ParameterPickerDialog";
import type { ChangeType } from "@/lib/calibrationSetup";
import { CHANGE_LABEL, compact, legalRangeNote, objectLabel, PARAMETER_NOTE } from "@/lib/parameterNotes";
import {
  fromCatalog,
  getSensitivity,
  HIGH,
  HIGH_INTERACTION,
  LOW,
  setupIssues,
  startSensitivity,
  stopSensitivity,
  type ScreeningIndex,
  type ScreeningJob,
  type ScreeningParameter,
  type ScreeningResult,
  type ScreeningSetup,
  type ScreeningView,
} from "@/lib/sensitivity";
import { cn, formatNumber } from "@/lib/utils";

// Run, second part: a Morris screening (LH-OAT) of the parameters listed
// here. The list starts with ten standard parameters; more come from the
// project's cal_parms.cal. SWAT+ runs r (p + 1) times with the program and
// the period of Run SWAT+; the chart shows, for one response at a time,
// how much each parameter moves it (mu*) and how much that depends on the
// other parameters (sigma). Two tabs under the title: the Configuration
// (parameters and the Morris design) and the Results.

type Tab = "configuration" | "results";

function TabButton({
  active,
  onClick,
  icon: Icon,
  children,
}: {
  active: boolean;
  onClick: () => void;
  icon: typeof Play;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      role="tab"
      aria-selected={active}
      onClick={onClick}
      className={cn(
        "-mb-px flex items-center gap-2 border-b-2 px-1 pb-2.5 pt-1 text-[13px] font-medium transition-colors",
        active
          ? "border-primary text-foreground"
          : "border-transparent text-muted-foreground hover:text-foreground"
      )}
    >
      <Icon className="h-4 w-4" strokeWidth={1.75} />
      {children}
    </button>
  );
}

const CLASSES = [
  { group: HIGH_INTERACTION, label: "High importance, with interaction", color: "hsl(var(--morris-interaction))", shape: "diamond" as const },
  { group: HIGH, label: "High importance", color: "hsl(var(--morris-high))", shape: "circle" as const },
  { group: LOW, label: "Low importance", color: "hsl(var(--muted-foreground))", shape: "circle" as const },
];

export default function Sensitivity() {
  const [view, setView] = useState<ScreeningView | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [setup, setSetup] = useState<ScreeningSetup | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [picking, setPicking] = useState(false);
  // The tab chosen here; until then the Results when there are some, else the Configuration.
  const [tab, setTab] = useState<Tab | null>(null);

  useEffect(() => {
    getSensitivity().then(
      (v) => {
        setView(v);
        setSetup(v.setup);
      },
      (err: unknown) => setLoadError(err instanceof Error ? err.message : String(err))
    );
  }, []);

  const running = view?.job.state === "running";
  // While the runs go on, the counts and then the result come in every few seconds.
  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(() => {
      getSensitivity().then(setView, () => undefined);
    }, 2000);
    return () => window.clearInterval(timer);
  }, [running]);

  const issues = useMemo(() => (setup ? setupIssues(setup) : []), [setup]);
  const runs = setup ? setup.trajectories * (setup.parameters.length + 1) : 0;
  const blocked = issues[0] ?? (!view?.executable ? "Choose the SWAT+ program on Run SWAT+ first." : null);
  const shown: Tab = tab ?? (view?.result ? "results" : "configuration");

  const start = async () => {
    if (!setup) return;
    setError(null);
    try {
      setView(await startSensitivity(setup));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };
  const stop = async () => {
    try {
      setView(await stopSensitivity());
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };
  const patch = (key: string, change: Partial<ScreeningParameter>) =>
    setSetup((s) => s && { ...s, parameters: s.parameters.map((p) => (p.key === key ? { ...p, ...change } : p)) });

  return (
    <div className="mx-auto max-w-[1280px] space-y-6">
      <PageHeader
        overline="Step 2 of 5"
        title="Sensitivity Analysis"
        actions={
          running ? (
            <StopButton onStop={stop} />
          ) : (
            <Button
              className="gap-1.5"
              onClick={() => void start()}
              disabled={!setup || blocked !== null}
              title={blocked ?? `${runs} SWAT+ runs`}
            >
              <Play className="h-3.5 w-3.5" />
              Run analysis
            </Button>
          )
        }
      />

      <div role="tablist" aria-label="Sensitivity analysis" className="-mt-2 flex gap-6 border-b border-border/70">
        <TabButton
          active={shown === "configuration"}
          onClick={() => setTab("configuration")}
          icon={Settings}
        >
          Configuration
        </TabButton>
        <TabButton active={shown === "results"} onClick={() => setTab("results")} icon={ChartScatter}>
          Results ({running ? "Running" : view?.result ? "Completed" : "Not run yet"})
        </TabButton>
      </div>

      {loadError ? <p className="text-[12.5px] text-destructive">{loadError}</p> : null}
      {error ? <p className="text-[12.5px] text-destructive">{error}</p> : null}
      {view && view.job.state !== "idle" ? <JobProgress job={view.job} /> : null}

      {shown === "results" ? null : setup && view ? (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
          <Card className="min-w-0 shadow-card lg:col-span-2">
            <CardHeader className="pb-2">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <CardTitle className="text-[14px] font-semibold">Parameters</CardTitle>
                  <div className="text-[11.5px] text-muted-foreground">
                    {setup.parameters.length} parameter{setup.parameters.length === 1 ? "" : "s"}, each screened over
                    its range. Hover a name for what it does.
                  </div>
                </div>
                <div className="flex gap-2">
                  <Button
                    size="sm"
                    variant="outline"
                    className="gap-1.5"
                    disabled={running}
                    onClick={() => setSetup({ ...setup, parameters: view.standard.map((p) => ({ ...p })) })}
                    title="The ten standard parameters and their ranges"
                  >
                    <RotateCcw className="h-3.5 w-3.5" />
                    Standard set
                  </Button>
                  <Button size="sm" variant="outline" className="gap-1.5" disabled={running} onClick={() => setPicking(true)}>
                    <ListPlus className="h-3.5 w-3.5" />
                    Add parameters
                  </Button>
                </div>
              </div>
            </CardHeader>
            <CardContent>
              <table className="w-full text-left">
                <thead>
                  <tr className="border-b text-[11px] uppercase tracking-[0.1em] text-muted-foreground">
                    <th className="py-1.5 pr-3 font-medium">Parameter</th>
                    <th className="py-1.5 pr-3 font-medium">Object</th>
                    <th className="py-1.5 pr-3 font-medium">Change</th>
                    <th className="py-1.5 pr-3 font-medium">Range</th>
                    <th className="py-1.5" />
                  </tr>
                </thead>
                <tbody>
                  {setup.parameters.map((p) => (
                    <ParameterRow
                      key={p.key}
                      p={p}
                      disabled={running}
                      onPatch={(change) => patch(p.key, change)}
                      onRemove={() =>
                        setSetup({ ...setup, parameters: setup.parameters.filter((q) => q.key !== p.key) })
                      }
                    />
                  ))}
                </tbody>
              </table>
              {setup.parameters.length === 0 ? (
                <div className="py-6 text-center text-[12.5px] text-muted-foreground">
                  No parameters: add some, or take the standard set.
                </div>
              ) : null}
            </CardContent>
          </Card>

          <Card className="min-w-0 shadow-card">
            <CardHeader className="pb-2">
              <CardTitle className="text-[14px] font-semibold">Morris design</CardTitle>
              <div className="text-[11.5px] text-muted-foreground">
                Morris screening (LH-OAT): SWAT+ runs r (p + 1) times, moving one parameter at a time,
                to show which parameters move the water balance and the flow.
              </div>
            </CardHeader>
            <CardContent className="space-y-3 text-[12.5px]">
              <label className="flex items-center justify-between gap-3">
                <span title="Each trajectory starts at a random point and moves every parameter once.">
                  Trajectories (r)
                </span>
                <NumberField
                  integer
                  value={setup.trajectories}
                  disabled={running}
                  label="Trajectories"
                  title="A whole number from 2 to 1000"
                  invalid={!(setup.trajectories >= 2 && setup.trajectories <= 1000)}
                  onChange={(trajectories) => setSetup({ ...setup, trajectories })}
                  className="w-[84px]"
                />
              </label>
              <label className="flex items-center justify-between gap-3">
                <span title="How far each move goes, as a fraction of the parameter's range">Step (fraction of the range)</span>
                <NumberField
                  value={setup.delta}
                  disabled={running}
                  label="Step"
                  title="A fraction between 0 and 1 (0.2: a fifth of the range)"
                  invalid={!(setup.delta > 0 && setup.delta < 1)}
                  onChange={(delta) => setSetup({ ...setup, delta })}
                  className="w-[84px]"
                />
              </label>
              <div className="space-y-1.5 border-t pt-3">
                <Fact label="SWAT+ runs" value={`${setup.trajectories} × (${setup.parameters.length} + 1) = ${runs}`} />
                <Fact label="At once" value={`${view.workers} runs`} />
                <Fact
                  label="Responses"
                  text
                  value={
                    view.gauges.length
                      ? `basin water balance, flow at ${view.gauges.length} gauge${view.gauges.length === 1 ? "" : "s"}`
                      : "basin water balance"
                  }
                />
              </div>
              <p className="text-[11.5px] leading-relaxed text-muted-foreground">
                The runs use the program, period and warm-up of{" "}
                <Link to="/run" className="text-primary underline-offset-2 hover:underline">
                  Run SWAT+
                </Link>
                . NSE, KGE and PBIAS are read at the gauges with observed flow, paired on{" "}
                <Link to="/#observed" className="text-primary underline-offset-2 hover:underline">
                  Home
                </Link>
                .
              </p>
              {issues.length ? (
                <ul className="space-y-0.5 text-[11.5px] text-amber-700 dark:text-amber-300">
                  {issues.map((issue) => (
                    <li key={issue}>{issue}</li>
                  ))}
                </ul>
              ) : !view.executable ? (
                <p className="text-[11.5px] text-amber-700 dark:text-amber-300">
                  Choose the SWAT+ program on Run SWAT+ first.
                </p>
              ) : null}
            </CardContent>
          </Card>
        </div>
      ) : !loadError ? (
        <Skeleton className="h-[360px] w-full rounded-xl" />
      ) : null}

      {shown !== "results" ? null : view?.result ? (
        <MorrisResult result={view.result} />
      ) : view ? (
        <Card className="shadow-card">
          <CardContent className="py-10 text-center text-[12.5px] text-muted-foreground">
            No analysis has run in this project yet. Its Morris screening shows here when it ends.
          </CardContent>
        </Card>
      ) : null}

      {picking && setup ? (
        <ParameterPickerDialog
          title="Add parameters · sensitivity analysis"
          present={new Set(setup.parameters.map((p) => p.name))}
          onAdd={(chosen) => {
            const present = new Set(setup.parameters.map((p) => p.name));
            const added = chosen.filter((c) => !present.has(c.name)).map(fromCatalog);
            setSetup({ ...setup, parameters: [...setup.parameters, ...added] });
          }}
          onClose={() => setPicking(false)}
        />
      ) : null}
    </div>
  );
}

function Fact({ label, value, text = false }: { label: string; value: string; text?: boolean }) {
  return (
    <div className="flex items-baseline justify-between gap-3">
      <span className="shrink-0 text-muted-foreground">{label}</span>
      <span className={cn("text-right", text ? "text-[12px]" : "font-mono text-[12px] tabular-nums")}>{value}</span>
    </div>
  );
}

function ParameterRow({
  p,
  disabled,
  onPatch,
  onRemove,
}: {
  p: ScreeningParameter;
  disabled: boolean;
  onPatch: (change: Partial<ScreeningParameter>) => void;
  onRemove: () => void;
}) {
  const note = PARAMETER_NOTE[p.name];
  const invalid = !(p.min < p.max);
  const outside =
    p.change === "absval" && p.absMin !== null && p.absMax !== null && (p.min < p.absMin || p.max > p.absMax);
  const legal = legalRangeNote(p);
  return (
    <tr className="border-b last:border-0">
      <td className="py-1.5 pr-3">
        <span
          title={note}
          className={cn(
            "font-mono text-[12px]",
            note && "cursor-help underline decoration-muted-foreground/40 decoration-dotted underline-offset-4"
          )}
        >
          {p.key}
        </span>
        {p.name !== p.key ? <span className="ml-1.5 font-mono text-[11px] text-muted-foreground">({p.name})</span> : null}
      </td>
      <td className="whitespace-nowrap py-1.5 pr-3 text-[12px] text-muted-foreground">{objectLabel(p.objType)}</td>
      <td className="py-1.5 pr-3">
        <select
          value={p.change}
          disabled={disabled}
          onChange={(e) => onPatch({ change: e.target.value as ChangeType })}
          className="h-7 rounded-md border border-input bg-background px-1.5 text-[12px]"
          aria-label={`How ${p.key} is changed`}
          title={CHANGE_LABEL[p.change]}
        >
          {Object.entries(CHANGE_LABEL).map(([value, label]) => (
            <option key={value} value={value} title={label}>
              {value}
            </option>
          ))}
        </select>
      </td>
      <td className="py-1.5 pr-3">
        <div className="flex items-center gap-1.5 whitespace-nowrap">
          <NumberField
            value={p.min}
            disabled={disabled}
            label={`Lowest ${p.key}`}
            title={legal}
            invalid={invalid}
            onChange={(min) => onPatch({ min })}
            className="w-[84px]"
          />
          <span className="text-muted-foreground">to</span>
          <NumberField
            value={p.max}
            disabled={disabled}
            label={`Highest ${p.key}`}
            title={legal}
            invalid={invalid}
            onChange={(max) => onPatch({ max })}
            className="w-[84px]"
          />
          <span className="w-3 text-[11.5px] text-muted-foreground">{p.change === "pctchg" ? "%" : ""}</span>
        </div>
        {outside ? (
          <div className="mt-0.5 text-[11px] text-amber-700 dark:text-amber-300">
            outside the legal range, {compact(p.absMin ?? 0)} to {compact(p.absMax ?? 0)}
          </div>
        ) : null}
      </td>
      <td className="py-1.5 text-right">
        <button
          type="button"
          onClick={onRemove}
          disabled={disabled}
          className="text-muted-foreground hover:text-foreground disabled:opacity-40"
          aria-label={`Remove ${p.key}`}
          title="Remove"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      </td>
    </tr>
  );
}

function elapsed(job: ScreeningJob): string {
  if (!job.startedAt) return "";
  const end = job.finishedAt ? Date.parse(job.finishedAt) : Date.now();
  const seconds = Math.max(0, Math.round((end - Date.parse(job.startedAt)) / 1000));
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = seconds % 60;
  return h ? `${h} h ${m} min` : m ? `${m} min ${s} s` : `${s} s`;
}

function JobProgress({ job }: { job: ScreeningJob }) {
  const fraction = job.total ? job.done / job.total : 0;
  return (
    <Card className="shadow-card">
      <CardContent className="space-y-2 p-4">
        <div className="flex items-center justify-between gap-3 text-[13px]">
          <div className="flex items-center gap-2 font-medium">
            {job.state === "running" ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin text-primary" />
                Running the screening · {job.done} of {job.total} runs
              </>
            ) : job.state === "done" ? (
              <>
                <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                Screening finished in {elapsed(job)} · {job.ok} of {job.total} runs ok
              </>
            ) : job.state === "stopped" ? (
              <>
                <Square className="h-4 w-4 text-muted-foreground" />
                Stopped after {job.done} of {job.total} runs; running it again resumes
              </>
            ) : (
              <>
                <XCircle className="h-4 w-4 text-destructive" />
                The screening stopped with an error
              </>
            )}
          </div>
          {job.state === "running" ? (
            <span className="font-mono text-[12px] tabular-nums text-muted-foreground">{elapsed(job)}</span>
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
        {job.error ? <p className="text-[12px] text-destructive">{job.error}</p> : null}
        {job.folder ? <p className="font-mono text-[11px] text-muted-foreground">{job.folder}</p> : null}
      </CardContent>
    </Card>
  );
}

type Point = { x: number; y: number; name: string; group: string };

// The plot area in pixels, about: labels are placed in data space with it.
const PLOT_W = 700;
const PLOT_H = 360;
const LABEL_H = 13;

/** How far each point's label moves up or down (px) to keep clear of the others. */
function labelShifts(points: Point[]): Map<string, number> {
  const xMax = Math.max(...points.map((p) => p.x), 1e-12) * 1.05;
  const yMax = Math.max(...points.map((p) => p.y), 1e-12) * 1.05;
  const placed: { left: number; right: number; mid: number }[] = [];
  const shifts = new Map<string, number>();
  for (const p of [...points].sort((a, b) => b.y - a.y)) {
    const left = (p.x / xMax) * PLOT_W + 8;
    const right = left + p.name.length * 6.6;
    const mid = (1 - p.y / yMax) * PLOT_H;
    const clear = (dy: number) =>
      placed.every((q) => q.right < left || q.left > right || Math.abs(q.mid - (mid + dy)) >= LABEL_H);
    const tries = [0, LABEL_H, -LABEL_H, 2 * LABEL_H, -2 * LABEL_H, 3 * LABEL_H, -3 * LABEL_H];
    const dy = tries.find(clear) ?? 0;
    placed.push({ left, right, mid: mid + dy });
    shifts.set(p.name, dy);
  }
  return shifts;
}

function PointLabel({ viewBox, value, shifts }: LabelProps & { shifts: Map<string, number> }) {
  const box = (viewBox ?? {}) as { x?: number; y?: number; width?: number; height?: number };
  if (box.x === undefined || box.y === undefined) return null;
  const name = String(value ?? "");
  const x = box.x + (box.width ?? 0) + 6;
  const y = box.y + (box.height ?? 0) / 2 + (shifts.get(name) ?? 0);
  return (
    <text x={x} y={y} dominantBaseline="central" fontSize={11} fill="hsl(var(--foreground))">
      {name}
    </text>
  );
}

function MorrisResult({ result }: { result: ScreeningResult }) {
  const [picked, setPicked] = useState<string | null>(null);
  const response = result.responses.find((r) => r.id === picked) ?? result.responses[0] ?? null;
  const groups = useMemo(() => {
    const byLabel = new Map<string, typeof result.responses>();
    for (const r of result.responses) byLabel.set(r.groupLabel, [...(byLabel.get(r.groupLabel) ?? []), r]);
    return [...byLabel.entries()];
  }, [result]);
  const rows = useMemo(
    () =>
      result.indices
        .filter((i) => i.response === response?.id && i.muStar !== null)
        .sort((a, b) => (b.muStar ?? 0) - (a.muStar ?? 0)),
    [result, response]
  );
  const points: Point[] = useMemo(
    () => rows.map((i) => ({ x: i.muStar ?? 0, y: i.sigma ?? 0, name: i.parameter, group: i.group ?? LOW })),
    [rows]
  );
  const mean = (xs: number[]) => (xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : 0);
  const muCut = mean(points.map((p) => p.x));
  const sigmaCut = mean(points.map((p) => p.y));
  const unit = response?.unit ? ` (${response.unit})` : "";
  const tick = { fontSize: 11, fill: "hsl(var(--muted-foreground))" };
  const shifts = useMemo(() => labelShifts(points), [points]);
  const when = new Date(result.finishedAt);

  return (
    <Card className="shadow-card">
      <CardHeader className="pb-2">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <CardTitle className="text-[14px] font-semibold">Morris screening</CardTitle>
            <div className="text-[11.5px] text-muted-foreground">
              μ*: how much a parameter moves the response (mean absolute effect over a whole range); σ: how
              much that effect changes with the other parameters. Dashed lines: the means, which set the classes.
            </div>
          </div>
          <label className="flex items-center gap-2 text-[12px]">
            <span className="text-muted-foreground">Response</span>
            <select
              value={response?.id ?? ""}
              onChange={(e) => setPicked(e.target.value)}
              className="h-8 max-w-[320px] rounded-md border border-input bg-background px-2 text-[12.5px]"
            >
              {groups.map(([label, items]) => (
                <optgroup key={label} label={label}>
                  {items.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.label}
                      {r.unit ? ` (${r.unit})` : ""}
                    </option>
                  ))}
                </optgroup>
              ))}
            </select>
          </label>
        </div>
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
          <div className="h-[420px] min-w-0 lg:col-span-2">
            <ResponsiveContainer width="100%" height="100%">
              <ScatterChart margin={{ top: 16, right: 28, bottom: 28, left: 8 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="hsl(var(--chart-grid))" />
                <XAxis
                  type="number"
                  dataKey="x"
                  name="μ*"
                  tick={tick}
                  tickLine={false}
                  tickFormatter={(v: number) => compact(v)}
                  label={{ value: `μ*${unit}`, position: "insideBottom", offset: -16, fontSize: 12, fill: "hsl(var(--muted-foreground))" }}
                />
                <YAxis
                  type="number"
                  dataKey="y"
                  name="σ"
                  tick={tick}
                  tickLine={false}
                  width={56}
                  tickFormatter={(v: number) => compact(v)}
                  label={{ value: `σ${unit}`, angle: -90, position: "insideLeft", offset: 4, fontSize: 12, fill: "hsl(var(--muted-foreground))" }}
                />
                <ZAxis range={[70, 70]} />
                <ReferenceLine x={muCut} stroke="hsl(var(--muted-foreground))" strokeDasharray="4 4" strokeOpacity={0.6} />
                <ReferenceLine y={sigmaCut} stroke="hsl(var(--muted-foreground))" strokeDasharray="4 4" strokeOpacity={0.6} />
                <RTooltip cursor={{ strokeDasharray: "3 3" }} content={<PointTooltip unit={response?.unit ?? null} />} />
                {CLASSES.map((c) => (
                  <Scatter
                    key={c.group}
                    name={c.label}
                    data={points.filter((p) => p.group === c.group)}
                    fill={c.color}
                    shape={c.shape}
                    stroke="hsl(var(--card))"
                    strokeWidth={2}
                    isAnimationActive={false}
                  >
                    <LabelList dataKey="name" content={(props: LabelProps) => <PointLabel {...props} shifts={shifts} />} />
                  </Scatter>
                ))}
              </ScatterChart>
            </ResponsiveContainer>
          </div>
          <div className="min-w-0">
            <table className="w-full text-left text-[12px]">
              <thead>
                <tr className="border-b text-[11px] uppercase tracking-[0.1em] text-muted-foreground">
                  <th className="py-1.5 pr-2 font-medium">Parameter</th>
                  <th className="py-1.5 pr-2 text-right font-medium normal-case">μ*</th>
                  <th className="py-1.5 pr-2 text-right font-medium normal-case">σ</th>
                  <th className="py-1.5 font-medium">Class</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((i) => (
                  <IndexRow key={i.parameter} index={i} />
                ))}
              </tbody>
            </table>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-x-5 gap-y-1 text-[11.5px] text-muted-foreground">
          {CLASSES.map((c) => (
            <span key={c.group} className="inline-flex items-center gap-1.5">
              <ClassMark group={c.group} />
              {c.label}
            </span>
          ))}
        </div>
        <div className="border-t pt-2 text-[11.5px] text-muted-foreground">
          Finished {when.toLocaleString()} · {result.ok} of {result.runs} runs ok · r = {result.trajectories}, step{" "}
          {formatNumber(result.delta, 2)}. Tables (CSV) in{" "}
          <span className="font-mono text-[11px] text-foreground">{result.folder}</span>: parameters, design (the
          trajectories), runs (parameter values and responses of each run), effects and morris (μ*, σ and class).
        </div>
      </CardContent>
    </Card>
  );
}

function ClassMark({ group }: { group: string }) {
  const c = CLASSES.find((k) => k.group === group) ?? CLASSES[2];
  return c.shape === "diamond" ? (
    <span className="inline-block h-2 w-2 rotate-45" style={{ backgroundColor: c.color }} />
  ) : (
    <span className="inline-block h-2 w-2 rounded-full" style={{ backgroundColor: c.color }} />
  );
}

function IndexRow({ index }: { index: ScreeningIndex }) {
  const c = CLASSES.find((k) => k.group === index.group) ?? CLASSES[2];
  return (
    <tr className="border-b last:border-0">
      <td className="py-1 pr-2 font-mono">{index.parameter}</td>
      <td className="py-1 pr-2 text-right font-mono tabular-nums">{index.muStar === null ? "–" : compact(index.muStar)}</td>
      <td className="py-1 pr-2 text-right font-mono tabular-nums">{index.sigma === null ? "–" : compact(index.sigma)}</td>
      <td className="py-1">
        <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
          <ClassMark group={c.group} />
          {c.group === HIGH_INTERACTION ? "High + interaction" : c.group === HIGH ? "High" : "Low"}
        </span>
      </td>
    </tr>
  );
}

function PointTooltip({
  active,
  payload,
  unit,
}: {
  active?: boolean;
  payload?: { payload: Point }[];
  unit: string | null;
}) {
  if (!active || !payload?.length) return null;
  const p = payload[0].payload;
  const suffix = unit ? ` ${unit}` : "";
  return (
    <div className="rounded-lg border bg-popover/97 px-3 py-2 text-xs shadow-pop backdrop-blur">
      <div className="mb-1 font-mono text-[11px] font-medium">{p.name}</div>
      <div className="flex items-center gap-1.5 text-muted-foreground">
        <ClassMark group={p.group} />
        {CLASSES.find((c) => c.group === p.group)?.label}
      </div>
      <div className="mt-1 font-mono tabular-nums">
        μ* {compact(p.x)}
        {suffix} · σ {compact(p.y)}
        {suffix}
      </div>
    </div>
  );
}
