import { useEffect, useMemo, useState } from "react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip as RTooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Download, Loader2, Plus, Table2, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import ChartTooltip from "@/components/ChartTooltip";
import { exportFilename, getOutputFiles, getOutputSeries, rowsToCsv, saveCsv } from "@/lib/outputs";
import { useProject } from "@/lib/project";
import type { OutputFile, OutputRow } from "@/lib/outputs";
import { formatNumber } from "@/lib/utils";

// Outputs the user picks to plot: one variable of up to twelve objects per
// plot (one axis per plot), and more plots for other variables. Each
// object keeps its colour while others are added or removed.

const MAX_OBJECTS = 12;
const SLOTS = Array.from({ length: MAX_OBJECTS }, (_, i) => i + 1);
// Six colours checked for colour-vision deficiency; objects 7 to 12 take them again, dashed.
const COLOURS = 6;

function seriesColor(slot: number): string {
  return `var(--series-${((slot - 1) % COLOURS) + 1})`;
}

function seriesDash(slot: number): string | undefined {
  return slot > COLOURS ? "6 3" : undefined;
}

interface Picked {
  name: string;
  slot: number;
}

interface PlotConfig {
  id: number;
  file: string;
  variable: string;
  objects: Picked[];
}

function prettyUnit(unit: string | null): string {
  if (!unit) return "";
  return unit.replace("^3", "³").replace("**2", "²").replace("^2", "²").replace("degc", "°C");
}

function firstFile(files: OutputFile[]): OutputFile | undefined {
  return files.find((f) => f.name === "channel_sdmorph_mon") ?? files[0];
}

