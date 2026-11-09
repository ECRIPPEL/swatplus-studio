import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Loader2,
  Play,
  Square,
  TriangleAlert,
  XCircle,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import PageHeader from "@/components/PageHeader";
import { getRunSetup, getRunStatus, startRun, stopRun } from "@/lib/client";
import type { PrintObject, PrintOptions, RunSetup, RunStatus } from "@/lib/types";
import { cn } from "@/lib/utils";

// The Run tab: the outputs SWAT+ prints (the print.prt choices, as the
// SWAT+ Editor offers them), the executable of this computer, one button
// and the run's progress.

type Step = "daily" | "monthly" | "yearly" | "avann";
const STEPS: { key: Step; label: string }[] = [
  { key: "daily", label: "Daily" },
  { key: "monthly", label: "Monthly" },
  { key: "yearly", label: "Yearly" },
  { key: "avann", label: "Avg. annual" },
];

// print.prt object rows, grouped as the SWAT+ Editor lists them.
const GROUPS: { label: string; match: (name: string) => boolean; folded?: boolean }[] = [
  { label: "Basin", match: (n) => n.startsWith("basin_") && !/_(salt|cs)$/.test(n) },
  { label: "Regions", match: (n) => n.startsWith("region_") },
  { label: "Landscape units", match: (n) => n.startsWith("lsunit_") },
  { label: "HRUs", match: (n) => n.startsWith("hru_") && !/_(salt|cs)$/.test(n) },
  { label: "HRU-lte", match: (n) => n.startsWith("hru-lte_") },
  { label: "Channels", match: (n) => n === "channel" || n === "channel_sd" },
  { label: "Aquifers, reservoirs and point sources", match: (n) => ["aquifer", "reservoir", "recall"].includes(n) },
  { label: "Routing", match: (n) => ["hyd", "ru", "water_allo"].includes(n) },
  { label: "Pesticides", match: (n) => n === "pest" },
  { label: "Salts", match: (n) => n.endsWith("_salt"), folded: true },
  { label: "Constituents", match: (n) => n.endsWith("_cs"), folded: true },
  { label: "Groundwater flow (gwflow)", match: (n) => n.startsWith("gwflow_"), folded: true },
];

const SUFFIX: Record<string, string> = {
  wb: "water balance",
  nb: "nutrient balance",
  ls: "losses",
  pw: "plant and weather",
  aqu: "aquifers",
  res: "reservoirs",
  cha: "channels",
  sd_cha: "SWAT-DEG channels",
  psc: "point sources",
};
const NAMED: Record<string, string> = {
  channel: "channels (cha)",
  channel_sd: "SWAT-DEG channels (channel_sd, channel_sdmorph)",
  aquifer: "aquifers",
  reservoir: "reservoirs",
  recall: "point sources and inlets",
  hyd: "hydrographs of the objects",
  ru: "routing units",
  water_allo: "water allocation",
  pest: "pesticides",
};

function describe(name: string): string {
  if (NAMED[name]) return NAMED[name];
  const suffix = name.replace(/^(basin|region|lsunit|hru-lte|hru)_/, "");
  return SUFFIX[suffix] ?? "";
}

// What SWAT+ai reads from a run: gauge fits, balances, the Editor-check
// rules, LAI curves, crop and management logs.
const SWATAI_READS: Record<string, Step[]> = {
  channel_sd: ["daily", "monthly", "avann"],
  aquifer: ["daily", "avann"],
  hru_wb: ["avann"],
  hru_nb: ["avann"],
  hru_ls: ["avann"],
  hru_pw: ["monthly", "avann"],
  basin_wb: ["avann"],
  basin_nb: ["avann"],
  basin_ls: ["avann"],
  basin_pw: ["avann"],
  basin_aqu: ["avann"],
  basin_res: ["avann"],
  basin_sd_cha: ["avann"],
  basin_psc: ["avann"],
  reservoir: ["avann"],
  recall: ["avann"],
};

const OPTIONS: { key: keyof PrintOptions; label: string; field: string }[] = [
  { key: "csvout", label: "CSV copies of the output files", field: "csvout" },
  { key: "cropYld", label: "Crop yields", field: "crop_yld" },
  { key: "mgtout", label: "Management operations log", field: "mgtout" },
  { key: "hydcon", label: "Hydrograph connections", field: "hydcon" },
  { key: "fdcout", label: "Flow duration curves", field: "fdcout" },
];

