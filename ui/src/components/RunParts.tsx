import { useMemo, useState } from "react";
import { Check, ChevronDown, ChevronRight, TriangleAlert, type LucideIcon } from "lucide-react";
import { Button } from "@/components/ui/button";
import KeepCell from "@/components/KeepPicker";
import { groupOutputs, STEPS, SWATAI_READS, type Step } from "@/lib/runSetup";
import type { KeepChoice, KeepOptions, PrintObject, PrintOptions } from "@/lib/types";
import { cn } from "@/lib/utils";

// The pieces of the Run tab that the Validation tab shows too: the white
// boxes ("Part", with "Details >"), the small labels, and the print.prt
// table of what SWAT+ prints.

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

export function describe(name: string): string {
  if (NAMED[name]) return NAMED[name];
  const suffix = name.replace(/^(basin|region|lsunit|hru-lte|hru)_/, "");
  return SUFFIX[suffix] ?? "";
}

export const PRINT_OPTIONS: { key: keyof PrintOptions; label: string; field: string }[] = [
  { key: "csvout", label: "CSV copies of the output files", field: "csvout" },
  { key: "cropYld", label: "Crop yields", field: "crop_yld" },
  { key: "mgtout", label: "Management operations log", field: "mgtout" },
  { key: "hydcon", label: "Hydrograph connections", field: "hydcon" },
  { key: "fdcout", label: "Flow duration curves", field: "fdcout" },
];

// Whether a part is open, remembered in this browser.
export function useOpenPart(key: string): [boolean, (open: boolean) => void] {
  const [open, setOpen] = useState(() => {
    try {
      return window.localStorage.getItem(key) === "1";
    } catch {
      return false;
    }
  });
  const set = (next: boolean) => {
    try {
      window.localStorage.setItem(key, next ? "1" : "0");
    } catch {
      // The part just starts closed again next time.
    }
    setOpen(next);
  };
  return [open, set];
}

// The time step in words (time.sim step: the number of steps in a day).
export function stepText(step: number): string {
  if (step <= 1) return "daily time step";
  const known: Record<number, string> = {
    24: "hourly time step",
    48: "30-minute time step",
    96: "15-minute time step",
  };
  return known[step] ?? `${step} steps a day`;
}

export const span = (a: number, b: number) => (a === b ? `${a}` : `${a} – ${b}`);
export const yearsText = (n: number) => `${n} year${n === 1 ? "" : "s"}`;

export function TextButton({ className, ...props }: React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      type="button"
      {...props}
      className={cn(
        "shrink-0 text-[12.5px] font-medium text-primary underline decoration-primary/30 underline-offset-4 transition-colors hover:decoration-primary disabled:pointer-events-none disabled:opacity-50",
        className
      )}
    />
  );
}

// What a part lacks, in an amber box.
export function Callout({ children, title }: { children: React.ReactNode; title?: string }) {
  return (
    <div
      title={title}
      className="mt-3 flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[12.5px] text-amber-950 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-100"
    >
      <TriangleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-600 dark:text-amber-400" />
      <span>{children}</span>
    </div>
  );
}

// A small framed label: a name with its value or its count.
export function Chip({ children, title }: { children: React.ReactNode; title?: string }) {
  return (
    <span
      title={title}
      className="inline-flex items-center gap-1.5 rounded-md border border-border/80 bg-background px-2 py-1 text-[12px]"
    >
      {children}
    </span>
  );
}

// A small rounded label of a state: green when right, amber when it needs a look.
export function StateBadge({
  good,
  children,
  title,
}: {
  good: boolean;
  children: React.ReactNode;
  title?: string;
}) {
  return (
    <span
      title={title}
      className={cn(
        "inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium",
        good
          ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300"
          : "bg-amber-500/15 text-amber-800 dark:text-amber-300"
      )}
    >
      {good ? <Check className="h-3 w-3" /> : <TriangleAlert className="h-3 w-3" />}
      {children}
    </span>
  );
}

// One part of the Run tab: a white box with an icon, a title (its explanation on
// hover) and "Details >" on the right, which opens what is under the part's line
// (the ">" points down while it is open). Without onOpen it has no "Details >".
export function Part({
  icon: Icon,
  title,
  hint,
  open,
  onOpen,
  disabled,
  summary,
  notes,
  children,
}: {
  icon: LucideIcon;
  title: string;
  hint: string;
  open: boolean;
  onOpen?: (open: boolean) => void;
  disabled?: boolean;
  summary: React.ReactNode;
  notes?: React.ReactNode;
  children?: React.ReactNode;
}) {
  return (
    <section className="rounded-xl border border-border/70 bg-card p-5 shadow-card">
      <div className="flex items-center justify-between gap-4">
        <div className="flex min-w-0 items-center gap-2.5" title={hint}>
          <Icon className="h-4 w-4 shrink-0 text-muted-foreground" strokeWidth={1.75} />
          <h2 className="truncate text-[15px] font-semibold tracking-[-0.01em]">{title}</h2>
        </div>
        {onOpen ? (
          <Button
            variant="outline"
            size="sm"
            className="h-8 shrink-0 gap-1 px-3 text-[12.5px]"
            onClick={() => onOpen(!open)}
            disabled={disabled}
            aria-expanded={open}
            aria-label={`${title} details`}
          >
            Details
            <ChevronRight className={cn("h-3.5 w-3.5 transition-transform", open && "rotate-90")} />
          </Button>
        ) : null}
      </div>
      <div className="mt-3">{summary}</div>
      {notes}
      {open ? <div className="mt-5 border-t pt-5">{children}</div> : null}
    </section>
  );
}