export default function OutputPlotsCard({ suggested = [] }: { suggested?: string[] }) {
  const [files, setFiles] = useState<OutputFile[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [plots, setPlots] = useState<PlotConfig[]>([]);
  const [nextId, setNextId] = useState(1);

  useEffect(() => {
    getOutputFiles().then(
      (found) => {
        setFiles(found);
        const file = firstFile(found);
        if (file) {
          const start = suggested.filter((s) => file.objects.includes(s)).slice(0, 1);
          setPlots([
            {
              id: 0,
              file: file.name,
              variable: file.variables[0]?.name ?? "",
              objects: start.map((name, i) => ({ name, slot: SLOTS[i] })),
            },
          ]);
        }
      },
      (err: unknown) => setError(err instanceof Error ? err.message : String(err))
    );
  }, []);

  const addPlot = () => {
    const file = files ? firstFile(files) : undefined;
    if (!file) return;
    setPlots((now) => [
      ...now,
      { id: nextId, file: file.name, variable: file.variables[0]?.name ?? "", objects: [] },
    ]);
    setNextId((n) => n + 1);
  };

  return (
    <Card result className="shadow-card">
      <CardHeader className="pb-2">
        <CardTitle className="text-[14px] font-semibold">Model outputs</CardTitle>
        <div className="text-[11.5px] text-muted-foreground">
          Plot any variable of the channel, aquifer and HRU outputs SWAT+ printed by day or
          month: pick the output, the variable and up to twelve objects.
        </div>
      </CardHeader>
      <CardContent className="space-y-6">
        {error ? <p className="text-[12.5px] text-muted-foreground">{error}</p> : null}
        {files && files.length === 0 ? (
          <p className="text-[12.5px] text-muted-foreground">
            The last run printed no channel, aquifer or HRU output by day or month. Tick them on
            the Run tab (channel_sd, aquifer, hru_pw) and run SWAT+ again.
          </p>
        ) : null}
        {files
          ? plots.map((plot) => (
              <OutputPlot
                key={plot.id}
                files={files}
                plot={plot}
                suggested={suggested}
                onChange={(next) => setPlots((now) => now.map((p) => (p.id === plot.id ? next : p)))}
                onRemove={
                  plots.length > 1 ? () => setPlots((now) => now.filter((p) => p.id !== plot.id)) : null
                }
              />
            ))
          : !error && <div className="h-[280px] animate-pulse bg-muted/40" />}
        {files && files.length ? (
          <Button size="sm" variant="outline" className="gap-1.5" onClick={addPlot}>
            <Plus className="h-3.5 w-3.5" />
            Add another plot
          </Button>
        ) : null}
      </CardContent>
    </Card>
  );
}

function OutputPlot({
  files,
  plot,
  suggested,
  onChange,
  onRemove,
}: {
  files: OutputFile[];
  plot: PlotConfig;
  suggested: string[];
  onChange: (next: PlotConfig) => void;
  onRemove: (() => void) | null;
}) {
  const file = files.find((f) => f.name === plot.file) ?? files[0];
  const variable = file.variables.find((v) => v.name === plot.variable) ?? file.variables[0];
  const [draft, setDraft] = useState("");
  const [rows, setRows] = useState<OutputRow[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [table, setTable] = useState(false);
  const [saved, setSaved] = useState<string | null>(null);
  const { project } = useProject();
  const names = plot.objects.map((o) => o.name);
  const key = `${file.name}|${variable?.name}|${names.join(",")}`;

  useEffect(() => {
    if (!variable || names.length === 0) {
      setRows(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setProblem(null);
    getOutputSeries(file.name, variable.name, names).then(
      (data) => {
        if (!cancelled) setRows(data);
      },
      (err: unknown) => {
        if (!cancelled) setProblem(err instanceof Error ? err.message : String(err));
      }
    ).finally(() => {
      if (!cancelled) setLoading(false);
    });
    return () => {
      cancelled = true;
    };
  }, [key]);

  const add = (name: string) => {
    const clean = name.trim();
    if (!clean || names.includes(clean) || plot.objects.length >= MAX_OBJECTS) return;
    if (!file.objects.includes(clean)) {
      setProblem(`${file.label} has no object ${clean}.`);
      return;
    }
    const used = new Set(plot.objects.map((o) => o.slot));
    const slot = SLOTS.find((s) => !used.has(s)) ?? 1;
    onChange({ ...plot, objects: [...plot.objects, { name: clean, slot }] });
    setDraft("");
    setProblem(null);
  };

  const exportCsv = async () => {
    if (!rows || !variable) return;
    setProblem(null);
    try {
      const path = await saveCsv(
        exportFilename(project?.name ?? "project", file.name, variable.name),
        rowsToCsv(rows, names)
      );
      setSaved(path);
    } catch (err) {
      setProblem(err instanceof Error ? err.message : String(err));
    }
  };

  const remove = (name: string) =>
    onChange({ ...plot, objects: plot.objects.filter((o) => o.name !== name) });

  const changeFile = (name: string) => {
    const next = files.find((f) => f.name === name) ?? file;
    const kept = plot.objects.filter((o) => next.objects.includes(o.name));
    const sameVariable = next.variables.some((v) => v.name === plot.variable);
    onChange({
      ...plot,
      file: next.name,
      variable: sameVariable ? plot.variable : (next.variables[0]?.name ?? ""),
      objects: kept,
    });
  };

  const unit = prettyUnit(variable?.unit ?? null);
  const quick = suggested.filter((s) => file.objects.includes(s) && !names.includes(s));
  const listId = `objects-${plot.id}`;
  const daily = file.step === "daily";
  const shown = useMemo(() => rows ?? [], [rows]);

  return (
    <div className="space-y-3 border border-border/70 p-3">
      <div className="flex flex-wrap items-end gap-2">
        <label className="space-y-1">
          <span className="block text-[11px] text-muted-foreground">Output</span>
          <select
            value={file.name}
            onChange={(e) => changeFile(e.target.value)}
            className="h-8 rounded-md border border-input bg-background px-2 text-[12.5px]"
          >
            {files.map((f) => (
              <option key={f.name} value={f.name}>
                {f.label}
              </option>
            ))}
          </select>
        </label>
        <label className="space-y-1">
          <span className="block text-[11px] text-muted-foreground">Variable</span>
          <select
            value={variable?.name}
            onChange={(e) => onChange({ ...plot, variable: e.target.value })}
            className="h-8 rounded-md border border-input bg-background px-2 font-mono text-[12.5px]"
          >
            {file.variables.map((v) => (
              <option key={v.name} value={v.name}>
                {v.name}
                {v.unit ? ` (${prettyUnit(v.unit)})` : ""}
              </option>
            ))}
          </select>
        </label>
        <label className="space-y-1">
          <span className="block text-[11px] text-muted-foreground">
            Add an object ({plot.objects.length} of {MAX_OBJECTS})
          </span>
          <div className="flex gap-1.5">
            <input
              list={listId}
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") add(draft);
              }}
              placeholder={file.objects[0] ?? ""}
              disabled={plot.objects.length >= MAX_OBJECTS}
              className="h-8 w-[130px] rounded-md border border-input bg-background px-2 font-mono text-[12.5px]"
            />
            <datalist id={listId}>
              {file.objects.map((o) => (
                <option key={o} value={o} />
              ))}
            </datalist>
            <Button
              size="sm"
              variant="outline"
              className="h-8"
              onClick={() => add(draft)}
              disabled={plot.objects.length >= MAX_OBJECTS}
            >
              Add
            </Button>
          </div>
        </label>
        <div className="ml-auto flex gap-1.5">
          <Button
            size="sm"
            variant={table ? "default" : "outline"}
            className="h-8 gap-1.5"
            onClick={() => setTable((v) => !v)}
            disabled={!rows}
          >
            <Table2 className="h-3.5 w-3.5" />
            Table
          </Button>
          <Button
            size="sm"
            variant="outline"
            className="h-8 gap-1.5"
            onClick={() => void exportCsv()}
            disabled={!rows || names.length === 0}
            title="Save the series of this plot as CSV: Date, then one column per object"
          >
            <Download className="h-3.5 w-3.5" />
            Export CSV
          </Button>
          {onRemove ? (
            <Button size="sm" variant="outline" className="h-8" onClick={onRemove} title="Remove this plot">
              <X className="h-3.5 w-3.5" />
            </Button>
          ) : null}
        </div>
      </div>

      {saved ? (
        <div className="text-[11.5px] text-muted-foreground">
          Saved <span className="break-all font-mono">{saved}</span>
        </div>
      ) : null}

      <div className="flex flex-wrap items-center gap-1.5 text-[12px]">
        {plot.objects.map((o) => (
          <span
            key={o.name}
            className="inline-flex items-center gap-1.5 rounded-md border border-border/70 bg-card px-2 py-0.5 font-mono"
          >
            <span
              className="h-0 w-3.5 border-t-2"
              style={{ borderColor: seriesColor(o.slot), borderTopStyle: seriesDash(o.slot) ? "dashed" : "solid" }}
            />
            {o.name}
            <button
              type="button"
              onClick={() => remove(o.name)}
              className="text-muted-foreground hover:text-foreground"
              aria-label={`Remove ${o.name}`}
            >
              <X className="h-3 w-3" />
            </button>
          </span>
        ))}
        {quick.length && plot.objects.length < MAX_OBJECTS ? (
          <span className="text-[11.5px] text-muted-foreground">
            Gauge channels:{" "}
            {quick.slice(0, 8).map((q) => (
              <button
                key={q}
                type="button"
                onClick={() => add(q)}
                className="mr-1.5 font-mono underline-offset-2 hover:text-foreground hover:underline"
              >
                {q}
              </button>
            ))}
          </span>
        ) : null}
        {loading ? <Loader2 className="h-3.5 w-3.5 animate-spin text-muted-foreground" /> : null}
      </div>
      {problem ? <p className="text-[12px] text-destructive">{problem}</p> : null}

      {plot.objects.length === 0 ? (
        <div className="flex h-[200px] items-center justify-center border border-dashed text-[12.5px] text-muted-foreground">
          Add an object to plot its {variable?.name}.
        </div>
      ) : table ? (
        <div className="max-h-[300px] overflow-auto border">
          <table className="w-full text-[12px]">
            <thead className="sticky top-0 bg-card">
              <tr className="border-b text-left text-[10.5px] uppercase tracking-[0.1em] text-muted-foreground">
                <th className="px-3 py-1.5 font-medium">Date</th>
                {plot.objects.map((o) => (
                  <th key={o.name} className="px-3 py-1.5 text-right font-medium">
                    {o.name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {shown.map((r) => (
                <tr key={r.date} className="border-b last:border-0">
                  <td className="px-3 py-1 font-mono">{r.date}</td>
                  {plot.objects.map((o) => (
                    <td key={o.name} className="px-3 py-1 text-right font-mono tabular-nums">
                      {typeof r[o.name] === "number" ? formatNumber(r[o.name] as number, 3) : "–"}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div>
          <div className="mb-1 font-mono text-[11px] text-muted-foreground">
            {variable?.name}
            {unit ? ` (${unit})` : ""} · {daily ? "daily" : "monthly"}
          </div>
          <div className="h-[260px]">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={shown} margin={{ top: 8, right: 12, bottom: 4, left: 0 }}>
                <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="hsl(var(--chart-grid))" />
                <XAxis
                  dataKey="date"
                  tickFormatter={(d) => (daily ? (d as string).slice(0, 7) : (d as string).slice(0, 7))}
                  tickLine={false}
                  axisLine={false}
                  tick={{ fontSize: 11, fill: "hsl(var(--muted-foreground))" }}
                  minTickGap={48}
                />
                <YAxis
                  tickLine={false}
                  axisLine={false}
                  tick={{ fontSize: 11, fill: "hsl(var(--muted-foreground))" }}
                  width={48}
                />
                <RTooltip
                  cursor={{ stroke: "hsl(var(--muted-foreground))", strokeWidth: 1 }}
                  content={<ChartTooltip formatter={(v) => `${formatNumber(v, 3)}${unit ? ` ${unit}` : ""}`} />}
                />
                {plot.objects.map((o) => (
                  <Line
                    key={o.name}
                    type="monotone"
                    dataKey={o.name}
                    name={o.name}
                    stroke={seriesColor(o.slot)}
                    strokeDasharray={seriesDash(o.slot)}
                    strokeWidth={2}
                    dot={false}
                    activeDot={{ r: 4, strokeWidth: 2, stroke: "hsl(var(--card))" }}
                    connectNulls={false}
                    isAnimationActive={false}
                  />
                ))}
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}
    </div>
  );
}
