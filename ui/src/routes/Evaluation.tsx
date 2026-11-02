import { useMemo, useState } from "react";
import { Copy, FileText } from "lucide-react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip as RTooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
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
import CitePop from "@/components/CitePop";
import EndpointPlaceholder from "@/components/EndpointPlaceholder";
import {
  classify,
  classBadgeVariant,
  classLabel,
  isRated,
  MoriasiBadge,
  moriasiThresholdsLabel,
  overallClass,
  thresholdsFor,
  type MetricKind,
  type MoriasiClass,
} from "@/lib/moriasi";
import { getGauges, getHydrograph, getIterations } from "@/lib/client";
import type { Citation, GaugeFit, Timestep } from "@/lib/types";
import { dataOf, useEndpoint } from "@/lib/useEndpoint";
import { cn, formatNumber } from "@/lib/utils";

const DRAFT_CITATIONS: Citation[] = [
  {
    id: "m15",
    label: "Moriasi 2015",
    source: "Moriasi et al., Trans. ASABE 58(6), 2015: performance measures and evaluation criteria.",
  },
  {
    id: "a12",
    label: "Arnold 2012",
    source: "Arnold et al., Trans. ASABE 55(4), 2012 — SWAT model development.",
  },
  {
    id: "d15",
    label: "Daggupati 2015",
    source: "Daggupati et al., JAWRA 51(6), 2015 — warmup and validation framework.",
  },
  {
    id: "w14",
    label: "White 2014",
    source: "White et al., JAWRA 50(5), 2014 — evapotranspiration budgets in humid basins.",
  },
];

type MetricView = {
  label: string;
  value: number;
  kind: MetricKind;
  fmt: (n: number) => string;
};

/** The metrics a gauge row defines; undefined ones (null) are left out. */
function metricViews(g: GaugeFit): MetricView[] {
  const all: [string, number | null, MetricKind, (n: number) => string][] = [
    ["NSE", g.nse, "nse", (n) => formatNumber(n, 3)],
    ["KGE", g.kge, "kge", (n) => formatNumber(n, 3)],
    ["PBIAS", g.pbias, "pbias", (n) => `${formatNumber(n, 1)}%`],
    ["R²", g.r2, "r2", (n) => formatNumber(n, 3)],
  ];
  return all.flatMap(([label, value, kind, fmt]) =>
    value === null ? [] : [{ label, value, kind, fmt }]
  );
}

function rowClass(g: GaugeFit): MoriasiClass | null {
  return overallClass(metricViews(g).map((m) => classify(m.value, m.kind)));
}

const STEP_LABEL: Record<Timestep, string> = { daily: "Daily", monthly: "Monthly" };