// The print.prt table: a row per group (ticks all its objects), opened to its
// objects, with Keep when the setup offers it, and the other outputs under it.
export function OutputsTable({
  outputs,
  options,
  keepOptions,
  disabled = false,
  onToggle,
  onColumn,
  onKeep,
  onOptions,
}: {
  outputs: PrintObject[];
  options: PrintOptions | null;
  keepOptions?: Record<string, KeepOptions>;
  disabled?: boolean;
  onToggle: (name: string, step: Step) => void;
  onColumn: (step: Step, value: boolean, names: string[]) => void;
  onKeep: (name: string, keep: KeepChoice) => void;
  onOptions: (options: PrintOptions) => void;
}) {
  const [unfolded, setUnfolded] = useState<Record<string, boolean>>({});
  const grouped = useMemo(() => groupOutputs(outputs), [outputs]);
  return (
    <>
    <table className="mt-3 w-full text-[12.5px]">
      <thead>
        <tr className="border-b text-left text-[10.5px] uppercase tracking-[0.1em] text-muted-foreground">
          <th className={cn("py-2 pr-3 font-medium", keepOptions && "w-[36%]")}>Object</th>
          {STEPS.map((s) => (
            <th key={s.key} className="w-[96px] py-2 text-center font-medium">
              {s.label}
            </th>
          ))}
          {keepOptions ? (
            <>
              {/* an empty column: Keep stands apart, at the right edge */}
              <th aria-hidden />
              <th className="w-[300px] py-2 pl-3 text-right font-medium">Keep</th>
            </>
          ) : null}
        </tr>
      </thead>
      {grouped.map((g) => {
        const open = unfolded[g.label] ?? false;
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
                const some = g.rows.some((r) => r[s.key]);
                return (
                  <td key={s.key} className="py-1.5 text-center">
                    <input
                      type="checkbox"
                      className="h-3.5 w-3.5 accent-[hsl(var(--primary))]"
                      ref={(el) => {
                        // Part of the group ticked: neither on nor off.
                        if (el) el.indeterminate = some && !all;
                      }}
                      checked={all}
                      onChange={() => onColumn(s.key, !all, names)}
                      disabled={disabled}
                      aria-label={`${s.label}: every ${g.label} object`}
                    />
                  </td>
                );
              })}
              {keepOptions ? (
                <>
                  <td />
                  <td />
                </>
              ) : null}
            </tr>
            {open
              ? g.rows.map((r) => (
                  <tr key={r.name} className="border-b last:border-0">
                    <td className="py-1.5 pl-5 pr-3">
                      <span className="font-mono text-[12px]">{r.name}</span>
                      {SWATAI_READS[r.name] ? (
                        <span
                          className="ml-1.5 inline-block h-1.5 w-1.5 rounded-full bg-primary align-middle"
                          title={`SWAT+ Studio reads it (${SWATAI_READS[r.name].join(", ")})`}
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
                          onChange={() => onToggle(r.name, s.key)}
                          disabled={disabled}
                          aria-label={`${r.name} ${s.label}`}
                        />
                      </td>
                    ))}
                    {keepOptions ? <td /> : null}
                    {keepOptions ? (
                      <td className="py-1 pl-3">
                        <KeepCell
                          row={r}
                          options={keepOptions[r.name]}
                          disabled={disabled}
                          onChange={(keep) => onKeep(r.name, keep)}
                        />
                      </td>
                    ) : null}
                  </tr>
                ))
              : null}
          </tbody>
        );
      })}
    </table>

    {options ? (
      <div className="mt-5">
        <div className="mb-2 text-[10.5px] font-medium uppercase tracking-[0.12em] text-muted-foreground">
          Other outputs
        </div>
        <div className="flex flex-wrap gap-x-6 gap-y-2">
          {PRINT_OPTIONS.map((o) => (
            <label key={o.key} className="flex cursor-pointer items-center gap-2 text-[12.5px]">
              <input
                type="checkbox"
                className="h-3.5 w-3.5 accent-[hsl(var(--primary))]"
                checked={options[o.key]}
                onChange={() => onOptions({ ...options, [o.key]: !options[o.key] })}
                disabled={disabled}
              />
              {o.label}
              <span className="font-mono text-[11px] text-muted-foreground">{o.field}</span>
            </label>
          ))}
        </div>
      </div>
    ) : null}
    </>
  );
}
