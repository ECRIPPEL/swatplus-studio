import { useEffect, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, ChevronDown, ChevronRight, ListPlus, Lock, X } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import ObservedDataNotice, { OBSERVED_ON_HOME } from "@/components/ObservedDataNotice";
import ParameterPickerDialog from "@/components/ParameterPickerDialog";
import {
  activeParameters,
  addParameters,
  coversWindow,
  dataIssues,
  etCoversWindow,
  outsideLegalRange,
  parameterIssues,
  scaleRows,
  SCALES,
  type CalibrationSetup,
  type ChangeType,
  type ScaleRow,
  type SetupParameter,
  type SetupStation,
} from "@/lib/calibrationSetup";
import { CHANGE_LABEL, compact, objectLabel, PARAMETER_NOTE } from "@/lib/parameterNotes";
import type { CalibrationScale } from "@/lib/types";
import { cn, formatNumber } from "@/lib/utils";

// The top of the Calibration screen: what is set before the blocks run.
// Two groups that open and fold: the criteria (which observed station is
// used for what, the period compared) and the parameters of each scale.
// A part shows locked once a block has run with it.

/** Why a part of the setup can no longer change, or null while it can. */
export type SetupLocks = Record<"criteria" | CalibrationScale, string | null>;

export const SCALE_TITLE: Record<CalibrationScale, string> = {
  annual: "Annual water balance",
  monthly: "Monthly",
  daily: "Daily",
};

const POSITION_LABEL = { inlet: "start", middle: "middle", outlet: "end" } as const;

const CRITERIA_TEXT = {
  rc: "Runoff coefficient: the share of the rain that leaves the basin as streamflow. Always scored, in every block.",
  fit: "How closely the simulated flow follows the observed one, month by month or day by day. Monthly and daily blocks.",
  bfi: "Baseflow index: the share of the flow that comes from groundwater (Eckhardt filter on the observed daily flow). Subbasin outlets only.",
  et: "Evapotranspiration compared with the observed ET of the subbasins.",
} as const;

export default function CalibrationSetupPanel({
  setup,
  onChange,
  locks,
  narrowed,
  blocks,
  defaultOpen,
  saved,
}: {
  setup: CalibrationSetup;
  onChange: (next: CalibrationSetup) => void;
  locks: SetupLocks;
  /** The range a calibration block narrowed a parameter to, for the scale after it. */
  narrowed: (scale: CalibrationScale, key: string) => { min: number; max: number } | null;
  /** Block numbers of each scale: its sensitivity analysis and its calibration. */
  blocks: Record<CalibrationScale, [number, number]>;
  defaultOpen: boolean;
  saved: "saving" | "saved" | "error" | null;
}) {
  const [openCriteria, setOpenCriteria] = useState(defaultOpen);
  const [openParameters, setOpenParameters] = useState(defaultOpen);
  // A part folds away when a block starts with it.
  useEffect(() => {
    if (locks.criteria) setOpenCriteria(false);
  }, [locks.criteria]);
  useEffect(() => {
    if (locks.daily) setOpenParameters(false);
  }, [locks.daily]);
  const issues = dataIssues(setup);
  const scaleIssues = SCALES.map((s) => parameterIssues(setup, s));
  const counts = SCALES.map((s) => activeParameters(setup, s).length);

  const used = (role: "rc" | "fit" | "bfi") => setup.stations.filter((s) => s[role]);
  const criteriaSummary = [
    `RC at ${names(used("rc"))}`,
    setup.criteria.fit ? `fit at ${names(used("fit"))}` : "no fit",
    setup.criteria.bfi ? `BFI at ${used("bfi").length} station${used("bfi").length === 1 ? "" : "s"}` : "no BFI",
    setup.criteria.et ? "ET on" : "ET off",
    `${setup.window.start} to ${setup.window.end}`,
  ].join(" · ");

  return (
    <Card className="shadow-card">
      <CardHeader className="pb-3">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <CardTitle className="text-[15px] font-semibold">Set up the calibration</CardTitle>
          <span className="text-[11.5px] text-muted-foreground">
            {saved === "saving" ? "saving…" : saved === "saved" ? "saved" : saved === "error" ? "could not be saved" : ""}
          </span>
        </div>
        <p className="text-[12.5px] text-muted-foreground">
          Choose what the runs are judged on and which parameters they change, before the blocks
          below run. Each part locks once a block has run with it.
        </p>
      </CardHeader>
      <CardContent className="space-y-2.5">
        <Group
          title="1 · Observed data and criteria"
          summary={criteriaSummary}
          lock={locks.criteria}
          issues={issues.length}
          open={openCriteria}
          onToggle={() => setOpenCriteria((o) => !o)}
        >
          <CriteriaGroup setup={setup} onChange={onChange} locked={locks.criteria !== null} issues={issues} />
        </Group>
        <Group
          title="2 · Parameters of each scale"
          summary={SCALES.map((s, i) => `${s} ${counts[i]}`).join(" · ")}
          lock={SCALES.every((s) => locks[s] !== null) ? locks.daily : null}
          issues={scaleIssues.reduce((n, list, i) => n + (locks[SCALES[i]] ? 0 : list.length), 0)}
          open={openParameters}
          onToggle={() => setOpenParameters((o) => !o)}
        >
          <p className="mb-3 text-[12px] text-muted-foreground">
            Each scale starts with the standard parameters ticked. The monthly and daily scales
            carry on the parameters of the scale before, with the ranges its calibration narrowed
            them to; untick one to leave it out from there on, or add new ones from the list of
            cal_parms.cal.
          </p>
          <div className="space-y-2">
            {SCALES.map((scale, i) => (
              <ScaleGroup
                key={scale}
                scale={scale}
                setup={setup}
                onChange={onChange}
                lock={locks[scale]}
                issues={scaleIssues[i]}
                narrowed={narrowed}
                blocks={blocks}
                defaultOpen={defaultOpen ? i === 0 : locks[scale] === null && (i === 0 || locks[SCALES[i - 1]] !== null)}
              />
            ))}
          </div>
        </Group>
      </CardContent>
    </Card>
  );
}

