import { useMemo, useState } from "react";
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ReferenceLine,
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
import { getLaiCurves } from "@/lib/client";
import type { LaiCurves, LaiLandUse } from "@/lib/types";
import { dataOf, useEndpoint } from "@/lib/useEndpoint";
import { cn, formatNumber } from "@/lib/utils";

// Module 3: the LAI of each land use through the year, a growth and
// senescence curve to judge whether the simulated plant growth makes physical
// sense. A report: no threshold is drawn, only the plants' own lai_pot and
// lai_min when one land use is shown.

type Mode = "seasonal" | "monthly";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const COLORS = [
  "hsl(var(--chart-1))",
  "hsl(var(--chart-2))",
  "hsl(var(--chart-3))",
  "hsl(var(--chart-4))",
  "hsl(var(--chart-5))",
  "#64748b",
];
const MAX_SELECTED = COLORS.length;
const DEFAULT_SELECTED = 4;

export default function LaiCurvesCard() {
  const state = useEndpoint(getLaiCurves);
  const curves = dataOf(state);
  return (
    <Card result className="shadow-card">
      <CardHeader className="pb-2">
        <CardTitle className="text-[15px] font-semibold">Plant growth: LAI by land use</CardTitle>
        <div className="text-[12px] text-muted-foreground">
          The leaf area index through the year, area-weighted over each land use's HRUs: does it green up,
          peak and senesce when and as much as the plant should?
        </div>
      </CardHeader>
      <CardContent>
        {curves ? (
          <LaiBody curves={curves} />
        ) : (
          <EndpointPlaceholder
            state={state}
            label="LAI curves"
            className="h-[360px]"
            skeleton={<Skeleton className="h-[360px] w-full rounded-none" />}
          />
        )}
      </CardContent>
    </Card>
  );
}