export default function Run() {
  const [setup, setSetup] = useState<RunSetup | null>(null);
  const [outputs, setOutputs] = useState<PrintObject[]>([]);
  const [options, setOptions] = useState<PrintOptions | null>(null);
  const [executable, setExecutable] = useState<string>("");
  const [status, setStatus] = useState<RunStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [unfolded, setUnfolded] = useState<Record<string, boolean>>({});
  const poll = useRef<number | null>(null);

  useEffect(() => {
    getRunSetup().then(
      (s) => {
        setSetup(s);
        setOutputs(s.outputs);
        setOptions(s.options);
        setExecutable(s.executable ?? s.executables[0]?.path ?? "");
      },
      (err: unknown) => setError(err instanceof Error ? err.message : String(err))
    );
    getRunStatus().then(setStatus, () => undefined);
  }, []);

  const running = status?.state === "running";
  useEffect(() => {
    if (!running) return;
    poll.current = window.setInterval(() => {
      getRunStatus().then(setStatus, () => undefined);
    }, 1000);
    return () => {
      if (poll.current !== null) window.clearInterval(poll.current);
    };
  }, [running]);

  const toggle = (name: string, step: Step) =>
    setOutputs((rows) => rows.map((r) => (r.name === name ? { ...r, [step]: !r[step] } : r)));

  const setColumn = (step: Step, value: boolean, names: string[]) =>
    setOutputs((rows) => rows.map((r) => (names.includes(r.name) ? { ...r, [step]: value } : r)));

  const tickWhatWeRead = () => {
    setOutputs((rows) =>
      rows.map((r) => {
        const steps = SWATAI_READS[r.name];
        if (!steps) return r;
        return { ...r, ...Object.fromEntries(steps.map((s) => [s, true])) };
      })
    );
    setOptions((o) => (o ? { ...o, cropYld: true, mgtout: true } : o));
  };

  const run = async () => {
    if (!options || !executable) return;
    setError(null);
    try {
      setStatus(await startRun({ executable, outputs, options }));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const stop = async () => {
    try {
      setStatus(await stopRun());
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const grouped = useMemo(() => {
    const used = new Set<string>();
    const groups = GROUPS.map((g) => {
      const rows = outputs.filter((r) => !used.has(r.name) && g.match(r.name));
      rows.forEach((r) => used.add(r.name));
      return { ...g, rows };
    });
    const other = outputs.filter((r) => !used.has(r.name));
    if (other.length) groups.push({ label: "Other", match: () => false, rows: other });
    return groups.filter((g) => g.rows.length);
  }, [outputs]);

  const chosen = setup?.executables.find((e) => e.path === executable) ?? null;
  const revisionMismatch =
    chosen?.revision && setup?.projectRevision && !chosen.revision.startsWith(setup.projectRevision);

  return (
    <div className="mx-auto max-w-[1280px] space-y-6">
      <PageHeader
        overline="Run"
        title="Run SWAT+"
        desc="Choose what SWAT+ prints and run the project with this computer's SWAT+. The choices are written to print.prt before the run, and the outputs go to the project's TxtInOut."
        actions={
          running ? (
            <Button variant="outline" className="gap-1.5" onClick={() => void stop()}>
              <Square className="h-3.5 w-3.5" />
              Stop
            </Button>
          ) : (
            <Button className="gap-1.5" onClick={() => void run()} disabled={!setup || !executable}>
              <Play className="h-3.5 w-3.5" />
              Run SWAT+
            </Button>
          )
        }
      />

      {error ? <p className="text-[12.5px] text-destructive">{error}</p> : null}
      {status && status.state !== "idle" ? <RunProgress status={status} /> : null}

      <div className="grid gap-3 md:grid-cols-[1.6fr_1fr]">
        <Card className="shadow-card">
          <CardHeader className="pb-2">
            <CardTitle className="text-[14px] font-semibold">SWAT+ executable</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2">
            {setup?.executables.length ? (
              <select
                value={executable}
                onChange={(e) => setExecutable(e.target.value)}
                disabled={running}
                className="h-9 w-full rounded-md border border-input bg-background px-2 text-[12.5px]"
                aria-label="SWAT+ executable"
              >
                {setup.executables.map((e) => (
                  <option key={e.path} value={e.path}>
                    {e.label}
                  </option>
                ))}
              </select>
            ) : (
              <p className="text-[12.5px] text-muted-foreground">
                {setup ? "No SWAT+ executable was found on this computer." : "Looking for SWAT+…"}
              </p>
            )}
            {chosen ? (
              <div className="truncate font-mono text-[11px] text-muted-foreground" title={chosen.path}>
                {chosen.path}
              </div>
            ) : null}
            {revisionMismatch ? (
              <div className="flex items-start gap-1.5 text-[12px] text-amber-700 dark:text-amber-300">
                <TriangleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                The project was written for SWAT+ rev. {setup?.projectRevision}; this executable is
                rev. {chosen?.revision}.
              </div>
            ) : null}
          </CardContent>
        </Card>
        <Card className="shadow-card">
          <CardHeader className="pb-2">
            <CardTitle className="text-[14px] font-semibold">Simulation</CardTitle>
          </CardHeader>
          <CardContent className="space-y-1 text-[12.5px]">
            {setup ? (
              <>
                <div className="font-mono">
                  {setup.start} → {setup.end}
                </div>
                <div className="text-muted-foreground">
                  {setup.warmupYears} warm-up year{setup.warmupYears === 1 ? "" : "s"}, outputs
                  printed from {Number(setup.start.slice(0, 4)) + setup.warmupYears}
                </div>
                <div className="text-[11px] text-muted-foreground">time.sim and print.prt</div>
              </>
            ) : (
              <div className="text-muted-foreground">…</div>
            )}
          </CardContent>
        </Card>
      </div>

      <Card className="shadow-card">
        <CardHeader className="flex flex-row items-start justify-between gap-3 pb-2">
          <div>
            <CardTitle className="text-[14px] font-semibold">Outputs to print</CardTitle>
            <div className="mt-0.5 text-[11.5px] text-muted-foreground">
              The objects of print.prt and the steps each is printed at. A dot marks what SWAT+ai
              reads for its checks, balances and gauges.
            </div>
          </div>
          <Button size="sm" variant="outline" className="shrink-0" onClick={tickWhatWeRead} disabled={running}>
            Tick what SWAT+ai reads
          </Button>
        </CardHeader>
        <CardContent>
          <table className="w-full text-[12.5px]">
            <thead>
              <tr className="border-b text-left text-[10.5px] uppercase tracking-[0.1em] text-muted-foreground">
                <th className="py-2 pr-3 font-medium">Object</th>
                {STEPS.map((s) => (
                  <th key={s.key} className="w-[96px] py-2 text-center font-medium">
                    {s.label}
                  </th>
                ))}
              </tr>
            </thead>
            {grouped.map((g) => {
              const open = !g.folded || unfolded[g.label];
              const names = g.rows.map((r) => r.name);
              return (
                <tbody key={g.label}>
                  <tr className="border-b bg-muted/30">
                    <td className="py-1.5 pr-3">
                      <button
                        type="button"
                        className="flex items-center gap-1 text-[11.5px] font-medium"
                        onClick={() => setUnfolded((u) => ({ ...u, [g.label]: !open }))}
                      >
                        {open ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
                        {g.label}
                        <span className="font-normal text-muted-foreground">· {g.rows.length}</span>
                      </button>
                    </td>
                    {STEPS.map((s) => {
                      const all = g.rows.every((r) => r[s.key]);
                      return (
                        <td key={s.key} className="py-1.5 text-center">
                          <input
                            type="checkbox"
                            className="h-3.5 w-3.5 accent-[hsl(var(--primary))]"
                            checked={all}
                            onChange={() => setColumn(s.key, !all, names)}
                            disabled={running}
                            aria-label={`${s.label}: every ${g.label} object`}
                          />
                        </td>
                      );
                    })}
                  </tr>
                  {open
                    ? g.rows.map((r) => (
                        <tr key={r.name} className="border-b last:border-0">
                          <td className="py-1.5 pl-5 pr-3">
                            <span className="font-mono text-[12px]">{r.name}</span>
                            {SWATAI_READS[r.name] ? (
                              <span
                                className="ml-1.5 inline-block h-1.5 w-1.5 rounded-full bg-primary align-middle"
                                title={`SWAT+ai reads it (${SWATAI_READS[r.name].join(", ")})`}
                              />
                            ) : null}
                            <span className="ml-2 text-[11.5px] text-muted-foreground">{describe(r.name)}</span>
                          </td>
                          {STEPS.map((s) => (
                            <td key={s.key} className="py-1.5 text-center">
                              <input
                                type="checkbox"
                                className="h-3.5 w-3.5 accent-[hsl(var(--primary))]"
                                checked={r[s.key]}
                                onChange={() => toggle(r.name, s.key)}
                                disabled={running}
                                aria-label={`${r.name} ${s.label}`}
                              />
                            </td>
                          ))}
                        </tr>
                      ))
                    : null}
                </tbody>
              );
            })}
          </table>
          <p className="mt-2 text-[11px] text-muted-foreground">
            Daily outputs of every HRU or channel can take several GB on a large basin.
          </p>

          {options ? (
            <div className="mt-4 border-t pt-3">
              <div className="mb-2 text-[11.5px] font-medium">Other outputs</div>
              <div className="flex flex-wrap gap-x-6 gap-y-2">
                {OPTIONS.map((o) => (
                  <label key={o.key} className="flex cursor-pointer items-center gap-2 text-[12.5px]">
                    <input
                      type="checkbox"
                      className="h-3.5 w-3.5 accent-[hsl(var(--primary))]"
                      checked={options[o.key]}
                      onChange={() => setOptions({ ...options, [o.key]: !options[o.key] })}
                      disabled={running}
                    />
                    {o.label}
                    <span className="font-mono text-[11px] text-muted-foreground">{o.field}</span>
                  </label>
                ))}
              </div>
            </div>
          ) : null}
        </CardContent>
      </Card>
    </div>
  );
}

function elapsed(status: RunStatus): string {
  if (!status.startedAt) return "";
  const end = status.finishedAt ? Date.parse(status.finishedAt) : Date.now();
  const seconds = Math.max(0, Math.round((end - Date.parse(status.startedAt)) / 1000));
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return m ? `${m} min ${s} s` : `${s} s`;
}

function RunProgress({ status }: { status: RunStatus }) {
  const [showLog, setShowLog] = useState(false);
  const fraction =
    status.state === "done"
      ? 1
      : status.yearIndex && status.years
        ? (status.yearIndex - 0.5) / status.years
        : 0;
  return (
    <Card className="shadow-card">
      <CardContent className="space-y-2 p-4">
        <div className="flex items-center justify-between gap-3 text-[13px]">
          <div className="flex items-center gap-2 font-medium">
            {status.state === "running" ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin text-primary" />
                Running SWAT+ · year {status.yearIndex} of {status.years}
                {status.year ? ` (${status.year})` : ""}
              </>
            ) : status.state === "done" ? (
              <>
                <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                SWAT+ finished in {elapsed(status)}
              </>
            ) : status.state === "stopped" ? (
              <>
                <Square className="h-4 w-4 text-muted-foreground" />
                Stopped after {elapsed(status)}
              </>
            ) : (
              <>
                <XCircle className="h-4 w-4 text-destructive" />
                SWAT+ stopped with an error
              </>
            )}
          </div>
          <div className="flex items-center gap-3">
            {status.state === "running" ? (
              <span className="font-mono text-[12px] tabular-nums text-muted-foreground">{elapsed(status)}</span>
            ) : null}
            {status.state === "done" ? (
              <Button asChild size="sm">
                <Link to="/evaluation">Open Evaluation</Link>
              </Button>
            ) : null}
          </div>
        </div>
        <div className="h-1.5 overflow-hidden rounded-full bg-muted">
          <div
            className={cn(
              "h-full rounded-full transition-[width] duration-500",
              status.state === "failed" ? "bg-destructive" : "bg-primary"
            )}
            style={{ width: `${Math.max(2, fraction * 100)}%` }}
          />
        </div>
        {status.error ? <p className="text-[12px] text-destructive">{status.error}</p> : null}
        <button
          type="button"
          onClick={() => setShowLog((v) => !v)}
          className="text-[11.5px] text-muted-foreground underline-offset-2 hover:text-foreground hover:underline"
        >
          {showLog ? "Hide the SWAT+ messages" : "Show the SWAT+ messages"}
        </button>
        {showLog ? (
          <pre className="max-h-40 overflow-auto rounded-md bg-muted px-3 py-2 font-mono text-[11px] leading-relaxed">
            {status.log.join("\n")}
          </pre>
        ) : null}
      </CardContent>
    </Card>
  );
}
