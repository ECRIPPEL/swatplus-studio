import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, Info } from "lucide-react";
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip as RTooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import ChartTooltip from "@/components/ChartTooltip";
import EndpointPlaceholder from "@/components/EndpointPlaceholder";
import { OBSERVED_ON_HOME } from "@/components/ObservedDataNotice";
import { getEtComparison, getEtSeries } from "@/lib/client";
import { sourceLabel } from "@/lib/et";
import type { EtComparison, EtLsu } from "@/lib/types";
import { dataOf, useEndpoint } from "@/lib/useEndpoint";
import { cn, formatNumber } from "@/lib/utils";

// Module 3: the simulated monthly ET of each landscape unit (LSU, from
// lsunit_wb_mon) against the observed ET imported on Home, by calendar month
// or month by month. The table lists every LSU with its mean month and the
// bias of the simulated one; the median of the absolute biases is the
// calibration's e_ET. A report: no threshold is drawn.

type Mode = "seasonal" | "monthly";
type Sort = "area" | "bias" | "lsu";
type Landscape = "all" | "floodplain" | "upslope";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const COLORS = ["hsl(var(--chart-1))", "hsl(var(--chart-2))", "hsl(var(--chart-3))", "hsl(var(--chart-4))"];
const MAX_SELECTED = COLORS.length;
const month = (iso: string) => iso.slice(0, 7);
const percent = (v: number) => `${v > 0 ? "+" : ""}${formatNumber(v * 100, 1)}%`;

export default function EtComparisonCard() {
  const state = useEndpoint(getEtComparison);
  const view = dataOf(state);
  return (
    <Card result className="shadow-card">
      <CardHeader className="pb-2">
        <CardTitle className="text-[15px] font-semibold">Evapotranspiration by landscape unit (LSU)</CardTitle>
        <div className="text-[12px] text-muted-foreground">
          The simulated monthly ET of each LSU (lsunit_wb_mon) against the observed ET imported on Home: does
          the model evaporate as much, and in the same months, as the basin does?
        </div>
      </CardHeader>
      <CardContent>
        {view ? (
          <EtBody view={view} />
        ) : (
          <EndpointPlaceholder
            state={state}
            label="ET by LSU"
            className="h-[360px]"
            skeleton={<Skeleton className="h-[360px] w-full rounded-none" />}
          />
        )}
      </CardContent>
    </Card>
  );
}