const names = (stations: SetupStation[]) =>
  stations.length === 0 ? "none" : stations.map((s) => s.channelName).join(", ");

function Group({
  title,
  summary,
  lock,
  issues,
  open,
  onToggle,
  nested = false,
  children,
}: {
  title: string;
  summary: string;
  lock: string | null;
  issues: number;
  open: boolean;
  onToggle: () => void;
  nested?: boolean;
  children: ReactNode;
}) {
  const Chevron = open ? ChevronDown : ChevronRight;
  return (
    <div className={cn("rounded-lg border", nested && "bg-background")}>
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={open}
        className="flex w-full items-center gap-2.5 px-3 py-2.5 text-left transition-colors hover:bg-muted/40"
      >
        <Chevron className="h-4 w-4 shrink-0 text-muted-foreground" />
        <span className={cn("shrink-0 font-semibold", nested ? "text-[12.5px]" : "text-[13px]")}>{title}</span>
        <span className="min-w-0 truncate text-[12px] text-muted-foreground">{summary}</span>
        <span className="ml-auto shrink-0">
          {lock ? (
            <Badge variant="muted" className="gap-1">
              <Lock className="h-3 w-3" />
              locked
            </Badge>
          ) : issues > 0 ? (
            <Badge variant="warning">{issues} to fix</Badge>
          ) : (
            <Badge variant="success">ready</Badge>
          )}
        </span>
      </button>
      {open ? (
        <div className="border-t px-3 py-3">
          {lock ? (
            <p className="mb-3 flex items-center gap-1.5 text-[12px] text-muted-foreground">
              <Lock className="h-3.5 w-3.5" />
              {lock}
            </p>
          ) : null}
          {children}
        </div>
      ) : null}
    </div>
  );
}

function Issues({ issues }: { issues: string[] }) {
  if (issues.length === 0) return null;
  return (
    <ul className="mt-3 space-y-1 rounded-md border border-amber-500/30 bg-amber-500/5 px-3 py-2 text-[12px] text-amber-800 dark:text-amber-200">
      {issues.map((text) => (
        <li key={text} className="flex items-start gap-1.5">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          {text}
        </li>
      ))}
    </ul>
  );
}

