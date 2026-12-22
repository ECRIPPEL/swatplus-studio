import { useMemo, useState } from "react";
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  ReferenceArea,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip as RTooltip,
  XAxis,
  YAxis,
  ZAxis,
} from "recharts";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import ChartTooltip from "@/components/ChartTooltip";
import EndpointPlaceholder from "@/components/EndpointPlaceholder";
import { getCalibrationHydrograph, getCalibrationRuns } from "@/lib/client";
import type { Block, CalibrationRun, CalibrationRuns } from "@/lib/types";
import { dataOf, useEndpoint } from "@/lib/useEndpoint";
import { formatNumber } from "@/lib/utils";

// A finished block's runs: dotty plots (each run a point, parameter value
// against a criterion, accepted runs highlighted) and, for a calibration
// block, the band of the accepted runs' flow over the observed flow.

type View = "dotty" | "hydrograph";
type Criterion = "eAgg" | "eRc" | "eBfi" | "eEt" | "nse" | "kge";

const CRITERIA: { key: Criterion; label: string }[] = [
  { key: "eAgg", label: "E_agg" },
  { key: "eRc", label: "e_RC" },
  { key: "eBfi", label: "e_BFI" },
  { key: "eEt", label: "e_ET" },
  { key: "nse", label: "NSE" },
  { key: "kge", label: "KGE" },
];

const tick = { fontSize: 10.5, fill: "hsl(var(--muted-foreground))" };

export default function CalibrationRunsPanel({ block }: { block: Block }) {
  // ?runs=hydrograph opens the hydrograph of a calibration block.
  const linked = new URLSearchParams(window.location.search).get("runs");
  const [view, setView] = useState<View>(
    linked === "hydrograph" && block.kind === "calibration" ? "hydrograph" : "dotty"
  );
  const calibration = block.kind === "calibration";
  return (
    <div className="space-y-3 border-t pt-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-[12.5px] font-medium">Runs of this block</span>
        <div className="flex gap-1">
          <Button size="sm" variant={view === "dotty" ? "default" : "outline"} onClick={() => setView("dotty")}>
            Dotty plots
          </Button>
          {calibration ? (
            <Button
              size="sm"
              variant={view === "hydrograph" ? "default" : "outline"}
              onClick={() => setView("hydrograph")}
            >
              Hydrograph of the accepted runs
            </Button>
          ) : null}
        </div>
      </div>
      {view === "dotty" ? <Dotty block={block} /> : <AcceptedHydrograph block={block} />}
    </div>
  );
}

function Dotty({ block }: { block: Block }) {
  const state = useEndpoint(() => getCalibrationRuns(block.id), block.id);
  const runs = dataOf(state);
  const [criterion, setCriterion] = useState<Criterion>("eAgg");
  if (!runs) {
    return (
      <EndpointPlaceholder
        state={state}
        label="Dotty plots"
        className="h-[260px]"
        skeleton={<Skeleton className="h-[260px] w-full rounded-none" />}
      />
    );
  }
  const available = CRITERIA.filter((c) => runs.runs.some((r) => r[c.key] !== null));
  const chosen = available.some((c) => c.key === criterion) ? criterion : (available[0]?.key ?? "eAgg");
  return <DottyGrid runs={runs} block={block} criterion={chosen} criteria={available} onCriterion={setCriterion} />;
}

