import { useMemo, useState } from "react";
import {
  Area,
  ComposedChart,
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
import EndpointPlaceholder from "@/components/EndpointPlaceholder";
import CollapsibleSection from "@/components/CollapsibleSection";
import EtComparisonCard from "@/components/EtComparisonCard";
import LaiCurvesCard from "@/components/LaiCurvesCard";
import ObservedDataNotice from "@/components/ObservedDataNotice";
import OutputPlotsCard from "@/components/OutputPlotsCard";
import {
  classify,
  classBadgeVariant,
  classLabel,
  MoriasiBadge,
  moriasiThresholdsLabel,
  overallClass,
  type MetricKind,
  type MoriasiClass,
} from "@/lib/moriasi";
import { useSearchParams } from "react-router-dom";
import {
  getEvaluationSources,
  getGauges,
  getHydrograph,
  getObservedStations,
} from "@/lib/client";
import { lastDays, toBand } from "@/lib/hydrograph";
import type { GaugeFit, Timestep } from "@/lib/types";
import { dataOf, useEndpoint } from "@/lib/useEndpoint";
import { cn, formatNumber } from "@/lib/utils";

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

// Until the list of sources arrives, a calibrated model named in the link
// is neither confirmed nor replaced: nothing is fetched under its name.
const NEVER = new Promise<never>(() => {});

export default function EvaluationStreamflow() {
  // The observed stations are imported and paired on Home; this screen
  // reads them, and the gauges, each time it opens.
  const stations = dataOf(useEndpoint(getObservedStations));

  // Whose results: the last Run SWAT+, or a calibrated model (?source=calibrated-v1).
  const sourcesState = useEndpoint(getEvaluationSources);
  const sources = dataOf(sourcesState);
  const [params, setParams] = useSearchParams();
  const wanted = params.get("source") ?? "last";
  // A calibrated model in the link waits for the list (the last run does
  // not); one the list does not have, or a list that failed, means the last run.
  const source: string | null =
    wanted === "last"
      ? "last"
      : sourcesState.status === "loading"
        ? null
        : sources?.some((s) => s.id === wanted)
          ? wanted
          : "last";
  const chooseSource = (id: string) =>
    setParams(id === "last" ? {} : { source: id }, { replace: true });
  const calibrated = source !== null && source !== "last";

  const gaugesState = useEndpoint(
    () => (source === null ? NEVER : getGauges(source)),
    source ?? ""
  );
  const gauges = dataOf(gaugesState);

  const [timestep, setTimestep] = useState<Timestep>("monthly");
  const [picked, setPicked] = useState<string | null>(null);

  const rows = useMemo(
    () => (gauges ?? []).filter((g) => g.timestep === timestep),
    [gauges, timestep]
  );
  // The gauge the user picked, else the first one scored at this step, else
  // (for the last run) the first on a channel: the server then sends its
  // simulated flow alone, drawn without the observed.
  const selected = useMemo(
    () =>
      rows.find((g) => g.code === picked) ??
      rows.find((g) => g.note === null) ??
      (calibrated ? undefined : rows.find((g) => g.channel !== null)) ??
      null,
    [rows, picked, calibrated]
  );
  const scored = selected !== null && selected.note === null;

  // The hydrograph of the selected gauge only: none is asked for while no
  // gauge is selected or scored (the server would answer with any gauge).
  const hydroKey = selected && source !== null ? `${selected.code}|${timestep}|${source}` : "";
  const hydroState = useEndpoint(
    () =>
      selected && source !== null ? getHydrograph(selected.code, timestep, source) : NEVER,
    hydroKey
  );
  const hydro = dataOf(hydroState);

  const metrics = useMemo(
    () => (selected && scored ? metricViews(selected) : null),
    [selected, scored]
  );
  // The channels of the gauges, offered first on the output plots.
  const gaugeChannels = useMemo(
    () => [...new Set((gauges ?? []).flatMap((g) => (g.channel ? [g.channel] : [])))],
    [gauges]
  );

  const overall = useMemo<MoriasiClass | null>(() => {
    if (!metrics) return null;
    return overallClass(metrics.map((m) => classify(m.value, m.kind)));
  }, [metrics]);

  // What the chart shows: the last 365 calendar days (daily) or the whole
  // window (monthly), with the gaps left in place as nulls. The metrics and
  // the band's factors are the server's, over the whole common window.
  const hydroWindow = useMemo(() => {
    if (!hydro) return null;
    const shown = timestep === "daily" ? lastDays(hydro, 365) : hydro;
    return shown.map((d) => ({ ...d, band: toBand(d) }));
  }, [hydro, timestep]);
  // No observed value in what the chart shows: the legend says so.
  const observedShown = !hydroWindow || hydroWindow.some((d) => d.observed !== null);

  // Gauges loaded, but none could be scored at this step (each row has a note).
  const ready = gaugesState.status === "ready";
  const noneScored = ready && !rows.some((g) => g.note === null);
  const noneScoredText = `No gauge could be scored at the ${timestep} step; the gauge table says why.`;
  const metricsText = noneScored
    ? noneScoredText
    : selected && !scored
      ? `Gauge ${selected.code} could not be scored at the ${timestep} step: ${selected.note}.`
      : null;
  // Not even a gauge on a channel to draw the simulated flow of.
  const nothingToDraw = ready && selected === null;

  return (
    <div className="mx-auto max-w-[1280px] space-y-6">
      <PageHeader
        overline="Step 5 of 5"
        title="Evaluation"
      />

      <CollapsibleSection
        id="gauges"
        title="Streamflow at gauges"
        desc="Observed vs simulated flow and fit metrics"
      >
        <div className="flex flex-wrap items-center gap-1.5">
          {sources && sources.length > 1 ? (
            <label className="mr-3 flex items-center gap-1.5 text-[12px] text-muted-foreground">
              Results of
              <select
                value={source ?? wanted}
                onChange={(e) => chooseSource(e.target.value)}
                className="h-8 rounded-md border border-input bg-background px-2 text-[12.5px] text-foreground"
                aria-label="Results of"
              >
                {sources.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.label}
                  </option>
                ))}
              </select>
            </label>
          ) : null}
          <span className="mr-1 text-[12px] text-muted-foreground">Time step</span>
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
          {overall ? (
            <Badge variant={classBadgeVariant(overall)} className="ml-2">
              {selected?.code} · {classLabel(overall)}
            </Badge>
          ) : null}
        </div>

        <ObservedDataNotice
          paired={
            (stations?.stations ?? []).filter((s) => s.match !== "excluded" && s.channelId !== null)
              .length
          }
          use="compared here with the simulated flow"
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
          ) : ready && metricsText ? (
            <div className="col-span-2 text-[12.5px] text-muted-foreground md:col-span-4">
              {metricsText}
            </div>
          ) : (
            <EndpointPlaceholder
              state={gaugesState}
              label="Gauge metrics"
              className="col-span-2 h-[130px] md:col-span-4"
              skeleton={Array.from({ length: 4 }).map((_, i) => (
                <Skeleton key={i} className="h-[130px] w-full rounded-none" />
              ))}
            />
          )}
        </div>

        <Card result className="shadow-card">
          <CardHeader className="pb-2">
            <CardTitle className="text-center text-[14px] font-semibold">
              Observed vs simulated
              {selected ? ` · gauge ${selected.code} (${selected.channel ?? "channel unknown"})` : ""}
            </CardTitle>
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="space-y-0.5 text-[11.5px] text-muted-foreground">
                <div>
                  {timestep === "daily" ? "Daily discharge (m³/s)" : "Monthly mean discharge (m³/s)"}
                  {hydroWindow && hydroWindow.length > 0
                    ? ` · shown: ${hydroWindow[0].date} to ${hydroWindow.at(-1)?.date}`
                    : ""}
                  {calibrated
                    ? " · simulated: the mean of the accepted sets, with their 95 % band (2.5 to 97.5 percentiles)"
                    : ""}
                </div>
              </div>
              {calibrated && selected ? (
                <div
                  className="rounded-md border border-border/70 bg-muted/30 px-2.5 py-1.5 font-mono text-[11.5px] tabular-nums"
                  title={
                    "p-factor: the share of the observed values inside the band (1 is all). " +
                    "r-factor: the mean width of the band over the standard deviation of the observed " +
                    "(population, divisor n; smaller is a narrower band). Over the whole common window." +
                    (selected.bandNote ? ` ${selected.bandNote}.` : "")
                  }
                >
                  p-factor {fmtOrDash(selected.pFactor ?? null, 2)} · r-factor{" "}
                  {fmtOrDash(selected.rFactor ?? null, 2)}
                </div>
              ) : null}
            </div>
          </CardHeader>
          <CardContent>
            <div className="h-[340px]">
              {nothingToDraw ? (
                <div className="flex h-full items-center justify-center text-[12.5px] text-muted-foreground">
                  {noneScoredText}
                </div>
              ) : hydroWindow ? (
                <ResponsiveContainer width="100%" height="100%">
                  <ComposedChart
                    data={hydroWindow}
                    margin={{ top: 8, right: 12, bottom: 4, left: 0 }}
                  >
                    <defs>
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
                        <ChartTooltip format={(v) => formatNumber(v, 2)} unit="m³/s" />
                      }
                    />
                    {calibrated ? (
                      <Area
                        type="monotone"
                        dataKey="band"
                        stroke="none"
                        fill="hsl(var(--primary))"
                        fillOpacity={0.16}
                        name="95 % band"
                        isAnimationActive={false}
                      />
                    ) : null}
                    <Area
                      type="monotone"
                      dataKey="simulated"
                      stroke="hsl(var(--primary))"
                      strokeWidth={1.4}
                      fill={calibrated ? "none" : "url(#simFill)"}
                      name={calibrated ? "Simulated (mean)" : "Simulated"}
                      isAnimationActive={false}
                    />
                    {/* The observed: always a black dashed line, drawn over the simulated. */}
                    <Area
                      type="monotone"
                      dataKey="observed"
                      stroke={OBSERVED_STROKE}
                      strokeWidth={1.4}
                      strokeDasharray={OBSERVED_DASH}
                      fill="none"
                      name="Observed"
                      isAnimationActive={false}
                    />
                  </ComposedChart>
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
              <LegendSwatch
                color={OBSERVED_STROKE}
                label={
                  observedShown
                    ? "Observed"
                    : "Observed: no data found in this period for this channel"
                }
                dashed
              />
              <LegendSwatch
                color="hsl(var(--primary))"
                label={calibrated ? "Simulated (mean of the accepted sets)" : "Simulated"}
              />
              {calibrated ? (
                <span className="inline-flex items-center gap-1.5">
                  <span className="inline-block h-2.5 w-4 rounded-sm bg-primary/20" />
                  95 % band
                </span>
              ) : null}
            </div>
          </CardContent>
        </Card>

        <Card result className="shadow-card">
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

      </CollapsibleSection>

      <CollapsibleSection
        id="et"
        title="Evapotranspiration"
        desc="Simulated vs observed monthly ET by landscape unit (LSU)"
      >
        <EtComparisonCard />
      </CollapsibleSection>

      <CollapsibleSection
        id="outputs"
        title="Model outputs"
        desc="Plot any printed variable of channels, aquifers, reservoirs, HRUs or landscape units"
      >
        <OutputPlotsCard suggested={gaugeChannels} />
      </CollapsibleSection>

      <CollapsibleSection
        id="lai"
        title="Plant growth"
        desc="Monthly leaf area index by land use"
      >
        <LaiCurvesCard />
      </CollapsibleSection>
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
    <Card result className="shadow-card">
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

// The observed series of the Evaluation's plots: a black dashed line (the
// foreground colour, so it stays visible in the dark theme).
const OBSERVED_STROKE = "hsl(var(--foreground))";
const OBSERVED_DASH = "5 4";

function LegendSwatch({ color, label, dashed = false }: { color: string; label: string; dashed?: boolean }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <span
        className="inline-block h-0 w-4"
        style={{ borderTop: `2px ${dashed ? "dashed" : "solid"} ${color}` }}
      />
      {label}
    </span>
  );
}

function fmtOrDash(value: number | null, digits: number): string {
  return value === null ? "n/a" : formatNumber(value, digits);
}