function CriteriaGroup({
  setup,
  onChange,
  locked,
  issues,
}: {
  setup: CalibrationSetup;
  onChange: (next: CalibrationSetup) => void;
  locked: boolean;
  issues: string[];
}) {
  const setCriterion = (key: "fit" | "bfi" | "et", on: boolean) =>
    onChange({ ...setup, criteria: { ...setup.criteria, [key]: on } });
  const setRole = (code: string, role: "rc" | "fit" | "bfi", on: boolean) =>
    onChange({ ...setup, stations: setup.stations.map((s) => (s.code === code ? { ...s, [role]: on } : s)) });
  const et = setup.et;

  const tile = (
    key: "rc" | "fit" | "bfi" | "et",
    label: string,
    checked: boolean,
    disabled: boolean,
    extra?: ReactNode
  ) => (
    <label
      className={cn(
        "flex gap-2.5 rounded-lg border px-3 py-2.5",
        checked ? "border-primary/40 bg-primary/5" : "border-border",
        disabled ? "cursor-default" : "cursor-pointer hover:bg-muted/40"
      )}
    >
      <input
        type="checkbox"
        className="mt-0.5 h-3.5 w-3.5 shrink-0 accent-[hsl(var(--primary))]"
        checked={checked}
        disabled={disabled}
        onChange={(e) => {
          if (key !== "rc") setCriterion(key, e.target.checked);
        }}
      />
      <span className="min-w-0">
        <span className="block text-[12.5px] font-medium">{label}</span>
        <span className="block text-[11.5px] leading-snug text-muted-foreground">{CRITERIA_TEXT[key]}</span>
        {extra}
      </span>
    </label>
  );

  return (
    <div className="space-y-4">
      <ObservedDataNotice paired={setup.stations.length} use="used here by the criteria you tick" />

      <div className="grid grid-cols-1 gap-2 md:grid-cols-2 xl:grid-cols-4">
        {tile("rc", "Water volume (RC)", true, true)}
        {tile("fit", "Fit (NSE, KGE)", setup.criteria.fit, locked)}
        {tile("bfi", "Baseflow (BFI)", setup.criteria.bfi, locked)}
        {tile(
          "et",
          "Evapotranspiration (ET)",
          setup.criteria.et,
          locked || (et === null && !setup.criteria.et),
          et ? (
            <span
              className={cn(
                "mt-1 block text-[11.5px]",
                etCoversWindow(et, setup) ? "text-muted-foreground" : "text-amber-700 dark:text-amber-300"
              )}
            >
              {et.subbasins} subbasins, {et.firstDate.slice(0, 7)} to {et.lastDate.slice(0, 7)}
              {etCoversWindow(et, setup) ? "" : ": outside the period compared"}
            </span>
          ) : (
            <Link
              to={OBSERVED_ON_HOME}
              className="mt-1 block text-[11.5px] text-primary underline-offset-2 hover:underline"
            >
              No observed ET in the project: import it on Home
            </Link>
          )
        )}
      </div>

      {setup.stations.length ? (
        <div className="overflow-x-auto">
          <table className="w-full text-[12.5px]">
            <thead>
              <tr className="whitespace-nowrap border-b text-left text-[10.5px] uppercase tracking-[0.1em] text-muted-foreground">
                <th className="py-2 pr-3 font-medium">Station</th>
                <th className="py-2 pr-3 font-medium">Channel</th>
                <th className="py-2 pr-3 font-medium">Observed</th>
                <th className="py-2 pr-3 text-center font-medium">Water volume (RC)</th>
                <th className="py-2 pr-3 text-center font-medium">Fit (NSE, KGE)</th>
                <th className="py-2 pr-3 text-center font-medium">Baseflow (BFI)</th>
              </tr>
            </thead>
            <tbody>
              {setup.stations.map((s) => {
                const covered = coversWindow(s, setup);
                return (
                  <tr key={s.code} className="border-b last:border-0">
                    <td className="py-2 pr-3">
                      <div className="font-mono text-[11.5px]">{s.code}</div>
                      {s.name ? <div className="truncate text-[11.5px] text-muted-foreground">{s.name}</div> : null}
                    </td>
                    <td className="whitespace-nowrap py-2 pr-3">
                      <span className="font-mono text-[12px]">{s.channelName}</span>
                      <span className="ml-1.5 text-[11.5px] text-muted-foreground">
                        {POSITION_LABEL[s.position]}
                        {s.areaKm2 === null ? "" : ` · ${formatNumber(s.areaKm2, 0)} km²`}
                      </span>
                    </td>
                    <td
                      className={cn(
                        "whitespace-nowrap py-2 pr-3 font-mono text-[11.5px]",
                        covered ? "text-muted-foreground" : "text-amber-700 dark:text-amber-300"
                      )}
                      title={covered ? undefined : "No observed days in the period compared"}
                    >
                      {s.firstDate.slice(0, 7)} → {s.lastDate.slice(0, 7)}
                    </td>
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
                    <td className="py-2 pr-3 text-center" title={s.subbasinOutlet ? undefined : "Not a subbasin outlet: the baseflow index needs one"}>
                      <RoleBox
                        checked={s.bfi && setup.criteria.bfi}
                        disabled={locked || !setup.criteria.bfi || !s.subbasinOutlet}
                        label={`Baseflow at ${s.code}`}
                        onChange={(on) => setRole(s.code, "bfi", on)}
                      />
                      {s.bfi && setup.criteria.bfi && s.observedBfi !== null ? (
                        <span className="ml-1.5 font-mono text-[11px] text-muted-foreground">
                          {formatNumber(s.observedBfi, 2)}
                        </span>
                      ) : !s.subbasinOutlet ? (
                        <span className="ml-1.5 text-[11px] text-muted-foreground">not an outlet</span>
                      ) : null}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <p className="mt-2 text-[11px] text-muted-foreground">
            A station is compared at the channel and position it was paired with on Home. The
            number next to a baseflow box is the observed baseflow index the runs are scored
            against.
          </p>
        </div>
      ) : null}

      <div className="flex flex-wrap items-center gap-2 text-[12.5px]">
        <span className="font-medium">Period compared</span>
        <DateField value={setup.window.start} disabled={locked} label="Start of the period compared" onChange={(start) => onChange({ ...setup, window: { ...setup.window, start } })} />
        <span className="text-muted-foreground">to</span>
        <DateField value={setup.window.end} disabled={locked} label="End of the period compared" onChange={(end) => onChange({ ...setup, window: { ...setup.window, end } })} />
        <span className="text-[11.5px] text-muted-foreground">
          the runs are scored on these days; the simulation starts earlier for its warm-up years
        </span>
      </div>

      {locked ? null : <Issues issues={issues} />}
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
      className="h-7 rounded-md border border-input bg-background px-2 font-mono text-[12px] disabled:border-transparent disabled:bg-transparent"
    />
  );
}

function ScaleGroup({
  scale,
  setup,
  onChange,
  lock,
  issues,
  narrowed,
  blocks,
  defaultOpen,
}: {
  scale: CalibrationScale;
  setup: CalibrationSetup;
  onChange: (next: CalibrationSetup) => void;
  lock: string | null;
  issues: string[];
  narrowed: (scale: CalibrationScale, key: string) => { min: number; max: number } | null;
  blocks: Record<CalibrationScale, [number, number]>;
  defaultOpen: boolean;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const [picking, setPicking] = useState(false);
  useEffect(() => {
    if (lock) setOpen(false);
  }, [lock]);
  const rows = scaleRows(setup, scale);
  const index = SCALES.indexOf(scale);
  const before = index > 0 ? SCALES[index - 1] : null;
  const carried = rows.filter((r) => r.from !== null);
  const own = rows.filter((r) => r.from === null);
  const on = rows.filter((r) => r.parameter.active).length;
  const [sa, cal] = blocks[scale];
  const summary =
    before === null
      ? `blocks ${sa} and ${cal} · ${on} on`
      : `blocks ${sa} and ${cal} · ${carried.filter((r) => r.parameter.active).length} from ${before}, ${own.filter((r) => r.parameter.active).length} added`;

  const scaleSetup = setup.scales[scale];
  const setOwn = (key: string, patch: Partial<SetupParameter>) =>
    onChange({
      ...setup,
      scales: {
        ...setup.scales,
        [scale]: { ...scaleSetup, own: scaleSetup.own.map((p) => (p.key === key ? { ...p, ...patch } : p)) },
      },
    });
  const removeOwn = (key: string) =>
    onChange({
      ...setup,
      scales: { ...setup.scales, [scale]: { ...scaleSetup, own: scaleSetup.own.filter((p) => p.key !== key) } },
    });
  const setCarried = (key: string, active: boolean) =>
    onChange({
      ...setup,
      scales: {
        ...setup.scales,
        [scale]: {
          ...scaleSetup,
          dropped: active ? scaleSetup.dropped.filter((k) => k !== key) : [...scaleSetup.dropped, key],
        },
      },
    });

  const locked = lock !== null;
  const narrowedBy = before ? blocks[before][1] : null;

  return (
    <Group
      nested
      title={SCALE_TITLE[scale]}
      summary={summary}
      lock={lock}
      issues={issues.length}
      open={open}
      onToggle={() => setOpen((o) => !o)}
    >
      <div className="overflow-x-auto">
        <table className="w-full text-[12.5px]">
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
            {carried.length ? (
              <GroupRow>
                From the {before} scale, with the ranges block {narrowedBy} narrows them to
              </GroupRow>
            ) : null}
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
            {carried.length && own.length ? <GroupRow>First tested at this scale</GroupRow> : null}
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
      </div>
      {locked ? null : (
        <>
          <div className="mt-3 flex flex-wrap items-center gap-3">
            <Button size="sm" variant="outline" className="h-8 gap-1.5" onClick={() => setPicking(true)}>
              <ListPlus className="h-3.5 w-3.5" />
              Add parameters
            </Button>
            <span className="text-[11.5px] text-muted-foreground">
              {before === null
                ? "The ones added here are carried on to the monthly and daily scales."
                : scale === "monthly"
                  ? "The ones added here start from their own range and are carried on to the daily scale."
                  : "The ones added here start from their own range."}
            </span>
          </div>
          <Issues issues={issues} />
        </>
      )}
      {picking ? (
        <ParameterPickerDialog
          title={`Add parameters · ${SCALE_TITLE[scale].toLowerCase()} (blocks ${sa} and ${cal})`}
          present={new Set(rows.map((r) => r.parameter.name))}
          onAdd={(chosen) => onChange(addParameters(setup, scale, chosen))}
          onClose={() => setPicking(false)}
        />
      ) : null}
    </Group>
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
        <span className="font-mono text-[12px]">{p.key}</span>
        {p.name !== p.key ? <span className="ml-1.5 font-mono text-[11px] text-muted-foreground">({p.name})</span> : null}
        {p.origin === "added" ? (
          <Badge variant="info" className="ml-1.5 px-1.5 py-0 text-[10px]">
            added
          </Badge>
        ) : null}
        {note ? <div className="text-[11.5px] text-muted-foreground">{note}</div> : null}
      </td>
      <td className="whitespace-nowrap py-1.5 pr-3 text-[12px]">{objectLabel(p.objType)}</td>
      <td className="py-1.5 pr-3">
        {editable ? (
          <select
            value={p.change}
            onChange={(e) => onPatch?.({ change: e.target.value as ChangeType })}
            className="h-7 rounded-md border border-input bg-background px-1.5 text-[12px]"
            aria-label={`How ${p.key} is changed`}
          >
            {Object.entries(CHANGE_LABEL).map(([value, label]) => (
              <option key={value} value={value}>
                {value} · {label}
              </option>
            ))}
          </select>
        ) : (
          <span className="whitespace-nowrap text-[12px] text-muted-foreground" title={CHANGE_LABEL[p.change]}>
            {p.change}
          </span>
        )}
      </td>
      <td className="py-1.5 pr-3">
        {carried ? (
          range ? (
            <span className="whitespace-nowrap font-mono text-[12px]">
              {compact(range.min)} to {compact(range.max)}
              <span className="ml-1.5 font-sans text-[11px] text-muted-foreground">narrowed in block {narrowedBy}</span>
            </span>
          ) : (
            <span className="text-[12px] text-muted-foreground">set by block {narrowedBy}</span>
          )
        ) : (
          <div>
            <div className="flex items-center gap-1.5 whitespace-nowrap">
              <RangeField value={p.min} invalid={invalid} disabled={!editable} onChange={(min) => onPatch?.({ min })} label={`Lowest ${p.key}`} />
              <span className="text-muted-foreground">to</span>
              <RangeField value={p.max} invalid={invalid} disabled={!editable} onChange={(max) => onPatch?.({ max })} label={`Highest ${p.key}`} />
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

function RangeField({
  value,
  invalid,
  disabled,
  label,
  onChange,
}: {
  value: number;
  invalid: boolean;
  disabled: boolean;
  label: string;
  onChange: (value: number) => void;
}) {
  return (
    <input
      type="number"
      step="any"
      value={value}
      disabled={disabled}
      aria-label={label}
      onChange={(e) => {
        if (e.target.value !== "") onChange(Number(e.target.value));
      }}
      className={cn(
        "h-7 w-[84px] rounded-md border bg-background px-2 font-mono text-[12px] tabular-nums outline-none focus:ring-1 focus:ring-primary disabled:cursor-default disabled:border-transparent disabled:bg-transparent",
        invalid ? "border-red-500" : "border-input"
      )}
    />
  );
}