function LaiBody({ curves }: { curves: LaiCurves }) {
  const [mode, setMode] = useState<Mode>("seasonal");
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<string[]>(() =>
    curves.landUses.slice(0, DEFAULT_SELECTED).map((lu) => lu.name)
  );
  const byName = useMemo(() => new Map(curves.landUses.map((lu) => [lu.name, lu])), [curves]);
  const shown = selected.flatMap((name) => byName.get(name) ?? []);

  const toggle = (name: string) =>
    setSelected((all) =>
      all.includes(name) ? all.filter((n) => n !== name) : all.length < MAX_SELECTED ? [...all, name] : all
    );
  const choices = curves.landUses.filter((lu) => lu.name.toLowerCase().includes(query.trim().toLowerCase()));

  const data = useMemo(() => {
    if (mode === "seasonal") {
      return MONTHS.map((month, i) => ({
        x: month,
        ...Object.fromEntries(shown.map((lu) => [lu.name, lu.seasonal[i]])),
      }));
    }
    const rows = new Map<string, Record<string, number | string>>();
    for (const lu of shown) {
      for (const p of lu.monthly) {
        const row = rows.get(p.date) ?? { x: p.date };
        row[lu.name] = p.lai;
        rows.set(p.date, row);
      }
    }
    return [...rows.values()].sort((a, b) => String(a.x).localeCompare(String(b.x)));
  }, [mode, shown]);

  const single = shown.length === 1 ? shown[0] : null;

  return (
    <div className="space-y-3">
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
          {curves.source}, {curves.firstYear}-{curves.lastYear}
          {curves.listedInFilesOut === false ? " · not listed in files_out.out: may come from an earlier run" : ""}
        </div>
      </div>

      <div className="space-y-1.5">
        <input
          className="h-8 w-[220px] rounded-md border border-input bg-background px-2 text-[12.5px] outline-none focus:ring-1 focus:ring-primary"
          placeholder={`Find a land use (${curves.landUses.length})`}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <div className="flex max-h-[76px] flex-wrap gap-1 overflow-y-auto">
          {choices.map((lu) => {
            const index = selected.indexOf(lu.name);
            return (
              <button
                key={lu.name}
                type="button"
                onClick={() => toggle(lu.name)}
                title={`${lu.hrus} HRUs, ${formatNumber(lu.areaHa / 100, 0)} km²`}
                className={cn(
                  "rounded-md border px-2 py-0.5 text-[11.5px]",
                  index >= 0 ? "border-transparent text-white" : "border-border text-muted-foreground hover:text-foreground"
                )}
                style={index >= 0 ? { background: COLORS[index] } : undefined}
              >
                {lu.name}
              </button>
            );
          })}
        </div>
        <div className="text-[11px] text-muted-foreground">
          Up to {MAX_SELECTED} land uses at a time, largest first. With one land use, its plants' lai_pot (dashed) and
          lai_min (dotted) are drawn.
        </div>
      </div>

      <div className="h-[340px]">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 8, right: 16, bottom: 4, left: 0 }}>
            <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="hsl(var(--chart-grid))" />
            <XAxis
              dataKey="x"
              tickFormatter={(x) => (mode === "monthly" ? String(x).slice(0, 7) : String(x))}
              tickLine={false}
              axisLine={false}
              tick={{ fontSize: 11, fill: "hsl(var(--muted-foreground))" }}
              minTickGap={24}
            />
            <YAxis
              tickLine={false}
              axisLine={false}
              tick={{ fontSize: 11, fill: "hsl(var(--muted-foreground))" }}
              width={36}
              label={{ value: "LAI (m²/m²)", angle: -90, position: "insideLeft", fontSize: 11, fill: "hsl(var(--muted-foreground))" }}
            />
            <RTooltip content={<ChartTooltip formatter={(v) => formatNumber(v, 2)} />} />
            <Legend wrapperStyle={{ fontSize: 12 }} />
            {shown.map((lu, i) => (
              <Line
                key={lu.name}
                type="monotone"
                dataKey={lu.name}
                stroke={COLORS[i]}
                strokeWidth={2}
                dot={mode === "seasonal"}
                isAnimationActive={false}
                connectNulls
              />
            ))}
            {single
              ? single.plants.flatMap((p) => [
                  <ReferenceLine
                    key={`${p.name}-pot`}
                    y={p.laiPot}
                    stroke={COLORS[0]}
                    strokeDasharray="6 4"
                    label={{ value: `${p.name} lai_pot ${p.laiPot}`, position: "insideTopRight", fontSize: 11 }}
                  />,
                  <ReferenceLine
                    key={`${p.name}-min`}
                    y={p.laiMin}
                    stroke={COLORS[0]}
                    strokeDasharray="2 4"
                    label={{ value: `${p.name} lai_min ${p.laiMin}`, position: "insideBottomRight", fontSize: 11 }}
                  />,
                ])
              : null}
          </LineChart>
        </ResponsiveContainer>
      </div>

      <div className="space-y-0.5 text-[12px]">
        {shown.map((lu, i) => (
          <LandUseLine key={lu.name} landUse={lu} color={COLORS[i]} />
        ))}
      </div>
    </div>
  );
}

function LandUseLine({ landUse: lu, color }: { landUse: LaiLandUse; color: string }) {
  const plants = lu.plants.length
    ? lu.plants.map((p) => `${p.name} (${p.plantType}, lai_pot ${p.laiPot}, lai_min ${p.laiMin})`).join("; ")
    : `community ${lu.community ?? "none"}: no plants.plt parameters`;
  return (
    <div className="flex items-center gap-2">
      <span className="h-2 w-2 shrink-0 rounded-sm" style={{ background: color }} />
      <span className="font-medium">{lu.name}</span>
      <span className="text-muted-foreground">
        {lu.hrus.toLocaleString()} HRUs · {formatNumber(lu.areaHa / 100, 0)} km² · {plants}
      </span>
    </div>
  );
}