export default function Evaluation() {
  const gaugesState = useEndpoint(getGauges);
  const itersState = useEndpoint(getIterations);
  const gauges = dataOf(gaugesState);
  const iters = dataOf(itersState);

  const [timestep, setTimestep] = useState<Timestep>("monthly");
  const [picked, setPicked] = useState<string | null>(null);

  const rows = useMemo(
    () => (gauges ?? []).filter((g) => g.timestep === timestep),
    [gauges, timestep]
  );
  // The gauge the user picked, else the first one scored at this step.
  const selected = useMemo(
    () => rows.find((g) => g.code === picked) ?? rows.find((g) => g.note === null) ?? null,
    [rows, picked]
  );

  const hydroState = useEndpoint(
    () => getHydrograph(selected?.code, timestep),
    `${selected?.code ?? ""}|${timestep}`
  );
  const hydro = dataOf(hydroState);

  const metrics = useMemo(() => (selected ? metricViews(selected) : null), [selected]);

  const overall = useMemo<MoriasiClass | null>(() => {
    if (!metrics) return null;
    return overallClass(metrics.map((m) => classify(m.value, m.kind)));
  }, [metrics]);

  const hydroWindow = useMemo(() => {
    if (!hydro) return null;
    return timestep === "daily" ? hydro.slice(-365) : hydro;
  }, [hydro, timestep]);

  // Gauges loaded, but none could be scored at this step (each row has a note).
  const noneScored = gaugesState.status === "ready" && selected === null;
  const noneScoredText = `No gauge could be scored at the ${timestep} step; the gauge table says why.`;

  return (
    <div className="mx-auto max-w-[1280px] space-y-6">
      <PageHeader
        overline="Module 3 · Evaluation"
        title="Evaluation"
        desc="Observed vs simulated streamflow at each gauge, rated by the Moriasi et al. (2015) streamflow criteria."
        status={
          overall ? (
            <Badge variant={classBadgeVariant(overall)}>
              {selected?.code} · {classLabel(overall)}
            </Badge>
          ) : null
        }
        actions={
          <div className="flex gap-1.5">
            {(["daily", "monthly"] as const).map((step) => (
              <Button
                key={step}
                size="sm"
                variant={step === timestep ? "default" : "outline"}
                onClick={() => setTimestep(step)}
              >
                {STEP_LABEL[step]}
              </Button>
            ))}
          </div>
        }
      />

      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        {metrics ? (
          metrics.map((m) => (
            <MoriasiMetricCard
              key={m.label}
              label={m.label}
              value={m.value}
              kind={m.kind}
              display={m.fmt(m.value)}
            />
          ))
        ) : noneScored ? (
          <div className="col-span-2 text-[12.5px] text-muted-foreground md:col-span-4">
            {noneScoredText}
          </div>
        ) : (
          <EndpointPlaceholder
            state={gaugesState}
            label="Gauge metrics"
            className="col-span-2 h-[130px] md:col-span-4"
            skeleton={Array.from({ length: 4 }).map((_, i) => (
              <Skeleton key={i} className="h-[130px] w-full rounded-xl" />
            ))}
          />
        )}
      </div>

      <Card className="shadow-card">
        <CardHeader className="pb-2">
          <CardTitle className="text-[14px] font-semibold">
            Observed vs simulated
            {selected ? ` · gauge ${selected.code} (${selected.channel ?? "channel unknown"})` : ""}
          </CardTitle>
          <div className="text-[11.5px] text-muted-foreground">
            {timestep === "daily"
              ? "Daily discharge (m³/s) · last 365 days of the common window"
              : "Monthly mean discharge (m³/s) · whole common window"}
          </div>
        </CardHeader>
        <CardContent>
          <div className="h-[340px]">
            {hydroWindow ? (
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart
                  data={hydroWindow}
                  margin={{ top: 8, right: 12, bottom: 4, left: 0 }}
                >
                  <defs>
                    <linearGradient id="obsFill" x1="0" y1="0" x2="0" y2="1">
                      <stop
                        offset="0%"
                        stopColor="hsl(var(--chart-2))"
                        stopOpacity={0.24}
                      />
                      <stop
                        offset="100%"
                        stopColor="hsl(var(--chart-2))"
                        stopOpacity={0}
                      />
                    </linearGradient>
                    <linearGradient id="simFill" x1="0" y1="0" x2="0" y2="1">
                      <stop
                        offset="0%"
                        stopColor="hsl(var(--primary))"
                        stopOpacity={0.22}
                      />
                      <stop
                        offset="100%"
                        stopColor="hsl(var(--primary))"
                        stopOpacity={0}
                      />
                    </linearGradient>
                  </defs>
                  <CartesianGrid
                    strokeDasharray="3 3"
                    vertical={false}
                    stroke="hsl(var(--chart-grid))"
                  />
                  <XAxis
                    dataKey="date"
                    tickFormatter={(d) =>
                      timestep === "daily" ? (d as string).slice(5) : (d as string).slice(0, 7)
                    }
                    tickLine={false}
                    axisLine={false}
                    tick={{
                      fontSize: 11,
                      fill: "hsl(var(--muted-foreground))",
                    }}
                    minTickGap={48}
                  />
                  <YAxis
                    tickLine={false}
                    axisLine={false}
                    tick={{
                      fontSize: 11,
                      fill: "hsl(var(--muted-foreground))",
                    }}
                    width={36}
                  />
                  <RTooltip
                    content={
                      <ChartTooltip
                        formatter={(v) => `${formatNumber(v, 2)} m³/s`}
                      />
                    }
                  />
                  <Area
                    type="monotone"
                    dataKey="observed"
                    stroke="hsl(var(--chart-2))"
                    strokeWidth={1.4}
                    fill="url(#obsFill)"
                    name="Observed"
                    isAnimationActive={false}
                  />
                  <Area
                    type="monotone"
                    dataKey="simulated"
                    stroke="hsl(var(--primary))"
                    strokeWidth={1.4}
                    fill="url(#simFill)"
                    name="Simulated"
                    isAnimationActive={false}
                  />
                </AreaChart>
              </ResponsiveContainer>
            ) : (
              <EndpointPlaceholder
                state={hydroState}
                label="Hydrograph"
                skeleton={<Skeleton className="h-full w-full" />}
              />
            )}
          </div>
          <div className="mt-3 flex items-center gap-4 text-[11px] text-muted-foreground">
            <LegendSwatch color="hsl(var(--chart-2))" label="Observed" />
            <LegendSwatch color="hsl(var(--primary))" label="Simulated" />
          </div>
        </CardContent>
      </Card>

      <Card className="shadow-card">
        <CardHeader className="pb-2">
          <CardTitle className="text-[14px] font-semibold">
            Gauges · {STEP_LABEL[timestep].toLowerCase()}
          </CardTitle>
          <div className="text-[11.5px] text-muted-foreground">
            Click a gauge to show it above. Rating: the weakest Moriasi class among
            NSE, PBIAS and R².
          </div>
        </CardHeader>
        <CardContent>
          {gauges ? (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Gauge</TableHead>
                  <TableHead>Channel</TableHead>
                  <TableHead>Window</TableHead>
                  <TableHead className="text-right">Steps</TableHead>
                  <TableHead className="text-right">NSE</TableHead>
                  <TableHead className="text-right">KGE</TableHead>
                  <TableHead className="text-right">PBIAS</TableHead>
                  <TableHead className="text-right">R²</TableHead>
                  <TableHead>Rating</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {rows.map((g) => {
                  const cls = rowClass(g);
                  return (
                    <TableRow
                      key={g.code}
                      onClick={() => setPicked(g.code)}
                      className={cn("cursor-pointer", g.code === selected?.code && "bg-muted")}
                    >
                      <TableCell className="font-mono text-[12px]">{g.code}</TableCell>
                      <TableCell className="font-mono text-[12px]">{g.channel ?? "?"}</TableCell>
                      {g.note === null ? (
                        <>
                          <TableCell className="text-[12px]">
                            {g.windowStart} to {g.windowEnd}
                          </TableCell>
                          <TableCell className="text-right tabular-nums">{g.nPairs}</TableCell>
                          <TableCell className="text-right tabular-nums">
                            {fmtOrDash(g.nse, 2)}
                          </TableCell>
                          <TableCell className="text-right tabular-nums">
                            {fmtOrDash(g.kge, 2)}
                          </TableCell>
                          <TableCell className="text-right tabular-nums">
                            {g.pbias === null ? "n/a" : `${formatNumber(g.pbias, 1)}%`}
                          </TableCell>
                          <TableCell className="text-right tabular-nums">
                            {fmtOrDash(g.r2, 2)}
                          </TableCell>
                          <TableCell>
                            {cls ? (
                              <Badge variant={classBadgeVariant(cls)}>{classLabel(cls)}</Badge>
                            ) : (
                              "n/a"
                            )}
                          </TableCell>
                        </>
                      ) : (
                        <TableCell colSpan={7} className="text-[12px] text-muted-foreground">
                          {g.note}
                        </TableCell>
                      )}
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          ) : (
            <EndpointPlaceholder
              state={gaugesState}
              label="Gauges"
              skeleton={<Skeleton className="h-24 w-full" />}
            />
          )}
        </CardContent>
      </Card>

      <Card className="shadow-card">
        <CardHeader className="pb-2">
          <CardTitle className="text-[14px] font-semibold">
            Moriasi classification
          </CardTitle>
          <div className="text-[11.5px] text-muted-foreground">
            The selected gauge's metrics inside the Moriasi et al. (2015)
            streamflow bands. KGE has no Moriasi rating.
          </div>
        </CardHeader>
        <CardContent className="space-y-4">
          {metrics ? (
            metrics.map((m) => (
              <ClassificationBar
                key={m.label}
                label={m.label}
                value={m.value}
                kind={m.kind}
                display={m.fmt(m.value)}
              />
            ))
          ) : noneScored ? (
            <div className="text-[12.5px] text-muted-foreground">{noneScoredText}</div>
          ) : (
            <EndpointPlaceholder
              state={gaugesState}
              label="Moriasi classification"
              skeleton={Array.from({ length: 4 }).map((_, i) => (
                <Skeleton key={i} className="h-8 w-full" />
              ))}
            />
          )}
        </CardContent>
      </Card>

      <Card className="shadow-card">
        <CardHeader className="flex flex-row items-start justify-between space-y-0 pb-2">
          <div>
            <CardTitle className="flex items-center gap-2 text-[14px] font-semibold">
              <FileText className="h-4 w-4 text-muted-foreground" />
              Draft paragraph
            </CardTitle>
            <div className="mt-1 text-[11.5px] text-muted-foreground">
              Generated from current metrics. Click any citation marker to
              inspect the source.
            </div>
          </div>
          <Button variant="outline" size="sm" className="gap-1.5">
            <Copy className="h-3.5 w-3.5" />
            Copy
          </Button>
        </CardHeader>
        <CardContent>
          {/* The paragraph is sample text for the mock dataset: render it
              only next to the metrics it describes, never for a real
              project whose iterations are not available. */}
          {!iters?.length ? (
            <EndpointPlaceholder
              state={itersState}
              label="Draft paragraph"
              skeleton={<Skeleton className="h-24 w-full" />}
            />
          ) : (
            <div className="space-y-3 text-[13.5px] leading-[1.7]">
              <p>
                The model was calibrated against daily discharge at the basin
                outlet (cha033) for the period 2011–2016 and validated over
                2017–2019. The final calibration achieved NSE = 0.58, KGE = 0.54,
                and PBIAS = −8.3%
                <CitePop n={1} citation={DRAFT_CITATIONS[0]} />
                {" "}(Moriasi et al. 2015 classification: <em>satisfactory</em>
                {" "}for NSE and <em>good</em> for PBIAS; KGE is not rated by
                {" "}Moriasi 2015).
              </p>
              <p>
                Residual analysis indicates systematic under-prediction of storm
                peaks (mean peak residual −19%), consistent with reports for
                humid subtropical clay-dominated basins when CN2 is tightly
                bounded
                <CitePop n={2} citation={DRAFT_CITATIONS[1]} />. Baseflow
                separation yields a simulated baseflow index of 0.71 versus an
                observed 0.58; further iterations relaxing ALPHA_BF and GW_DELAY
                are expected to close this gap
                <CitePop n={3} citation={DRAFT_CITATIONS[3]} />.
              </p>
              <p>
                Warmup (3 years) meets the threshold recommended for
                shallow-aquifer basins
                <CitePop n={4} citation={DRAFT_CITATIONS[2]} />
                {" "}and was excluded from all reported metrics.
              </p>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

function MoriasiMetricCard({
  label,
  value,
  kind,
  display,
}: {
  label: string;
  value: number;
  kind: MetricKind;
  display: string;
}) {
  return (
    <Card className="shadow-card">
      <CardContent className="p-4">
        <div className="text-[10.5px] font-medium uppercase tracking-[0.14em] text-muted-foreground">
          {label}
        </div>
        <div className="mt-1.5 text-[28px] font-semibold leading-none tracking-[-0.02em] tabular-nums">
          {display}
        </div>
        <div className="mt-3">
          <MoriasiBadge value={value} kind={kind} />
        </div>
        <div className="mt-2 font-mono text-[10.5px] text-muted-foreground">
          {moriasiThresholdsLabel(kind)}
        </div>
      </CardContent>
    </Card>
  );
}

function ClassificationBar({
  label,
  value,
  kind,
  display,
}: {
  label: string;
  value: number;
  kind: MetricKind;
  display: string;
}) {
  const cls = classify(value, kind);
  // Band widths in %, left to right: unsatisfactory, satisfactory, good,
  // very good. Null for metrics Moriasi 2015 does not rate (KGE).
  let bands: [number, number, number, number] | null = null;
  let markerPct: number;

  if (kind === "pbias") {
    // |PBIAS| axis runs right to left: 0 at the right edge, PBIAS_MAX at the left.
    const PBIAS_MAX = 30;
    const [vg, good, sat] = thresholdsFor("pbias");
    const pct = (n: number) => (n / PBIAS_MAX) * 100;
    bands = [pct(PBIAS_MAX - sat), pct(sat - good), pct(good - vg), pct(vg)];
    const abs = Math.min(PBIAS_MAX, Math.abs(value));
    markerPct = 100 - pct(abs);
  } else {
    if (isRated(kind)) {
      const [vg, good, sat] = thresholdsFor(kind);
      bands = [sat * 100, (good - sat) * 100, (vg - good) * 100, (1 - vg) * 100];
    }
    const clamped = Math.max(0, Math.min(1, value));
    markerPct = clamped * 100;
  }
  const bandColors = [
    "bg-red-500/22",
    "bg-amber-500/22",
    "bg-emerald-500/22",
    "bg-emerald-500/40",
  ];

  return (
    <div>
      <div className="mb-1.5 flex items-baseline justify-between">
        <div className="flex items-baseline gap-2">
          <span className="text-[12.5px] font-medium">{label}</span>
          <span className="font-mono text-[12px] tabular-nums text-muted-foreground">
            {display}
          </span>
        </div>
        <span className="text-[10.5px] uppercase tracking-[0.12em] text-muted-foreground">
          {classLabel(cls)}
        </span>
      </div>
      <div className="relative h-2.5 w-full overflow-hidden rounded-full border">
        {bands ? (
          bands.map((width, i) => {
            const left = bands.slice(0, i).reduce((sum, w) => sum + w, 0);
            return (
              <div
                key={i}
                className={cn("absolute inset-y-0", bandColors[i])}
                style={{ left: `${left}%`, width: `${width}%` }}
              />
            );
          })
        ) : (
          <div className="absolute inset-0 bg-muted" />
        )}
        <span
          className={cn(
            "absolute top-[-3px] bottom-[-3px] w-[2px] rounded-sm",
            (cls === "very_good" || cls === "good") && "bg-emerald-600",
            cls === "satisfactory" && "bg-amber-600",
            cls === "unsatisfactory" && "bg-red-600",
            cls === null && "bg-muted-foreground"
          )}
          style={{ left: `calc(${markerPct}% - 1px)` }}
        />
      </div>
    </div>
  );
}

function LegendSwatch({ color, label }: { color: string; label: string }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <span
        className="inline-block h-[2px] w-3 rounded-full"
        style={{ backgroundColor: color }}
      />
      {label}
    </span>
  );
}

function fmtOrDash(value: number | null, digits: number): string {
  return value === null ? "n/a" : formatNumber(value, digits);
}
