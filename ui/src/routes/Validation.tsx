import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip as RTooltip,
  XAxis,
  YAxis,
} from "recharts";
import { CheckCircle2, Loader2, Play, Square, TriangleAlert, XCircle } from "lucide-react";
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
import ChartTooltip from "@/components/ChartTooltip";
import EndpointPlaceholder from "@/components/EndpointPlaceholder";
import NumberField from "@/components/NumberField";
import { Badge } from "@/components/ui/badge";
import { classBadgeVariant, classify, classLabel, overallClass } from "@/lib/moriasi";
import { getValidation, getValidationJob, startValidation, stopValidation } from "@/lib/client";
import type {
  ValidationJob,
  ValidationMetrics,
  ValidationPeriod,
  ValidationRange,
  ValidationResult,
  ValidationView,
} from "@/lib/types";
import { dataOf, useEndpoint } from "@/lib/useEndpoint";
import { cn, formatNumber } from "@/lib/utils";

// The Validation tab: the accepted parameter sets of a finished calibration
// run over years the calibration did not compare (a split-sample check of
// the ensemble), and how well they still fit at each station. Every
// accepted set runs; the results keep the band of the sets, not one run.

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

const year = (iso: string) => Number(iso.slice(0, 4));

export default function Validation() {
  const [reload, setReload] = useState(0);
  const state = useEndpoint(() => getValidation(), String(reload));
  const view = dataOf(state);
  const [calibration, setCalibration] = useState<string | null>(null);
  const [period, setPeriod] = useState<ValidationPeriod | null>(null);
  const [stations, setStations] = useState<string[]>([]);
  const [job, setJob] = useState<ValidationJob | null>(null);
  const [shown, setShown] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const poll = useRef<number | null>(null);

  // The setup's proposal, once loaded (the user's choices stay after a reload).
  useEffect(() => {
    if (!view) return;
    setCalibration((c) => c ?? view.setup.calibration);
    setPeriod((p) => p ?? view.setup.period);
    setStations((s) => (s.length ? s : view.setup.stations.map((x) => x.code)));
    setJob(view.job);
    setShown((r) => r ?? view.results[0]?.id ?? null);
  }, [view]);

  const running = job?.state === "running";
  useEffect(() => {
    if (!running) return;
    poll.current = window.setInterval(() => {
      getValidationJob().then((next) => {
        setJob(next);
        if (next.state !== "running") {
          setShown(next.folder);
          setReload((n) => n + 1);
        }
      }, () => undefined);
    }, 1000);
    return () => {
      if (poll.current !== null) window.clearInterval(poll.current);
    };
  }, [running]);

  if (!view) {
    return (
      <div className="mx-auto max-w-[1280px] space-y-6">
        <Header />
        <EndpointPlaceholder state={state} label="Validation" skeleton={<Skeleton className="h-[420px] w-full" />} />
      </div>
    );
  }

  const chosen = view.setup.calibrations.find((c) => c.id === calibration) ?? null;
  const problems = periodProblems(view, period, chosen);
  const blocked =
    (!chosen && "Finish a calibration on the Calibration screen first.") ||
    (!view.setup.executable && "Choose the SWAT+ program on the Run screen first.") ||
    problems.errors[0] ||
    (!stations.length && "Choose at least one station.") ||
    null;

  const start = async () => {
    if (!chosen || !period || blocked) return;
    setError(null);
    try {
      setJob(await startValidation({ calibration: chosen.id, period, stations }));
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

  const result = view.results.find((r) => r.id === shown) ?? view.results[0] ?? null;

  return (
    <div className="mx-auto max-w-[1280px] space-y-6">
      <Header
        actions={
          running ? (
            <Button variant="outline" className="gap-1.5" onClick={() => void stop()}>
              <Square className="h-3.5 w-3.5" />
              Stop
            </Button>
          ) : (
            <Button className="gap-1.5" onClick={() => void start()} disabled={Boolean(blocked)} title={blocked ?? undefined}>
              <Play className="h-3.5 w-3.5" />
              {chosen ? `Validate ${chosen.acceptedSets} sets` : "Validate"}
            </Button>
          )
        }
      />

      {error ? <p className="text-[12.5px] text-destructive">{error}</p> : null}
      {job && job.state !== "idle" && job.state !== "done" ? <JobProgress job={job} /> : null}

      <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
        <Card className="min-w-0 shadow-card">
          <CardHeader className="pb-2">
            <StepTitle n={1}>Calibration</StepTitle>
            <div className="text-[11.5px] text-muted-foreground">
              The accepted sets of its last block are the ones validated.
            </div>
          </CardHeader>
          <CardContent className="space-y-1.5">
            {view.setup.calibrations.length ? (
              view.setup.calibrations.map((c) => (
                <button
                  key={c.id}
                  type="button"
                  onClick={() => setCalibration(c.id)}
                  disabled={running}
                  className={cn(
                    "w-full rounded-md border px-3 py-2 text-left transition-colors hover:bg-accent/60",
                    calibration === c.id && "border-primary/60 bg-primary/5"
                  )}
                >
                  <div className="flex items-baseline justify-between gap-2">
                    <span className="text-[13px] font-medium">{c.label}</span>
                    <span className="font-mono text-[11px] text-muted-foreground">{c.id}</span>
                  </div>
                  <div className="mt-0.5 text-[11.5px] text-muted-foreground">
                    {c.acceptedSets} accepted sets · calibrated {year(c.window.start)} to {year(c.window.end)}
                  </div>
                </button>
              ))
            ) : (
              <p className="text-[12.5px] text-muted-foreground">
                No finished calibration yet. Run one on the{" "}
                <Link to="/calibration" className="text-primary underline-offset-2 hover:underline">
                  Calibration
                </Link>{" "}
                screen; its accepted sets show here.
              </p>
            )}
          </CardContent>
        </Card>

        <Card className="min-w-0 shadow-card">
          <CardHeader className="pb-2">
            <StepTitle n={2}>Period</StepTitle>
            <div className="text-[11.5px] text-muted-foreground">
              Years the calibration did not use. The warm-up years run first and are not compared.
            </div>
          </CardHeader>
          <CardContent className="space-y-3 text-[12.5px]">
            {period ? (
              <>
                <div className="grid grid-cols-3 gap-2">
                  {(
                    [
                      ["First year", "firstYear"],
                      ["Last year", "lastYear"],
                      ["Warm-up years", "warmupYears"],
                    ] as const
                  ).map(([label, key]) => (
                    <div key={key} className="space-y-1">
                      <div className="text-[11px] text-muted-foreground">{label}</div>
                      <NumberField
                        label={label}
                        integer
                        value={period[key]}
                        onChange={(v) => setPeriod({ ...period, [key]: v })}
                        disabled={running}
                        invalid={key !== "warmupYears" && problems.errors.length > 0}
                      />
                    </div>
                  ))}
                </div>
                <div className="text-muted-foreground">
                  Compared:{" "}
                  <span className="font-medium text-foreground">
                    {period.firstYear + period.warmupYears} to {period.lastYear}
                  </span>
                  {view.setup.simulated ? (
                    <>
                      {" "}
                      · the weather covers {year(view.setup.simulated.start)} to {year(view.setup.simulated.end)}
                    </>
                  ) : null}
                </div>
                {[...problems.errors, ...problems.warnings].map((p) => (
                  <div key={p} className="flex items-start gap-1.5 text-[12px] text-amber-700 dark:text-amber-300">
                    <TriangleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                    {p}
                  </div>
                ))}
              </>
            ) : null}
          </CardContent>
        </Card>

        <Card className="min-w-0 shadow-card">
          <CardHeader className="pb-2">
            <StepTitle n={3}>Stations</StepTitle>
            <div className="text-[11.5px] text-muted-foreground">
              The calibration&apos;s fit stations, with the share of days observed in the period.
            </div>
          </CardHeader>
          <CardContent className="space-y-1">
            {view.setup.stations.map((s) => (
              <label key={s.code} className="flex cursor-pointer items-center gap-2.5 rounded-md px-1.5 py-1 hover:bg-accent/60">
                <input
                  type="checkbox"
                  checked={stations.includes(s.code)}
                  disabled={running}
                  onChange={(e) =>
                    setStations((now) => (e.target.checked ? [...now, s.code] : now.filter((c) => c !== s.code)))
                  }
                />
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-[12.5px] font-medium">{s.name}</span>
                  <span className="block font-mono text-[10.5px] text-muted-foreground">
                    {s.code} · cha{String(s.channelId).padStart(3, "0")}
                  </span>
                </span>
                <span
                  className={cn(
                    "font-mono text-[11px] tabular-nums",
                    s.coverage < 0.7 ? "text-amber-700 dark:text-amber-300" : "text-muted-foreground"
                  )}
                  title="Share of the compared days with observed flow"
                >
                  {Math.round(s.coverage * 100)}%
                </span>
              </label>
            ))}
          </CardContent>
        </Card>
      </div>

      {result ? (
        <Results
          result={result}
          results={view.results}
          onShow={setShown}
          label={view.setup.calibrations.find((c) => c.id === result.calibration)?.label ?? result.calibration}
        />
      ) : (
        <Card className="shadow-card">
          <CardContent className="py-10 text-center text-[12.5px] text-muted-foreground">
            No validation yet. Choose the calibration, the period and the stations, then Validate.
          </CardContent>
        </Card>
      )}
    </div>
  );
}

function Header({ actions }: { actions?: React.ReactNode }) {
  return (
    <PageHeader
      overline="Step 4 of 5"
      title="Validation"
      desc="Runs the accepted parameter sets of a calibration over years it did not use, and shows how well they still fit."
      actions={actions}
    />
  );
}

function periodProblems(
  view: ValidationView,
  period: ValidationPeriod | null,
  chosen: ValidationView["setup"]["calibrations"][number] | null
): { errors: string[]; warnings: string[] } {
  const errors: string[] = [];
  const warnings: string[] = [];
  if (!period) return { errors, warnings };
  const compared = period.firstYear + period.warmupYears;
  if (compared > period.lastYear) errors.push("The period has no year left after the warm-up.");
  const simulated = view.setup.simulated;
  if (simulated && (period.firstYear < year(simulated.start) || period.lastYear > year(simulated.end))) {
    errors.push(`The weather covers ${year(simulated.start)} to ${year(simulated.end)} only.`);
  }
  if (chosen && compared <= year(chosen.window.end) && period.lastYear >= year(chosen.window.start)) {
    warnings.push(
      `The compared years overlap the calibration's (${year(chosen.window.start)} to ${year(chosen.window.end)}): a validation needs years the calibration did not use.`
    );
  }
  if (period.warmupYears < 1) warnings.push("Without a warm-up year the first months start from the initial storages.");
  return { errors, warnings };
}

function JobProgress({ job }: { job: ValidationJob }) {
  const fraction = job.total ? job.done / job.total : 0;
  return (
    <Card className="shadow-card">
      <CardContent className="space-y-2 p-4">
        <div className="flex items-center justify-between gap-3 text-[13px]">
          <div className="flex items-center gap-2 font-medium">
            {job.state === "running" ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin text-primary" />
                Validating · {job.done} of {job.total} sets
              </>
            ) : job.state === "stopped" ? (
              <>
                <Square className="h-4 w-4 text-muted-foreground" />
                Stopped after {job.done} of {job.total} sets: Validate again resumes it
              </>
            ) : (
              <>
                <XCircle className="h-4 w-4 text-destructive" />
                The validation stopped with an error
              </>
            )}
          </div>
          {job.folder ? <span className="font-mono text-[11.5px] text-muted-foreground">{job.folder}</span> : null}
        </div>
        <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
          <div className="h-full bg-primary transition-[width]" style={{ width: `${Math.round(fraction * 100)}%` }} />
        </div>
        {job.message ? <p className="text-[12px] text-destructive">{job.message}</p> : null}
      </CardContent>
    </Card>
  );
}

const METRICS: { key: "nse" | "kge" | "pbias" | "r2"; label: string; digits: number }[] = [
  { key: "nse", label: "NSE", digits: 2 },
  { key: "kge", label: "KGE", digits: 2 },
  { key: "pbias", label: "PBIAS %", digits: 1 },
  { key: "r2", label: "R²", digits: 2 },
];

function fmt(value: number | null, digits: number): string {
  return value === null ? "–" : formatNumber(value, digits);
}

function Results({
  result,
  results,
  onShow,
  label,
}: {
  result: ValidationResult;
  results: ValidationResult[];
  onShow: (id: string) => void;
  label: string;
}) {
  const [station, setStation] = useState<string>(result.gauges[0]?.code ?? "");
  useEffect(() => setStation(result.gauges[0]?.code ?? ""), [result.id]);
  const share = result.ok ? result.accepted / result.ok : 0;
  const points = result.hydrographs[station] ?? [];
  const chart = useMemo(() => points.map((p) => ({ ...p, band: [p.low, p.high] as [number, number] })), [points]);
  const compared = `${result.period.firstYear + result.period.warmupYears} to ${result.period.lastYear}`;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-[15px] font-semibold">Results</h2>
        {results.length > 1 ? (
          <select
            value={result.id}
            onChange={(e) => onShow(e.target.value)}
            className="h-8 rounded-md border border-input bg-background px-2 text-[12.5px]"
            aria-label="Validation shown"
          >
            {results.map((r) => (
              <option key={r.id} value={r.id}>
                {r.id} · {r.calibration} · {r.period.firstYear + r.period.warmupYears} to {r.period.lastYear}
              </option>
            ))}
          </select>
        ) : (
          <span className="font-mono text-[11.5px] text-muted-foreground">{result.id}</span>
        )}
      </div>

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Kpi label="Sets run" value={`${result.ok} of ${result.sets}`} note="ended without an error" />
        <Kpi
          label="Still accepted"
          value={`${result.accepted} of ${result.ok}`}
          note={`${Math.round(share * 100)}% within the calibration's tolerances`}
          tone={share >= 0.7 ? "good" : share >= 0.4 ? "fair" : "poor"}
        />
        <Kpi label="Years compared" value={compared} note={`${result.period.warmupYears} warm-up years before`} />
        <Kpi label="Calibration" value={label} note={result.calibration} />
      </div>

      <Card className="shadow-card">
        <CardHeader className="pb-2">
          <CardTitle className="text-[14px] font-semibold">Fit at the stations</CardTitle>
          <div className="text-[11.5px] text-muted-foreground">
            Monthly flow. Per metric: the median over the accepted sets in the validation years, their range below,
            and the calibration&apos;s median beside it. Rating: the weakest Moriasi et al. (2015) class of the medians.
          </div>
        </CardHeader>
        <CardContent className="p-0">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="pl-5">Station</TableHead>
                {METRICS.map((m) => (
                  <TableHead key={m.key} className="text-right">
                    {m.label}
                  </TableHead>
                ))}
                <TableHead className="pr-5 text-right">Rating</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {result.gauges.map((g) => {
                const rating = overallClass(
                  METRICS.map((m) => (g[m.key].median === null ? null : classify(g[m.key].median!, m.key)))
                );
                return (
                  <TableRow
                    key={g.code}
                    onClick={() => setStation(g.code)}
                    className={cn("cursor-pointer", station === g.code && "bg-primary/5")}
                  >
                    <TableCell className="pl-5">
                      <div className="text-[12.5px] font-medium">{g.name}</div>
                      <div className="font-mono text-[10.5px] text-muted-foreground">
                        {g.code} · cha{String(g.channelId).padStart(3, "0")}
                      </div>
                    </TableCell>
                    {METRICS.map((m) => (
                      <MetricCell key={m.key} range={g[m.key]} calibration={g.calibration} metric={m} />
                    ))}
                    <TableCell className="pr-5 text-right">
                      <Badge variant={classBadgeVariant(rating)}>{classLabel(rating)}</Badge>
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </CardContent>
      </Card>

      <Card className="shadow-card">
        <CardHeader className="pb-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <CardTitle className="text-[14px] font-semibold">
              Monthly flow at {result.gauges.find((g) => g.code === station)?.name ?? station}
            </CardTitle>
            <div className="flex flex-wrap gap-1">
              {result.gauges.map((g) => (
                <Button
                  key={g.code}
                  size="sm"
                  variant={station === g.code ? "default" : "outline"}
                  className="h-7 px-2 text-[12px]"
                  onClick={() => setStation(g.code)}
                >
                  {g.name}
                </Button>
              ))}
            </div>
          </div>
          <div className="text-[11.5px] text-muted-foreground">
            The band spans the accepted sets (lowest to highest), the line is their median.
          </div>
        </CardHeader>
        <CardContent>
          <div className="h-[300px]">
            <ResponsiveContainer width="100%" height="100%">
              <ComposedChart data={chart} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
                <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="hsl(var(--chart-grid))" />
                <XAxis
                  dataKey="date"
                  tickLine={false}
                  axisLine={false}
                  tick={{ fontSize: 11, fill: "hsl(var(--muted-foreground))" }}
                  minTickGap={48}
                />
                <YAxis
                  tickLine={false}
                  axisLine={false}
                  tick={{ fontSize: 11, fill: "hsl(var(--muted-foreground))" }}
                  width={44}
                />
                <RTooltip content={<ChartTooltip formatter={(v) => `${formatNumber(v, 1)} m³/s`} />} />
                <Area
                  type="monotone"
                  dataKey="band"
                  stroke="none"
                  fill="hsl(var(--primary))"
                  fillOpacity={0.15}
                  name="Accepted sets"
                  isAnimationActive={false}
                />
                <Line
                  type="monotone"
                  dataKey="median"
                  stroke="hsl(var(--primary))"
                  strokeWidth={1.5}
                  dot={false}
                  name="Median of the sets"
                  isAnimationActive={false}
                />
                <Line
                  type="monotone"
                  dataKey="observed"
                  stroke="hsl(var(--chart-2))"
                  strokeWidth={1.4}
                  dot={false}
                  connectNulls={false}
                  name="Observed"
                  isAnimationActive={false}
                />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
          <div className="mt-3 flex items-center gap-4 text-[11px] text-muted-foreground">
            <Swatch className="bg-primary/20" label="Accepted sets (range)" />
            <Swatch className="bg-primary" label="Median of the sets" />
            <Swatch className="bg-[hsl(var(--chart-2))]" label="Observed" />
          </div>
        </CardContent>
      </Card>
    </div>
  );
}

function MetricCell({
  range,
  calibration,
  metric,
}: {
  range: ValidationRange;
  calibration: ValidationMetrics;
  metric: (typeof METRICS)[number];
}) {
  const cal = calibration[metric.key];
  return (
    <TableCell className="text-right align-top">
      <div className="font-mono text-[12.5px] tabular-nums">
        {fmt(range.median, metric.digits)}
        <span className="ml-1.5 text-[10.5px] text-muted-foreground" title="The calibration's median">
          (cal {fmt(cal, metric.digits)})
        </span>
      </div>
      <div className="font-mono text-[10.5px] tabular-nums text-muted-foreground">
        {fmt(range.min, metric.digits)} to {fmt(range.max, metric.digits)}
      </div>
    </TableCell>
  );
}

function Kpi({
  label,
  value,
  note,
  tone,
}: {
  label: string;
  value: string;
  note?: string;
  tone?: "good" | "fair" | "poor";
}) {
  return (
    <Card className="shadow-card">
      <CardContent className="space-y-1 p-4">
        <div className="text-[10.5px] font-medium uppercase tracking-[0.14em] text-muted-foreground">{label}</div>
        <div className="flex items-center gap-1.5 text-[18px] font-semibold tracking-tight">
          {tone === "good" ? <CheckCircle2 className="h-4 w-4 text-emerald-600" /> : null}
          {tone === "poor" ? <TriangleAlert className="h-4 w-4 text-amber-600" /> : null}
          {value}
        </div>
        {note ? <div className="text-[11.5px] text-muted-foreground">{note}</div> : null}
      </CardContent>
    </Card>
  );
}

function Swatch({ className, label }: { className: string; label: string }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <span className={cn("h-2.5 w-2.5 rounded-sm", className)} />
      {label}
    </span>
  );
}