function DottyGrid({
  runs,
  block,
  criterion,
  criteria,
  onCriterion,
}: {
  runs: CalibrationRuns;
  block: Block;
  criterion: Criterion;
  criteria: { key: Criterion; label: string }[];
  onCriterion: (c: Criterion) => void;
}) {
  const label = CRITERIA.find((c) => c.key === criterion)?.label ?? criterion;
  const narrowed = new Map(block.parameters.map((p) => [p.key, p]));
  const accepted = runs.runs.filter((r) => r.accepted).length;
  const points = (run: CalibrationRun, key: string) => ({ x: run.values[key], y: run[criterion], id: run.runId });
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-3 text-[12px] text-muted-foreground">
        <span>
          {runs.runs.length} runs, {accepted} accepted (dark). Each point is a run: its parameter value against
        </span>
        <select
          className="h-7 rounded-md border border-input bg-background px-1.5 text-[12px] text-foreground"
          value={criterion}
          onChange={(e) => onCriterion(e.target.value as Criterion)}
        >
          {criteria.map((c) => (
            <option key={c.key} value={c.key}>
              {c.label}
            </option>
          ))}
        </select>
        {block.kind === "calibration" ? <span>Shaded: the range narrowed from the accepted runs.</span> : null}
      </div>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-4">
        {runs.parameters.map((p) => {
          const rejected = runs.runs.filter((r) => !r.accepted && r.values[p.key] !== undefined).map((r) => points(r, p.key));
          const kept = runs.runs.filter((r) => r.accepted && r.values[p.key] !== undefined).map((r) => points(r, p.key));
          const range = narrowed.get(p.key);
          return (
            <div key={p.key} className="border px-2 pb-1 pt-1.5">
              <div className="px-1 font-mono text-[11.5px]">{p.key}</div>
              <div className="h-[150px]">
                <ResponsiveContainer width="100%" height="100%">
                  <ScatterChart margin={{ top: 6, right: 8, bottom: 0, left: -12 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="hsl(var(--chart-grid))" />
                    <XAxis type="number" dataKey="x" domain={[p.min, p.max]} tick={tick} tickLine={false} tickCount={4} />
                    <YAxis type="number" dataKey="y" tick={tick} tickLine={false} width={44} name={label} />
                    <ZAxis range={[14, 14]} />
                    {range && range.newMin !== null && range.newMax !== null ? (
                      <ReferenceArea x1={range.newMin} x2={range.newMax} fill="hsl(var(--primary))" fillOpacity={0.08} />
                    ) : null}
                    <RTooltip
                      content={<ChartTooltip formatter={(v) => formatNumber(v, 3)} />}
                      cursor={{ strokeDasharray: "3 3" }}
                    />
                    <Scatter name="rejected" data={rejected} fill="hsl(var(--muted-foreground))" fillOpacity={0.35} isAnimationActive={false} />
                    <Scatter name="accepted" data={kept} fill="hsl(var(--primary))" isAnimationActive={false} />
                  </ScatterChart>
                </ResponsiveContainer>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function AcceptedHydrograph({ block }: { block: Block }) {
  const state = useEndpoint(() => getCalibrationHydrograph(block.id), block.id);
  const hydro = dataOf(state);
  const data = useMemo(
    () =>
      (hydro?.points ?? []).map((p) => ({
        date: p.date,
        band: p.low !== null && p.high !== null ? [p.low, p.high] : null,
        best: p.best,
        observed: p.observed,
      })),
    [hydro]
  );
  if (!hydro) {
    return (
      <EndpointPlaceholder
        state={state}
        label="Hydrograph of the accepted runs"
        className="h-[300px]"
        skeleton={<Skeleton className="h-[300px] w-full rounded-none" />}
      />
    );
  }
  return (
    <div className="space-y-1">
      <div className="text-[12px] text-muted-foreground">
        {hydro.gaugeName}, {hydro.step} mean flow (m³/s): the band spans the {hydro.accepted} accepted runs, the line
        is the best accepted run{hydro.bestRun !== null ? ` (run ${hydro.bestRun}, lowest E_agg)` : ""}.
      </div>
      <div className="h-[320px]">
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={data} margin={{ top: 8, right: 12, bottom: 4, left: 0 }}>
            <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="hsl(var(--chart-grid))" />
            <XAxis
              dataKey="date"
              tickFormatter={(d) => (hydro.step === "daily" ? String(d) : String(d).slice(0, 7))}
              tick={tick}
              tickLine={false}
              axisLine={false}
              minTickGap={40}
            />
            <YAxis tick={tick} tickLine={false} axisLine={false} width={44} />
            <RTooltip
              content={<ChartTooltip format={(v) => formatNumber(v, 1)} unit="m³/s" />}
            />
            <Legend wrapperStyle={{ fontSize: 12 }} />
            <Area
              type="monotone"
              dataKey="band"
              name="accepted runs"
              stroke="none"
              fill="hsl(var(--primary))"
              fillOpacity={0.18}
              isAnimationActive={false}
            />
            <Line type="monotone" dataKey="best" name="best accepted run" stroke="hsl(var(--primary))" strokeWidth={1.6} dot={false} isAnimationActive={false} />
            <Line type="monotone" dataKey="observed" name="observed" stroke="hsl(var(--chart-2))" strokeWidth={1.6} dot={false} isAnimationActive={false} connectNulls={false} />
          </ComposedChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
