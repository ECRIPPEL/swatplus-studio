import { useEffect, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, ArrowLeft, ArrowRight, Check, ChevronRight, ListPlus, Lock, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { OBSERVED_ON_HOME } from "@/components/ObservedDataNotice";
import ParameterPickerDialog from "@/components/ParameterPickerDialog";
import {
  activeParameters,
  addParameters,
  coversWindow,
  etCoversWindow,
  outsideLegalRange,
  scaleRows,
  SCALES,
  type CalibrationSetup,
  type ChangeType,
  type ScaleRow,
  type SetupParameter,
} from "@/lib/calibrationSetup";
import { CHANGE_LABEL, compact, legalRangeNote, objectLabel, PARAMETER_NOTE } from "@/lib/parameterNotes";
import NumberField from "@/components/NumberField";
import type { CalibrationScale } from "@/lib/types";
import { cn, formatNumber } from "@/lib/utils";
import { sourceLabel } from "@/lib/et";
import { getRunSetup } from "@/lib/client";
import { printedCounts, withDraft } from "@/lib/runSetup";

// The Calibration screen as four steps, with Back and Next: the observed
// data, the criteria, the parameters of each scale, then the blocks. This
// file holds the step bar and the three setup steps; one step shows at a
// time, and a step locks once a block has run with it.

export type WizardStep = "data" | "criteria" | "parameters" | "calibrate";

export const WIZARD_STEPS: { id: WizardStep; title: string }[] = [
  { id: "data", title: "Data" },
  { id: "criteria", title: "Criteria" },
  { id: "parameters", title: "Parameters" },
  { id: "calibrate", title: "Calibrate" },
];

/** Why a part of the setup can no longer change, or null while it can. */
export type SetupLocks = Record<"criteria" | CalibrationScale, string | null>;

export const SCALE_TITLE: Record<CalibrationScale, string> = {
  annual: "Annual water balance",
  monthly: "Monthly",
  daily: "Daily",
};

const POSITION_LABEL = { inlet: "start", middle: "middle", outlet: "end" } as const;

// ---- the step bar ----

export interface StepState {
  summary: string;
  state: "done" | "todo" | "locked" | "running" | "open";
}

export function StepBar({
  current,
  items,
  onGo,
}: {
  current: WizardStep;
  items: Record<WizardStep, StepState>;
  onGo: (step: WizardStep) => void;
}) {
  return (
    <nav aria-label="Calibration steps">
      <ol className="grid grid-cols-2 gap-2 lg:flex lg:items-center">
        {WIZARD_STEPS.map((s, i) => {
          const item = items[s.id];
          const on = s.id === current;
          return (
            <li key={s.id} className="flex min-w-0 items-center gap-2 lg:flex-1">
              <button
                type="button"
                onClick={() => onGo(s.id)}
                aria-current={on ? "step" : undefined}
                className={cn(
                  "flex min-w-0 flex-1 items-center gap-2.5 rounded-lg border px-3 py-2 text-left transition-colors",
                  on ? "border-primary/50 bg-primary/5" : "border-border hover:bg-muted/40"
                )}
              >
                <StepMark index={i + 1} state={item.state} current={on} />
                <span className="min-w-0">
                  <span className="block text-[13px] font-semibold">{s.title}</span>
                  <span className="block truncate text-[11.5px] text-muted-foreground">{item.summary}</span>
                </span>
              </button>
              {i < WIZARD_STEPS.length - 1 ? (
                <ChevronRight className="hidden h-4 w-4 shrink-0 text-muted-foreground/50 lg:block" />
              ) : null}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

function StepMark({ index, state, current }: { index: number; state: StepState["state"]; current: boolean }) {
  const base = "flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-[11px] font-semibold";
  if (state === "locked")
    return (
      <span className={cn(base, "bg-muted text-muted-foreground")} title="Locked: a block ran with it">
        <Lock className="h-3 w-3" />
      </span>
    );
  if (state === "done")
    return (
      <span className={cn(base, "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300")}>
        <Check className="h-3.5 w-3.5" />
      </span>
    );
  if (state === "running")
    return (
      <span className={cn(base, "bg-amber-500/15")}>
        <span className="h-2 w-2 animate-pulse rounded-full bg-amber-500" />
      </span>
    );
  if (state === "todo")
    return (
      <span className={cn(base, "bg-amber-500/15 text-amber-700 dark:text-amber-300")} title="Something to fix">
        {index}
      </span>
    );
  return <span className={cn(base, current ? "bg-primary text-primary-foreground" : "bg-muted text-muted-foreground")}>{index}</span>;
}

// ---- the frame of a setup step ----

export function StepCard({
  index,
  title,
  desc,
  lock,
  issues,
  warnings = [],
  onBack,
  onNext,
  nextLabel,
  children,
}: {
  index: number;
  title: string;
  desc?: string;
  // a block ran with these choices: the step is shown read-only, without its open issues
  lock: string | null;
  // what must change before block 1 can run
  issues: string[];
  // worth a look, but block nothing; shown in the same box
  warnings?: string[];
  onBack: (() => void) | null;
  onNext: () => void;
  nextLabel: string;
  children: ReactNode;
}) {
  return (
    <Card className="shadow-card">
      <CardHeader className="pb-3">
        <CardTitle className="text-[16px] font-semibold">
          {index} · {title}
        </CardTitle>
        {desc ? <p className="text-[12.5px] text-muted-foreground">{desc}</p> : null}
      </CardHeader>
      <CardContent>
        {children}
        {lock ? null : <Issues issues={[...issues, ...warnings]} />}
        <div className="mt-5 flex items-center justify-between border-t pt-4">
          {onBack ? (
            <Button variant="outline" size="sm" className="gap-1.5" onClick={onBack}>
              <ArrowLeft className="h-3.5 w-3.5" />
              Back
            </Button>
          ) : (
            <span />
          )}
          <Button size="sm" className="gap-1.5" onClick={onNext}>
            {nextLabel}
            <ArrowRight className="h-3.5 w-3.5" />
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}

function Issues({ issues }: { issues: string[] }) {
  if (issues.length === 0) return null;
  return (
    <ul className="mt-4 space-y-1 rounded-md border border-amber-500/30 bg-amber-500/5 px-3 py-2 text-[12px] text-amber-800 dark:text-amber-200">
      {issues.map((text) => (
        <li key={text} className="flex items-start gap-1.5">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          {text}
        </li>
      ))}
    </ul>
  );
}

// ---- step 1: data ----

// What the Run screen sets and every run of the calibration uses: its period,
// SWAT+ program and printed outputs, shown here and changed there.
interface RunSummary {
  start: string;
  end: string;
  warmupYears: number;
  executable: string | null;
  printed: ReturnType<typeof printedCounts>;
}

function useRunSummary(): { run: RunSummary | null; error: string | null } {
  const [run, setRun] = useState<RunSummary | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    getRunSetup().then(
      (s) => {
        const d = s.draft ?? null; // the Run screen as the user left it
        setRun({
          start: d?.start ?? s.start,
          end: d?.end ?? s.end,
          warmupYears: d?.warmupYears ?? s.warmupYears,
          executable: s.executable,
          printed: printedCounts(withDraft(s.outputs, d?.outputs)),
        });
      },
      (err: unknown) => setError(err instanceof Error ? err.message : String(err))
    );
  }, []);
  return { run, error };
}

function SectionTitle({ children }: { children: ReactNode }) {
  return (
    <h3 className="text-[10.5px] font-medium uppercase tracking-[0.14em] text-muted-foreground">{children}</h3>
  );
}

const HEAD = "border-b text-left text-[10.5px] uppercase tracking-[0.1em] text-muted-foreground";

export function DataStep({
  setup,
  onChange,
  locked,
}: {
  setup: CalibrationSetup;
  onChange: (next: CalibrationSetup) => void;
  locked: boolean;
}) {
  const et = setup.et;
  const { run, error } = useRunSummary();
  const exeName = run?.executable ? run.executable.split(/[\\/]/).pop() : null;
  return (
    <div className="space-y-5">
      <section className="space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <SectionTitle>Model run</SectionTitle>
          <Link to="/run" className="flex items-center gap-1 text-[12px] text-primary underline-offset-2 hover:underline">
            Change on the Run screen
            <ArrowRight className="h-3.5 w-3.5" />
          </Link>
        </div>
        {run ? (
          <div className="grid gap-x-6 gap-y-2 rounded-lg border bg-muted/30 px-3 py-2.5 text-[12.5px] md:grid-cols-[max-content_1fr]">
            <span className="text-muted-foreground">Period</span>
            <span>
              <span className="font-mono text-[12px]">{run.start}</span> to{" "}
              <span className="font-mono text-[12px]">{run.end}</span>
              <span className="text-muted-foreground">
                {" "}
                · warm-up {run.warmupYears} {run.warmupYears === 1 ? "year" : "years"}
              </span>
            </span>
            <span className="text-muted-foreground">Executable</span>
            <span className={cn("font-mono text-[12px]", !exeName && "text-amber-700 dark:text-amber-300")} title={run.executable ?? undefined}>
              {exeName ?? "none chosen yet"}
            </span>
            <span className="text-muted-foreground">Outputs to print</span>
            <span className="flex flex-wrap gap-x-3 gap-y-1">
              {run.printed.map((s) => (
                <span key={s.key}>
                  {s.label} <span className="font-mono text-[12px] tabular-nums">{s.count}</span>
                </span>
              ))}
            </span>
          </div>
        ) : (
          <p className={cn("text-[12px]", error ? "text-destructive" : "text-muted-foreground")}>
            {error ? `The Run screen's settings could not be read: ${error}` : "Reading the Run screen's settings…"}
          </p>
        )}
      </section>

      <div className="grid gap-3 text-[12.5px] md:grid-cols-[max-content_1fr] md:items-center md:gap-x-6">
        <span className="font-medium">Period compared</span>
        <span className="flex flex-wrap items-center gap-2">
          <DateField value={setup.window.start} disabled={locked} label="Start of the period compared" onChange={(start) => onChange({ ...setup, window: { ...setup.window, start } })} />
          <span className="text-muted-foreground">to</span>
          <DateField value={setup.window.end} disabled={locked} label="End of the period compared" onChange={(end) => onChange({ ...setup, window: { ...setup.window, end } })} />
          <span
            className="ml-3 flex items-center gap-2"
            title="The years each run simulates before the period compared, so the soil water and the aquifers settle first; they are not compared."
          >
            <span className="text-muted-foreground">warm-up</span>
            <NumberField
              integer
              value={setup.warmupYears}
              disabled={locked}
              label="Warm-up years"
              className="w-[64px]"
              onChange={(v) => onChange({ ...setup, warmupYears: Math.min(50, Math.max(0, Math.round(v))) })}
            />
            <span className="text-muted-foreground">{setup.warmupYears === 1 ? "year" : "years"}</span>
          </span>
        </span>
      </div>

      <section className="space-y-1.5">
        <SectionTitle>Observed streamflow ({setup.stations.length})</SectionTitle>
        {setup.stations.length ? (
          <table className="w-full text-[12.5px]">
            <thead>
              <tr className={HEAD}>
                <th className="py-2 pr-3 font-medium">Station</th>
                <th className="py-2 pr-3 font-medium">Channel</th>
                <th className="py-2 pr-3 font-medium">Position</th>
                <th className="py-2 pr-3 text-right font-medium">Area km²</th>
                <th className="py-2 font-medium">Observed</th>
              </tr>
            </thead>
            <tbody>
              {setup.stations.map((s) => {
                const covered = coversWindow(s, setup);
                return (
                  <tr key={s.code} className="border-b last:border-0">
                    <td className="py-2 pr-3 font-mono text-[12px]">{s.code}</td>
                    <td className="py-2 pr-3 font-mono text-[12px]">{s.channelName}</td>
                    <td className="py-2 pr-3 text-[12px]">{POSITION_LABEL[s.position]}</td>
                    <td className="py-2 pr-3 text-right font-mono text-[12px] tabular-nums">
                      {s.areaKm2 === null ? "–" : formatNumber(s.areaKm2, 0)}
                    </td>
                    <td
                      className={cn(
                        "py-2 font-mono text-[12px]",
                        covered ? "text-muted-foreground" : "text-amber-700 dark:text-amber-300"
                      )}
                    >
                      {s.firstDate.slice(0, 7)} → {s.lastDate.slice(0, 7)}
                      {covered ? "" : " · outside the period"}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        ) : (
          <p className="text-[12.5px] text-muted-foreground">No observed station paired with a channel.</p>
        )}
      </section>

      <section className="space-y-1.5">
        <SectionTitle>Observed ET</SectionTitle>
        {et ? (
          <table className="w-full text-[12.5px]">
            <thead>
              <tr className={HEAD}>
                <th className="py-2 pr-3 font-medium">Source</th>
                <th className="py-2 pr-3 text-right font-medium">LSUs</th>
                <th className="py-2 font-medium">Observed</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td className="py-2 pr-3 text-[12px]">{sourceLabel(et.source)}</td>
                <td className="py-2 pr-3 text-right font-mono text-[12px] tabular-nums">{et.lsus}</td>
                <td
                  className={cn(
                    "py-2 font-mono text-[12px]",
                    etCoversWindow(et, setup) ? "text-muted-foreground" : "text-amber-700 dark:text-amber-300"
                  )}
                >
                  {et.firstDate.slice(0, 7)} → {et.lastDate.slice(0, 7)}
                  {etCoversWindow(et, setup) ? "" : " · outside the period"}
                </td>
              </tr>
            </tbody>
          </table>
        ) : (
          <p className="text-[12.5px] text-muted-foreground">No observed ET in the project.</p>
        )}
      </section>

      <div>
        <Button asChild size="sm" variant="outline" className="h-8 gap-1.5 text-[12.5px]">
          <Link to={OBSERVED_ON_HOME}>
            Import more data on Home
            <ArrowRight className="h-3.5 w-3.5" />
          </Link>
        </Button>
      </div>
    </div>
  );
}

function DateField({
  value,
  disabled,
  label,
  onChange,
}: {
  value: string;
  disabled: boolean;
  label: string;
  onChange: (value: string) => void;
}) {
  return (
    <input
      type="date"
      value={value}
      disabled={disabled}
      aria-label={label}
      onChange={(e) => {
        if (e.target.value) onChange(e.target.value);
      }}
      className="h-8 rounded-md border border-input bg-background px-2 font-mono text-[12px] disabled:border-transparent disabled:bg-transparent"
    />
  );
}

// ---- step 2: criteria ----

const CRITERIA = [
  {
    key: "rc",
    label: "Water volume (RC)",
    hint: "always on",
    title: "Runoff coefficient: the share of the rain that leaves the basin as streamflow. Scored in every block.",
  },
  {
    key: "fit",
    label: "Fit (NSE, KGE)",
    hint: "monthly and daily blocks",
    title: "How closely the simulated flow follows the observed one, month by month or day by day.",
  },
  {
    key: "bfi",
    label: "Baseflow (BFI)",
    hint: "subbasin outlets",
    title: "Baseflow index: the share of the flow that comes from groundwater (Eckhardt filter on the observed daily flow).",
  },
  {
    key: "et",
    label: "Evapotranspiration (ET)",
    hint: "observed ET by LSU",
    title: "Monthly evapotranspiration compared with the observed ET of each landscape unit (LSU): the median relative error of the mean month over the LSUs.",
  },
] as const;

export function CriteriaStep({
  setup,
  onChange,
  locked,
}: {
  setup: CalibrationSetup;
  onChange: (next: CalibrationSetup) => void;
  locked: boolean;
}) {
  const isOn = (key: (typeof CRITERIA)[number]["key"]) => key === "rc" || setup.criteria[key];
  const setOn = (key: "fit" | "bfi" | "et", on: boolean) => onChange({ ...setup, criteria: { ...setup.criteria, [key]: on } });
  const setRole = (code: string, role: "rc" | "fit" | "bfi", on: boolean) =>
    onChange({ ...setup, stations: setup.stations.map((s) => (s.code === code ? { ...s, [role]: on } : s)) });

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 xl:grid-cols-4">
        {CRITERIA.map((c) => {
          const on = isOn(c.key);
          const noEt = c.key === "et" && setup.et === null;
          const disabled = locked || c.key === "rc" || (noEt && !on);
          return (
            <label
              key={c.key}
              title={c.title}
              className={cn(
                "flex items-center gap-2.5 rounded-lg border px-3 py-2",
                on ? "border-primary/40 bg-primary/5" : "border-border",
                disabled ? "cursor-default" : "cursor-pointer hover:bg-muted/40"
              )}
            >
              <input
                type="checkbox"
                className="h-3.5 w-3.5 shrink-0 accent-[hsl(var(--primary))]"
                checked={on}
                disabled={disabled}
                onChange={(e) => {
                  if (c.key !== "rc") setOn(c.key, e.target.checked);
                }}
              />
              <span className="min-w-0">
                <span className="block text-[12.5px] font-medium">{c.label}</span>
                <span className="block text-[11.5px] text-muted-foreground">
                  {noEt ? "no observed ET in the project" : c.hint}
                </span>
              </span>
            </label>
          );
        })}
      </div>

      {setup.stations.length ? (
        <table className="w-full text-[12.5px]">
          <thead>
            <tr className="border-b text-left text-[10.5px] uppercase tracking-[0.1em] text-muted-foreground">
              <th className="py-2 pr-3 font-medium">Station</th>
              <th className="py-2 pr-3 font-medium">Channel</th>
              <th className="py-2 pr-3 text-center font-medium">RC</th>
              <th className="py-2 pr-3 text-center font-medium">Fit</th>
              <th className="py-2 pr-3 text-center font-medium">BFI</th>
            </tr>
          </thead>
          <tbody>
            {setup.stations.map((s) => (
              <tr key={s.code} className="border-b last:border-0">
                <td className="py-2 pr-3 font-mono text-[12px]">{s.code}</td>
                <td className="py-2 pr-3 font-mono text-[12px]">{s.channelName}</td>
                <td className="py-2 pr-3 text-center">
                  <RoleBox checked={s.rc} disabled={locked} label={`Water volume at ${s.code}`} onChange={(on) => setRole(s.code, "rc", on)} />
                </td>
                <td className="py-2 pr-3 text-center">
                  <RoleBox
                    checked={s.fit && setup.criteria.fit}
                    disabled={locked || !setup.criteria.fit}
                    label={`Fit at ${s.code}`}
                    onChange={(on) => setRole(s.code, "fit", on)}
                  />
                </td>
                <td className="whitespace-nowrap py-2 pr-3 text-center" title={s.subbasinOutlet ? undefined : "Not a subbasin outlet: the baseflow index needs one"}>
                  <RoleBox
                    checked={s.bfi && setup.criteria.bfi}
                    disabled={locked || !setup.criteria.bfi || !s.subbasinOutlet}
                    label={`Baseflow at ${s.code}`}
                    onChange={(on) => setRole(s.code, "bfi", on)}
                  />
                  {s.bfi && setup.criteria.bfi && s.observedBfi !== null ? (
                    <span className="ml-1.5 font-mono text-[11px] text-muted-foreground" title="Observed baseflow index">
                      {formatNumber(s.observedBfi, 2)}
                    </span>
                  ) : null}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}
    </div>
  );
}

function RoleBox({
  checked,
  disabled,
  label,
  onChange,
}: {
  checked: boolean;
  disabled: boolean;
  label: string;
  onChange: (on: boolean) => void;
}) {
  return (
    <input
      type="checkbox"
      className="h-3.5 w-3.5 accent-[hsl(var(--primary))] disabled:opacity-40"
      checked={checked}
      disabled={disabled}
      onChange={(e) => onChange(e.target.checked)}
      aria-label={label}
    />
  );
}

// ---- step 3: parameters ----

export function ParametersStep({
  setup,
  onChange,
  locks,
  issues,
  narrowed,
  blocks,
  scale,
  onScale,
}: {
  setup: CalibrationSetup;
  onChange: (next: CalibrationSetup) => void;
  locks: SetupLocks;
  /** What must change at each scale. */
  issues: Record<CalibrationScale, string[]>;
  /** The range a calibration block narrowed a parameter to, for the scale after it. */
  narrowed: (scale: CalibrationScale, key: string) => { min: number; max: number } | null;
  /** Block numbers of each scale: its sensitivity analysis and its calibration. */
  blocks: Record<CalibrationScale, [number, number]>;
  scale: CalibrationScale;
  onScale: (scale: CalibrationScale) => void;
}) {
  const [picking, setPicking] = useState(false);
  useEffect(() => setPicking(false), [scale]);
  const rows = scaleRows(setup, scale);
  const index = SCALES.indexOf(scale);
  const before = index > 0 ? SCALES[index - 1] : null;
  const carried = rows.filter((r) => r.from !== null);
  const own = rows.filter((r) => r.from === null);
  const lock = locks[scale];
  const locked = lock !== null;
  const [sa, cal] = blocks[scale];
  const narrowedBy = before ? blocks[before][1] : null;

  const scaleSetup = setup.scales[scale];
  const update = (next: Partial<typeof scaleSetup>) =>
    onChange({ ...setup, scales: { ...setup.scales, [scale]: { ...scaleSetup, ...next } } });
  const setOwn = (key: string, patch: Partial<SetupParameter>) =>
    update({ own: scaleSetup.own.map((p) => (p.key === key ? { ...p, ...patch } : p)) });
  const removeOwn = (key: string) => update({ own: scaleSetup.own.filter((p) => p.key !== key) });
  const setCarried = (key: string, active: boolean) =>
    update({ dropped: active ? scaleSetup.dropped.filter((k) => k !== key) : [...scaleSetup.dropped, key] });

  return (
    <div>
      <div role="tablist" aria-label="Scale" className="flex flex-wrap gap-1 border-b">
        {SCALES.map((s) => {
          const on = s === scale;
          return (
            <button
              key={s}
              type="button"
              role="tab"
              aria-selected={on}
              onClick={() => onScale(s)}
              className={cn(
                "-mb-px flex items-center gap-1.5 border-b-2 px-3 py-2 text-[13px] transition-colors",
                on ? "border-primary font-semibold text-foreground" : "border-transparent text-muted-foreground hover:text-foreground"
              )}
            >
              {locks[s] ? <Lock className="h-3 w-3" /> : issues[s].length ? <AlertTriangle className="h-3 w-3 text-amber-600" /> : null}
              {SCALE_TITLE[s]}
              <span className="font-mono text-[11px] text-muted-foreground">{activeParameters(setup, s).length}</span>
            </button>
          );
        })}
      </div>

      <p className="mt-3 text-[12px] text-muted-foreground">
        {lock ??
          (before === null
            ? `Blocks ${sa} and ${cal}. Parameters added here carry on to the monthly and daily scales.`
            : `Blocks ${sa} and ${cal}. The ${before} parameters carry on with the ranges block ${narrowedBy} narrows them to; untick one to leave it out from here on.`)}
      </p>

      <table className="mt-2 w-full text-[12.5px]">
        <thead>
          <tr className="whitespace-nowrap border-b text-left text-[10.5px] uppercase tracking-[0.1em] text-muted-foreground">
            <th className="w-9 py-2 pr-2 font-medium">On</th>
            <th className="py-2 pr-3 font-medium">Parameter</th>
            <th className="py-2 pr-3 font-medium">Applies to</th>
            <th className="py-2 pr-3 font-medium">Change</th>
            <th className="py-2 pr-3 font-medium">Range to test</th>
            <th className="w-8 py-2" aria-label="Remove" />
          </tr>
        </thead>
        <tbody>
          {carried.length && own.length ? <GroupRow>From the {before} scale</GroupRow> : null}
          {carried.map((r) => (
            <ParameterRow
              key={`c-${r.parameter.key}`}
              row={r}
              locked={locked}
              range={narrowed(scale, r.parameter.key)}
              narrowedBy={narrowedBy}
              onActive={(active) => setCarried(r.parameter.key, active)}
            />
          ))}
          {carried.length && own.length ? <GroupRow>New at this scale</GroupRow> : null}
          {own.map((r) => (
            <ParameterRow
              key={`o-${r.parameter.key}`}
              row={r}
              locked={locked}
              range={null}
              narrowedBy={null}
              onActive={(active) => setOwn(r.parameter.key, { active })}
              onPatch={(patch) => setOwn(r.parameter.key, patch)}
              onRemove={r.parameter.origin === "added" ? () => removeOwn(r.parameter.key) : undefined}
            />
          ))}
          {rows.length === 0 ? (
            <tr>
              <td colSpan={6} className="py-3 text-[12px] text-muted-foreground">
                No parameter yet.
              </td>
            </tr>
          ) : null}
        </tbody>
      </table>

      {locked ? null : (
        <Button size="sm" variant="outline" className="mt-3 h-8 gap-1.5" onClick={() => setPicking(true)}>
          <ListPlus className="h-3.5 w-3.5" />
          Add parameters
        </Button>
      )}
      {locked ? null : <Issues issues={issues[scale]} />}
      {picking ? (
        <ParameterPickerDialog
          title={`Add parameters · ${SCALE_TITLE[scale].toLowerCase()}`}
          present={new Set(rows.map((r) => r.parameter.name))}
          onAdd={(chosen) => onChange(addParameters(setup, scale, chosen))}
          onClose={() => setPicking(false)}
        />
      ) : null}
    </div>
  );
}

function GroupRow({ children }: { children: ReactNode }) {
  return (
    <tr>
      <td colSpan={6} className="pb-1 pt-3 text-[11px] font-medium uppercase tracking-[0.08em] text-muted-foreground">
        {children}
      </td>
    </tr>
  );
}

function ParameterRow({
  row,
  locked,
  range,
  narrowedBy,
  onActive,
  onPatch,
  onRemove,
}: {
  row: ScaleRow;
  locked: boolean;
  /** The narrowed range of a carried parameter, once its calibration block has finished. */
  range: { min: number; max: number } | null;
  narrowedBy: number | null;
  onActive: (active: boolean) => void;
  onPatch?: (patch: Partial<SetupParameter>) => void;
  onRemove?: () => void;
}) {
  const p = row.parameter;
  const carried = row.from !== null;
  const editable = !locked && !carried && p.active && onPatch !== undefined;
  const invalid = !carried && !(p.min < p.max);
  const outside = !carried && outsideLegalRange(p);
  const note = PARAMETER_NOTE[p.name];
  return (
    <tr className={cn("border-b last:border-0", !p.active && "opacity-50")}>
      <td className="py-1.5 pr-2">
        <input
          type="checkbox"
          className="h-3.5 w-3.5 accent-[hsl(var(--primary))]"
          checked={p.active}
          disabled={locked}
          onChange={(e) => onActive(e.target.checked)}
          aria-label={`Use ${p.key}`}
        />
      </td>
      <td className="py-1.5 pr-3">
        <span
          title={note}
          className={cn("font-mono text-[12px]", note && "cursor-help underline decoration-muted-foreground/40 decoration-dotted underline-offset-4")}
        >
          {p.key}
        </span>
        {p.name !== p.key ? <span className="ml-1.5 font-mono text-[11px] text-muted-foreground">({p.name})</span> : null}
        {p.origin === "added" ? <span className="ml-1.5 text-[11px] text-sky-700 dark:text-sky-300">added</span> : null}
      </td>
      <td className="whitespace-nowrap py-1.5 pr-3 text-[12px] text-muted-foreground">{objectLabel(p.objType)}</td>
      <td className="py-1.5 pr-3">
        {editable ? (
          <select
            value={p.change}
            onChange={(e) => onPatch?.({ change: e.target.value as ChangeType })}
            className="h-7 rounded-md border border-input bg-background px-1.5 text-[12px]"
            aria-label={`How ${p.key} is changed`}
          >
            {Object.entries(CHANGE_LABEL).map(([value, label]) => (
              <option key={value} value={value} title={label}>
                {value}
              </option>
            ))}
          </select>
        ) : (
          <span className="text-[12px] text-muted-foreground" title={CHANGE_LABEL[p.change]}>
            {p.change}
          </span>
        )}
      </td>
      <td className="py-1.5 pr-3">
        {carried ? (
          <span className="whitespace-nowrap text-[12px]">
            {range ? (
              <span className="font-mono">
                {compact(range.min)} to {compact(range.max)}
              </span>
            ) : (
              <span className="text-muted-foreground">set by block {narrowedBy}</span>
            )}
          </span>
        ) : (
          <div>
            <div className="flex items-center gap-1.5 whitespace-nowrap">
              <NumberField value={p.min} invalid={invalid} disabled={!editable} onChange={(min) => onPatch?.({ min })} label={`Lowest ${p.key}`} title={legalRangeNote(p)} className="w-[84px]" />
              <span className="text-muted-foreground">to</span>
              <NumberField value={p.max} invalid={invalid} disabled={!editable} onChange={(max) => onPatch?.({ max })} label={`Highest ${p.key}`} title={legalRangeNote(p)} className="w-[84px]" />
              <span className="w-3 text-[11.5px] text-muted-foreground">{p.change === "pctchg" ? "%" : ""}</span>
            </div>
            {outside ? (
              <div className="mt-0.5 text-[11px] text-amber-700 dark:text-amber-300">
                outside the legal range, {compact(p.absMin)} to {compact(p.absMax)}
              </div>
            ) : null}
          </div>
        )}
      </td>
      <td className="py-1.5 text-right">
        {onRemove && !locked ? (
          <button
            type="button"
            onClick={onRemove}
            className="text-muted-foreground hover:text-foreground"
            aria-label={`Remove ${p.key}`}
            title="Remove"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        ) : null}
      </td>
    </tr>
  );
}