function EtBody({ view }: { view: EtComparison }) {
  const [mode, setMode] = useState<Mode>("seasonal");
  const [sort, setSort] = useState<Sort>("area");
  const [landscape, setLandscape] = useState<Landscape>("all");
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<number[]>(() => view.lsus.slice(0, 2).map((l) => l.lsu));
  const byId = useMemo(() => new Map(view.lsus.map((l) => [l.lsu, l])), [view]);
  const shown = selected.flatMap((id) => byId.get(id) ?? []);

  const toggle = (id: number) =>
    setSelected((all) =>
      all.includes(id) ? all.filter((n) => n !== id) : all.length < MAX_SELECTED ? [...all, id] : all
    );

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    const kept = view.lsus.filter(
      (l) =>
        (landscape === "all" || l.landscape === landscape) &&
        (!q || String(l.lsu).includes(q) || l.name.toLowerCase().includes(q) || String(l.channel ?? "") === q)
    );
    const order = [...kept];
    if (sort === "bias") order.sort((a, b) => Math.abs(b.bias ?? -1) - Math.abs(a.bias ?? -1));
    if (sort === "lsu") order.sort((a, b) => a.lsu - b.lsu);
    return order;
  }, [view, query, sort, landscape]);

  const observed = view.observed;
  const compared = view.lsus.filter((l) => l.bias !== null).length;
  const common = view.commonFirstMonth && view.commonLastMonth;

  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-px border bg-border sm:grid-cols-4">
        <Tile
          label="e_ET, median |bias|"
          value={view.medianAbsBias === null ? "–" : `${formatNumber(view.medianAbsBias * 100, 1)}%`}
          hint="The median over the LSUs of |simulated - observed| / observed mean month: the calibration's ET error."
        />
        <Tile label="LSUs compared" value={`${compared} of ${view.lsus.length}`} />
        <Tile
          label="Months in common"
          value={common ? `${month(view.commonFirstMonth!)} → ${month(view.commonLastMonth!)}` : "none"}
        />
        <Tile
          label="Observed ET"
          value={observed ? sourceLabel(observed.source) : "not imported"}
          hint={observed ? `${observed.file}, ${month(observed.firstMonth)} → ${month(observed.lastMonth)}` : undefined}
        />
      </div>

      {!observed ? (
        <Note>
          No observed ET in this project yet: it is imported on Home, by LSU. The curves show the simulated ET.{" "}
          <Link to={OBSERVED_ON_HOME} className="inline-flex items-center gap-1 font-medium text-primary hover:underline">
            Import it on Home <ArrowRight className="h-3 w-3" />
          </Link>
        </Note>
      ) : !common ? (
        <Note>
          The observed ET ({month(observed.firstMonth)} → {month(observed.lastMonth)}) and the months the run printed (
          {month(view.simFirstMonth)} → {month(view.simLastMonth)}) have no month in common: each curve is drawn over its
          own years and no bias is computed. Change the run period on the Run screen to compare them.
        </Note>
      ) : null}
      {view.listedInFilesOut === false ? (
        <Note>lsunit_wb_mon.txt is not listed in files_out.out: it may come from an earlier run.</Note>
      ) : null}

      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex gap-1">
          <Button size="sm" variant={mode === "seasonal" ? "default" : "outline"} onClick={() => setMode("seasonal")}>
            Seasonal cycle
          </Button>
          <Button size="sm" variant={mode === "monthly" ? "default" : "outline"} onClick={() => setMode("monthly")}>
            Month by month
          </Button>
        </div>
        <div className="text-[12px] text-muted-foreground">
          Simulated {month(view.simFirstMonth)} → {month(view.simLastMonth)} · solid simulated, dashed observed
        </div>
      </div>

      {shown.length === 0 ? (
        <div className="flex h-[320px] items-center justify-center border border-dashed text-[12.5px] text-muted-foreground">
          Pick up to {MAX_SELECTED} LSUs in the table below.
        </div>
      ) : mode === "seasonal" ? (
        <SeasonalChart lsus={shown} />
      ) : (
        <MonthlyChart lsus={shown} />
      )}

      <div className="flex flex-wrap items-center gap-2">
        <input
          className="h-8 w-[200px] rounded-md border border-input bg-background px-2 text-[12.5px] outline-none focus:ring-1 focus:ring-primary"
          placeholder={`Find an LSU or channel (${view.lsus.length})`}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <Choice
          value={landscape}
          onChange={setLandscape}
          options={[
            ["all", "All"],
            ["floodplain", "Floodplain"],
            ["upslope", "Upslope"],
          ]}
        />
        <span className="ml-auto text-[11.5px] text-muted-foreground">Sort</span>
        <Choice
          value={sort}
          onChange={setSort}
          options={[
            ["area", "Largest"],
            ["bias", "Largest bias"],
            ["lsu", "LSUID"],
          ]}
        />
      </div>

      <div className="max-h-[300px] overflow-auto border">
        <table className="w-full text-[12px] tabular-nums">
          <thead className="sticky top-0 bg-muted/80 text-left text-[11px] text-muted-foreground backdrop-blur">
            <tr>
              <th className="px-2 py-1.5 font-medium">LSU</th>
              <th className="px-2 py-1.5 font-medium">Channel</th>
              <th className="px-2 py-1.5 font-medium">Landscape</th>
              <th className="px-2 py-1.5 text-right font-medium">Area, km²</th>
              <th className="px-2 py-1.5 text-right font-medium">Observed, mm/month</th>
              <th className="px-2 py-1.5 text-right font-medium">Simulated, mm/month</th>
              <th className="px-2 py-1.5 text-right font-medium">Bias</th>
              <th className="px-2 py-1.5 text-right font-medium">Months</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((l) => {
              const index = selected.indexOf(l.lsu);
              return (
                <tr
                  key={l.lsu}
                  onClick={() => toggle(l.lsu)}
                  className={cn("cursor-pointer border-t hover:bg-muted/40", index >= 0 && "bg-muted/50")}
                  title={index >= 0 ? "Click to take it off the chart" : `Click to draw it (up to ${MAX_SELECTED})`}
                >
                  <td className="whitespace-nowrap px-2 py-1">
                    <span className="inline-flex items-center gap-1.5">
                      <span
                        className="h-2.5 w-2.5 shrink-0 rounded-sm border"
                        style={index >= 0 ? { background: COLORS[index], borderColor: COLORS[index] } : undefined}
                      />
                      <span className="font-medium">{l.lsu}</span>
                      <span className="text-muted-foreground">{l.name}</span>
                    </span>
                  </td>
                  <td className="px-2 py-1">{l.channel ?? "–"}</td>
                  <td className="px-2 py-1 text-muted-foreground">{l.landscape}</td>
                  <td className="px-2 py-1 text-right">{l.areaKm2 === null ? "–" : formatNumber(l.areaKm2, 1)}</td>
                  <td className="px-2 py-1 text-right">{l.meanObs === null ? "–" : formatNumber(l.meanObs, 1)}</td>
                  <td className="px-2 py-1 text-right">{l.meanSim === null ? "–" : formatNumber(l.meanSim, 1)}</td>
                  <td className="px-2 py-1 text-right">{l.bias === null ? "–" : percent(l.bias)}</td>
                  <td className="px-2 py-1 text-right text-muted-foreground">{l.pairedMonths || "–"}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div className="text-[11px] text-muted-foreground">
        The means and the bias, (simulated - observed) / observed, are over the months both series have. LSUIDs as QSWAT+
        numbers them: channel × 10 + 1 on the floodplain, + 2 upslope.
      </div>
    </div>
  );
}

function SeasonalChart({ lsus }: { lsus: EtLsu[] }) {
  const data = MONTHS.map((x, i) => ({
    x,
    ...Object.fromEntries(
      lsus.flatMap((l) => [
        [`${l.lsu}:sim`, l.seasonalSim[i]],
        [`${l.lsu}:obs`, l.seasonalObs?.[i] ?? null],
      ])
    ),
  }));
  return <EtChart data={data} lsus={lsus} dots />;
}

function MonthlyChart({ lsus }: { lsus: EtLsu[] }) {
  const ids = lsus.map((l) => l.lsu);
  const state = useEndpoint(() => getEtSeries(ids), ids.join(","));
  const series = dataOf(state);
  const data = useMemo(() => {
    if (!series) return [];
    const rows = new Map<string, Record<string, number | string | null>>();
    for (const s of series.series) {
      for (const p of s.points) {
        const row = rows.get(p.date) ?? { x: p.date };
        row[`${s.lsu}:sim`] = p.sim;
        row[`${s.lsu}:obs`] = p.obs;
        rows.set(p.date, row);
      }
    }
    return [...rows.values()].sort((a, b) => String(a.x).localeCompare(String(b.x)));
  }, [series]);
  if (!series) {
    return (
      <EndpointPlaceholder
        state={state}
        label="ET month by month"
        className="h-[320px]"
        skeleton={<Skeleton className="h-[320px] w-full rounded-none" />}
      />
    );
  }
  return <EtChart data={data} lsus={lsus} monthly />;
}

function EtChart({
  data,
  lsus,
  dots = false,
  monthly = false,
}: {
  data: Record<string, number | string | null>[];
  lsus: EtLsu[];
  dots?: boolean;
  monthly?: boolean;
}) {
  return (
    <div className="h-[320px]">
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 8, right: 16, bottom: 4, left: 0 }}>
          <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="hsl(var(--chart-grid))" />
          <XAxis
            dataKey="x"
            tickFormatter={(x) => (monthly ? String(x).slice(0, 7) : String(x))}
            tickLine={false}
            axisLine={false}
            tick={{ fontSize: 11, fill: "hsl(var(--muted-foreground))" }}
            minTickGap={24}
          />
          <YAxis
            tickLine={false}
            axisLine={false}
            tick={{ fontSize: 11, fill: "hsl(var(--muted-foreground))" }}
            width={40}
            label={{ value: "ET (mm/month)", angle: -90, position: "insideLeft", fontSize: 11, fill: "hsl(var(--muted-foreground))" }}
          />
          <RTooltip content={<ChartTooltip formatter={(v) => `${formatNumber(v, 1)} mm`} />} />
          <Legend wrapperStyle={{ fontSize: 12 }} />
          {lsus.flatMap((l, i) => [
            <Line
              key={`${l.lsu}:sim`}
              type="monotone"
              dataKey={`${l.lsu}:sim`}
              name={`${l.lsu} simulated`}
              stroke={COLORS[i]}
              strokeWidth={2}
              dot={dots ? { r: 3 } : false}
              isAnimationActive={false}
              connectNulls={false}
            />,
            <Line
              key={`${l.lsu}:obs`}
              type="monotone"
              dataKey={`${l.lsu}:obs`}
              name={`${l.lsu} observed`}
              stroke={COLORS[i]}
              strokeWidth={2}
              strokeDasharray="5 4"
              dot={false}
              isAnimationActive={false}
              connectNulls={false}
            />,
          ])}
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}

function Tile({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="bg-card px-3 py-2" title={hint}>
      <div className="text-[11px] text-muted-foreground">{label}</div>
      <div className="truncate text-[15px] font-semibold tabular-nums">{value}</div>
    </div>
  );
}

function Note({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex items-start gap-2 border border-dashed px-3 py-2 text-[12px] text-muted-foreground">
      <Info className="mt-0.5 h-3.5 w-3.5 shrink-0" />
      <span>{children}</span>
    </div>
  );
}

function Choice<T extends string>({
  value,
  onChange,
  options,
}: {
  value: T;
  onChange: (value: T) => void;
  options: [T, string][];
}) {
  return (
    <div className="flex gap-1">
      {options.map(([key, label]) => (
        <Button key={key} size="sm" variant={value === key ? "default" : "outline"} className="h-7 px-2 text-[11.5px]" onClick={() => onChange(key)}>
          {label}
        </Button>
      ))}
    </div>
  );
}
