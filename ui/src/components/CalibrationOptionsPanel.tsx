import { useEffect, useRef, useState, type ReactNode } from "react";
import { CheckCircle2, Loader2, TriangleAlert } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import {
  getCalibrationOptions,
  saveCalibrationOptions,
  type FitLimits,
  type MethodValues,
  type Narrowing,
  type SamplingMethod,
  type Tolerances,
} from "@/lib/calibrationOptions";
import { useProject } from "@/lib/project";
import { cn } from "@/lib/utils";

// The advanced options of a calibration, for the open project. While "Use
// the standard method" is ticked the fields show the standard values and
// cannot be edited; unticking it warns that the method is no longer the
// standard one, then the user's own values are edited and saved as typed.

const SAMPLING: { id: SamplingMethod; label: string; desc: string }[] = [
  {
    id: "lhs",
    label: "Latin hypercube (LHS)",
    desc: "spreads the sets evenly over every parameter's range",
  },
  {
    id: "random",
    label: "Simple random",
    desc: "independent uniform draws for every set",
  },
];

const CLASSES: { key: keyof Narrowing; label: string }[] = [
  { key: "highInteraction", label: "High importance, with interaction" },
  { key: "high", label: "High importance" },
  { key: "low", label: "Low importance" },
  { key: "notScreened", label: "Not screened" },
];

const TARGETS: { key: keyof Tolerances; title: string; desc: string }[] = [
  {
    key: "rc",
    title: "Runoff coefficient (RC)",
    desc: "The share of the rain that becomes streamflow over the whole period: the long-term water volume at the outlet.",
  },
  {
    key: "bfi",
    title: "Baseflow index (BFI)",
    desc: "The share of the streamflow that comes from groundwater, at the gauges chosen for it.",
  },
  {
    key: "et",
    title: "Evapotranspiration (ET)",
    desc: "The mean ET of the subbasins, when observed ET is given.",
  },
];

const SCALES: { key: "monthly" | "daily"; label: string }[] = [
  { key: "monthly", label: "Monthly streamflow" },
  { key: "daily", label: "Daily streamflow" },
];

const FITS: { key: keyof FitLimits; label: string }[] = [
  { key: "nse", label: "NSE" },
  { key: "kge", label: "KGE" },
];

type Problems = Partial<Record<string, string>>;

/** What is wrong with the values, by field; empty when they can be saved. */
function problemsOf(v: MethodValues): Problems {
  const problems: Problems = {};
  if (!Number.isInteger(v.runs) || v.runs < 2) problems.runs = "A whole number, 2 or more.";
  if (!Number.isInteger(v.trajectories) || v.trajectories < 2) {
    problems.trajectories = "A whole number, 2 or more.";
  }
  if (!(v.delta > 0 && v.delta < 1)) problems.delta = "Between 0 and 1 (for example 0.2).";
  for (const { key } of TARGETS) {
    if (!(v.tolerances[key] > 0 && v.tolerances[key] <= 1000)) {
      problems[`tolerance.${key}`] = "A percentage above 0 (for example 20).";
    }
  }
  for (const { key } of SCALES) {
    const { nse, kge } = v.fit[key];
    if (!(nse >= 0 && nse <= 1 && kge >= 0 && kge <= 1)) {
      problems[`fit.${key}`] = "Between 0 and 1 (1 is a perfect fit).";
    }
  }
  for (const { key } of CLASSES) {
    const { low, high } = v.narrowing[key];
    if (!(low >= 0 && high <= 100 && low < high)) {
      problems[key] = "From 0 to 100, the first below the second.";
    }
  }
  return problems;
}

function NumberInput({
  value,
  onChange,
  disabled,
  invalid,
  step = "1",
  label,
}: {
  value: number;
  onChange: (value: number) => void;
  disabled: boolean;
  invalid?: boolean;
  step?: string;
  label: string;
}) {
  return (
    <input
      type="number"
      step={step}
      aria-label={label}
      value={Number.isNaN(value) ? "" : value}
      disabled={disabled}
      onChange={(e) => onChange(e.target.value === "" ? Number.NaN : Number(e.target.value))}
      className={cn(
        "h-8 w-[92px] rounded-md border bg-background px-2 font-mono text-[12.5px] tabular-nums outline-none focus:ring-1 focus:ring-primary disabled:cursor-not-allowed disabled:bg-muted/40 disabled:text-muted-foreground",
        invalid ? "border-red-500" : "border-input"
      )}
    />
  );
}

/** One option: its name and meaning on the left, its control on the right. */
function Option({
  title,
  desc,
  problem,
  changed,
  children,
}: {
  title: string;
  desc: ReactNode;
  problem?: string;
  /** The standard value, shown when the user's differs from it. */
  changed?: string | null;
  children: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-start gap-x-6 gap-y-2 py-3">
      <div className="min-w-[240px] flex-1">
        <div className="text-[13px] font-medium">{title}</div>
        <div className="mt-0.5 text-[12px] leading-relaxed text-muted-foreground">{desc}</div>
        {problem ? <div className="mt-1 text-[12px] text-destructive">{problem}</div> : null}
      </div>
      <div className="flex shrink-0 flex-col items-end gap-1">
        {children}
        {changed ? (
          <span className="text-[11px] text-amber-700 dark:text-amber-300">
            standard: {changed}
          </span>
        ) : null}
      </div>
    </div>
  );
}

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="py-2">
      <div className="pt-2 text-[10.5px] font-medium uppercase tracking-[0.14em] text-muted-foreground">
        {title}
      </div>
      <div className="divide-y divide-border/50">{children}</div>
    </div>
  );
}

type SaveState = "idle" | "saving" | "saved" | "failed";

export default function CalibrationOptionsPanel() {
  const { project } = useProject();
  const [defaults, setDefaults] = useState<MethodValues | null>(null);
  const [standard, setStandard] = useState(true);
  const [own, setOwn] = useState<MethodValues | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [save, setSave] = useState<SaveState>("idle");
  const [saveError, setSaveError] = useState<string | null>(null);
  // Set on an edit, so loading the options does not save them back.
  const dirty = useRef(false);

  useEffect(() => {
    if (!project) return;
    let cancelled = false;
    getCalibrationOptions().then(
      (view) => {
        if (cancelled) return;
        setDefaults(view.defaults);
        setStandard(view.standard);
        setOwn(view.values);
      },
      (err: unknown) => {
        if (!cancelled) setLoadError(err instanceof Error ? err.message : String(err));
      }
    );
    return () => {
      cancelled = true;
    };
  }, [project?.path]);

  const problems = own ? problemsOf(own) : {};
  const valid = Object.keys(problems).length === 0;

  // Save shortly after the last edit, when the values can be saved.
  useEffect(() => {
    if (!dirty.current || !own || !valid) return;
    const timer = window.setTimeout(() => {
      setSave("saving");
      saveCalibrationOptions({ standard, values: own }).then(
        () => setSave("saved"),
        (err: unknown) => {
          setSave("failed");
          setSaveError(err instanceof Error ? err.message : String(err));
        }
      );
    }, 500);
    return () => window.clearTimeout(timer);
  }, [standard, own, valid]);

  if (!project) {
    return (
      <Card className="shadow-card">
        <CardContent className="px-5 py-8 text-center text-[13px] text-muted-foreground">
          The calibration options are kept with each project: open a project to see them.
        </CardContent>
      </Card>
    );
  }
  if (loadError) {
    return (
      <Card className="shadow-card">
        <CardContent className="px-5 py-8 text-center text-[13px] text-destructive">
          The calibration options could not be read: {loadError}
        </CardContent>
      </Card>
    );
  }
  if (!defaults || !own) return <Skeleton className="h-[420px] w-full rounded-xl" />;

  // The standard method shows its own values; the user's are kept for later.
  const shown = standard ? defaults : own;
  const edit = (patch: Partial<MethodValues>) => {
    dirty.current = true;
    setOwn({ ...own, ...patch });
  };
  const editTolerance = (key: keyof Tolerances, value: number) =>
    edit({ tolerances: { ...own.tolerances, [key]: value } });
  const editFit = (scale: "monthly" | "daily", key: keyof FitLimits, value: number) =>
    edit({ fit: { ...own.fit, [scale]: { ...own.fit[scale], [key]: value } } });
  const editQuantile = (key: keyof Narrowing, side: "low" | "high", value: number) =>
    edit({ narrowing: { ...own.narrowing, [key]: { ...own.narrowing[key], [side]: value } } });
  const setMethod = (next: boolean) => {
    dirty.current = true;
    setStandard(next);
  };
  const differs = (mine: unknown, theirs: unknown) => !standard && mine !== theirs;
  const customised = JSON.stringify(own) !== JSON.stringify(defaults);

  return (
    <>
      <Card className="shadow-card">
        <CardContent className="px-5 py-4">
          <label className="flex cursor-pointer items-start gap-3">
            <input
              type="checkbox"
              checked={standard}
              onChange={() => (standard ? setConfirming(true) : setMethod(true))}
              className="mt-0.5 h-4 w-4 accent-[hsl(var(--primary))]"
            />
            <span>
              <span className="text-[13.5px] font-medium">Use the standard method</span>
              <span className="mt-0.5 block text-[12px] leading-relaxed text-muted-foreground">
                The options below stay as the method defines them. Untick to set your own: meant
                for advanced users who know what each option does to a calibration.
              </span>
            </span>
          </label>

          {!standard ? (
            <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-2.5">
              <TriangleAlert className="h-4 w-4 shrink-0 text-amber-600" />
              <span className="min-w-[240px] flex-1 text-[12.5px] leading-relaxed">
                Your own options are in use: this is no longer the standard method. Report the
                options with your results; they are not directly comparable with calibrations made
                with the standard method.
              </span>
              {customised ? (
                <Button
                  size="sm"
                  variant="outline"
                  className="shrink-0"
                  onClick={() => edit(defaults)}
                >
                  Reset my values
                </Button>
              ) : null}
            </div>
          ) : null}

          <fieldset disabled={standard} className={cn("mt-2", standard && "opacity-75")}>
            <Group title="Calibration runs">
              <Option
                title="Runs per calibration block"
                desc="How many parameter sets are run in each calibration block (annual, monthly, daily). More runs explore the ranges better and take longer."
                problem={standard ? undefined : problems.runs}
                changed={differs(own.runs, defaults.runs) ? String(defaults.runs) : null}
              >
                <NumberInput
                  label="Runs per calibration block"
                  value={shown.runs}
                  disabled={standard}
                  invalid={!standard && Boolean(problems.runs)}
                  onChange={(runs) => edit({ runs })}
                />
              </Option>
              <Option
                title="Drawing of the parameter sets"
                desc="How the values of each set are picked inside the ranges."
                changed={
                  differs(own.sampling, defaults.sampling)
                    ? (SAMPLING.find((s) => s.id === defaults.sampling)?.label ?? defaults.sampling)
                    : null
                }
              >
                <div className="space-y-1.5">
                  {SAMPLING.map((s) => (
                    <label
                      key={s.id}
                      className={cn(
                        "flex items-start gap-2 text-[12.5px]",
                        standard ? "cursor-not-allowed" : "cursor-pointer"
                      )}
                    >
                      <input
                        type="radio"
                        name="calibration-sampling"
                        checked={shown.sampling === s.id}
                        onChange={() => edit({ sampling: s.id })}
                        className="mt-0.5 h-3.5 w-3.5 accent-[hsl(var(--primary))]"
                      />
                      <span>
                        {s.label}
                        <span className="block text-[11.5px] text-muted-foreground">{s.desc}</span>
                      </span>
                    </label>
                  ))}
                </div>
              </Option>
            </Group>

            <Group title="Sensitivity analysis · Morris elementary effects">
              <Option
                title="Trajectories"
                desc={
                  <>
                    How many times the method walks through the parameter space, changing one
                    parameter at a time. Each trajectory costs the number of parameters plus one
                    runs: with 14 parameters,{" "}
                    {Number.isNaN(shown.trajectories) ? "…" : shown.trajectories} trajectories are{" "}
                    {Number.isNaN(shown.trajectories) ? "…" : shown.trajectories * 15} runs.
                  </>
                }
                problem={standard ? undefined : problems.trajectories}
                changed={
                  differs(own.trajectories, defaults.trajectories)
                    ? String(defaults.trajectories)
                    : null
                }
              >
                <NumberInput
                  label="Morris trajectories"
                  value={shown.trajectories}
                  disabled={standard}
                  invalid={!standard && Boolean(problems.trajectories)}
                  onChange={(trajectories) => edit({ trajectories })}
                />
              </Option>
              <Option
                title="Step (delta)"
                desc="The size of each change, as a share of the parameter's range."
                problem={standard ? undefined : problems.delta}
                changed={differs(own.delta, defaults.delta) ? String(defaults.delta) : null}
              >
                <NumberInput
                  label="Morris step"
                  step="0.05"
                  value={shown.delta}
                  disabled={standard}
                  invalid={!standard && Boolean(problems.delta)}
                  onChange={(delta) => edit({ delta })}
                />
              </Option>
            </Group>

            <Group title="Accepting a run · water balance targets">
              <div className="py-3 text-[12px] leading-relaxed text-muted-foreground">
                A run is accepted only when each target it is judged on stays within its tolerance:
                the largest difference allowed between simulated and observed, as a percentage of
                the observed value.
              </div>
              {TARGETS.map(({ key, title, desc }) => (
                <Option
                  key={key}
                  title={`${title}: error up to (%)`}
                  desc={desc}
                  problem={standard ? undefined : problems[`tolerance.${key}`]}
                  changed={
                    differs(own.tolerances[key], defaults.tolerances[key])
                      ? `${defaults.tolerances[key]} %`
                      : null
                  }
                >
                  <NumberInput
                    label={`${title} tolerance`}
                    value={shown.tolerances[key]}
                    disabled={standard}
                    invalid={!standard && Boolean(problems[`tolerance.${key}`])}
                    onChange={(v) => editTolerance(key, v)}
                  />
                </Option>
              ))}
            </Group>

            <Group title="Accepting a run · goodness of fit">
              <div className="py-3">
                <p className="max-w-3xl text-[12px] leading-relaxed text-muted-foreground">
                  From the monthly scale on, a run must also reach these values of the
                  Nash-Sutcliffe efficiency (NSE) and the Kling-Gupta efficiency (KGE) of the
                  simulated streamflow; 1 is a perfect fit. The annual scale has neither.
                </p>
                <table className="mt-3 text-[12.5px]">
                  <thead>
                    <tr className="text-left text-[10.5px] uppercase tracking-[0.1em] text-muted-foreground">
                      <th className="pb-1.5 pr-8 font-medium">Scale</th>
                      <th className="pb-1.5 pr-3 font-medium">NSE at least</th>
                      <th className="pb-1.5 pr-3 font-medium">KGE at least</th>
                      <th className="pb-1.5 font-medium" />
                    </tr>
                  </thead>
                  <tbody>
                    {SCALES.map(({ key, label }) => {
                      const mine = own.fit[key];
                      const theirs = defaults.fit[key];
                      const changed =
                        !standard && (mine.nse !== theirs.nse || mine.kge !== theirs.kge);
                      const bad = !standard && Boolean(problems[`fit.${key}`]);
                      return (
                        <tr key={key}>
                          <td className="py-1 pr-8">{label}</td>
                          {FITS.map((f) => (
                            <td key={f.key} className="py-1 pr-3">
                              <NumberInput
                                label={`${label}: ${f.label} at least`}
                                step="0.05"
                                value={shown.fit[key][f.key]}
                                disabled={standard}
                                invalid={bad}
                                onChange={(v) => editFit(key, f.key, v)}
                              />
                            </td>
                          ))}
                          <td className="py-1 text-[11px]">
                            {bad ? (
                              <span className="text-destructive">{problems[`fit.${key}`]}</span>
                            ) : changed ? (
                              <span className="text-amber-700 dark:text-amber-300">
                                standard: NSE {theirs.nse}, KGE {theirs.kge}
                              </span>
                            ) : null}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </Group>

            <Group title="Narrowing of the parameter ranges">
              <div className="py-3">
                <p className="max-w-3xl text-[12px] leading-relaxed text-muted-foreground">
                  After a calibration block, the next range of each parameter is the interval
                  between two quantiles of its values in the accepted sets. The more a parameter
                  matters (its class in the sensitivity analysis), the wider the interval kept.
                </p>
                <table className="mt-3 text-[12.5px]">
                  <thead>
                    <tr className="text-left text-[10.5px] uppercase tracking-[0.1em] text-muted-foreground">
                      <th className="pb-1.5 pr-8 font-medium">Class of the parameter</th>
                      <th className="pb-1.5 pr-3 font-medium">From quantile (%)</th>
                      <th className="pb-1.5 pr-3 font-medium">To quantile (%)</th>
                      <th className="pb-1.5 font-medium" />
                    </tr>
                  </thead>
                  <tbody>
                    {CLASSES.map(({ key, label }) => {
                      const mine = own.narrowing[key];
                      const theirs = defaults.narrowing[key];
                      const changed =
                        !standard && (mine.low !== theirs.low || mine.high !== theirs.high);
                      const bad = !standard && Boolean(problems[key]);
                      return (
                        <tr key={key}>
                          <td className="py-1 pr-8">{label}</td>
                          <td className="py-1 pr-3">
                            <NumberInput
                              label={`${label}: from quantile`}
                              value={shown.narrowing[key].low}
                              disabled={standard}
                              invalid={bad}
                              onChange={(v) => editQuantile(key, "low", v)}
                            />
                          </td>
                          <td className="py-1 pr-3">
                            <NumberInput
                              label={`${label}: to quantile`}
                              value={shown.narrowing[key].high}
                              disabled={standard}
                              invalid={bad}
                              onChange={(v) => editQuantile(key, "high", v)}
                            />
                          </td>
                          <td className="py-1 text-[11px]">
                            {bad ? (
                              <span className="text-destructive">{problems[key]}</span>
                            ) : changed ? (
                              <span className="text-amber-700 dark:text-amber-300">
                                standard: {theirs.low} to {theirs.high}
                              </span>
                            ) : null}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </Group>
          </fieldset>

          <div className="mt-2 flex flex-wrap items-center justify-between gap-x-6 gap-y-2 border-t border-border/60 pt-3 text-[12px] text-muted-foreground">
            <span className="max-w-2xl leading-relaxed">
              Kept with this project and used by the calibration set up on the Calibration screen,
              for the blocks that have not run yet. A calibration started from the command line
              uses its own YAML file.
            </span>
            <span className="flex items-center gap-1.5">
              {!valid && !standard ? (
                <span className="text-destructive">Not saved: fix the fields in red.</span>
              ) : save === "saving" ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  Saving…
                </>
              ) : save === "saved" ? (
                <>
                  <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
                  Saved
                </>
              ) : save === "failed" ? (
                <span className="text-destructive">Not saved: {saveError}</span>
              ) : null}
            </span>
          </div>
        </CardContent>
      </Card>

      {confirming ? (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-background/70 backdrop-blur-sm"
          onMouseDown={(e) => {
            if (e.target === e.currentTarget) setConfirming(false);
          }}
        >
          <div
            role="alertdialog"
            aria-modal="true"
            aria-labelledby="own-options-title"
            className="w-[460px] max-w-[calc(100vw-32px)] rounded-xl border border-border/70 bg-card p-5 shadow-card"
          >
            <div
              id="own-options-title"
              className="flex items-center gap-2 text-[15px] font-semibold"
            >
              <TriangleAlert className="h-4 w-4 text-amber-600" />
              This will no longer be the standard method
            </div>
            <p className="mt-2 text-[12.5px] leading-relaxed text-muted-foreground">
              With your own options, a calibration is not the method as it was defined and tested.
              Its results are not directly comparable with calibrations made with the standard
              method, and the options you used should be reported with them.
            </p>
            <p className="mt-2 text-[12.5px] leading-relaxed text-muted-foreground">
              You can come back to the standard method at any time by ticking the box again.
            </p>
            <div className="mt-4 flex justify-end gap-2">
              <Button variant="outline" size="sm" onClick={() => setConfirming(false)}>
                Keep the standard method
              </Button>
              <Button
                size="sm"
                onClick={() => {
                  setConfirming(false);
                  setMethod(false);
                }}
              >
                Set my own options
              </Button>
            </div>
          </div>
        </div>
      ) : null}
    </>
  );
}
