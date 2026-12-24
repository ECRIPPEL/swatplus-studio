import { useMemo, useState } from "react";
import { ChevronDown, TriangleAlert } from "lucide-react";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import type { KeepChoice, KeepOptions, PrintObject } from "@/lib/types";
import { cn } from "@/lib/utils";

// The Keep column of the Run screen's print.prt table: what every run keeps
// of a printed object (Run SWAT+, and each run of a sensitivity analysis, a
// calibration or a validation). "All" is the default: every variable, every
// object. Daily with All can make very large files, so it is flagged.

export const KEEP_ALL: KeepChoice = { variables: "all", objects: "all" };

// The list shown at once; a longer one is narrowed by typing.
const SHOWN = 200;

export function keepOf(row: PrintObject): KeepChoice {
  return row.keep ?? KEEP_ALL;
}

/** Whether the runs of a batch keep the row (unticked: printed for Run SWAT+ only). */
export function isKept(row: PrintObject): boolean {
  return keepOf(row).kept !== false;
}

/** A daily row that keeps every variable or every object (the case to warn about). */
export function keepsAllDaily(row: PrintObject, options: KeepOptions | undefined): boolean {
  if (!options || !isKept(row)) return false; // not kept at all
  const keep = keepOf(row);
  const manyObjects = keep.objects === "all" && options.objects.length > 1;
  return row.daily && (keep.variables === "all" || manyObjects);
}

// About the bytes one stored value takes, and those of its row's date, name and run.
const VALUE_BYTES = 8;
const ROW_BYTES = 28;

/**
 * About the bytes one run keeps of a row, over ``years`` printed years: the
 * objects times the time steps rows, each with the variables' values.
 */
export function keptBytes(row: PrintObject, options: KeepOptions | undefined, years: number): number {
  if (!options || !isKept(row)) return 0;
  const keep = keepOf(row);
  const objects = keep.objects === "all" ? Math.max(1, options.objects.length) : keep.objects.length;
  const variables = keep.variables === "all" ? options.variables.length : keep.variables.length;
  const steps =
    (row.daily ? 365.25 * years : 0) +
    (row.monthly ? 12 * years : 0) +
    (row.yearly ? years : 0) +
    (row.avann ? 1 : 0);
  return objects * steps * (variables * VALUE_BYTES + ROW_BYTES);
}

/** "1.2 GB", "35 MB", "640 kB". */
export function formatBytes(bytes: number): string {
  if (bytes >= 1e9) return `${(bytes / 1e9).toFixed(1)} GB`;
  if (bytes >= 1e6) return `${Math.round(bytes / 1e6)} MB`;
  return `${Math.max(1, Math.round(bytes / 1e3))} kB`;
}

export const DAILY_ALL_WARNING =
  "Daily, with All: every run keeps every variable or every object of this output. A calibration keeps it for each of its runs, which can make very large files. Choose the variables and objects you need.";

function label(value: string[] | "all", noun: string): string {
  if (value === "all") return "All";
  if (value.length === 1) return value[0];
  return `${value.length} ${noun}`;
}

function Picker({
  title,
  noun,
  value,
  choices,
  disabled,
  onChange,
}: {
  title: string;
  noun: string;
  value: string[] | "all";
  choices: string[];
  disabled: boolean;
  onChange: (value: string[] | "all") => void;
}) {
  const [query, setQuery] = useState("");
  const all = value === "all";
  const chosen = useMemo(() => new Set(all ? [] : value), [all, value]);
  const matches = useMemo(() => {
    const q = query.trim().toLowerCase();
    return q ? choices.filter((c) => c.toLowerCase().includes(q)) : choices;
  }, [choices, query]);

  // Ticking one while All is on keeps only that one; unticking the last goes back to All.
  const toggle = (name: string) => {
    if (all) return onChange([name]);
    const next = chosen.has(name) ? [...chosen].filter((c) => c !== name) : [...chosen, name];
    onChange(next.length ? choices.filter((c) => next.includes(c)) : "all");
  };

  return (
    <Popover onOpenChange={(open) => !open && setQuery("")}>
      <PopoverTrigger asChild>
        <button
          type="button"
          disabled={disabled}
          title={`${title}: ${all ? "all" : value.join(", ")}`}
          className={cn(
            "inline-flex h-7 max-w-[150px] items-center gap-1 rounded-md border border-input bg-background px-2 text-[11.5px] transition-colors hover:bg-muted disabled:opacity-50",
            all ? "text-muted-foreground" : "font-medium text-foreground"
          )}
        >
          <span className="text-muted-foreground">{title}</span>
          <span className="truncate font-mono">{label(value, noun)}</span>
          <ChevronDown className="h-3 w-3 shrink-0 text-muted-foreground" />
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-64 p-0">
        <div className="border-b p-2">
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={`Find ${noun}`}
            aria-label={`Find ${noun}`}
            className="h-8 w-full rounded-md border border-input bg-background px-2 text-[12px]"
          />
        </div>
        <label className="flex cursor-pointer items-center gap-2 border-b px-3 py-2 text-[12.5px] font-medium">
          <input
            type="checkbox"
            className="h-3.5 w-3.5 accent-[hsl(var(--primary))]"
            checked={all}
            onChange={() => {
              if (!all) onChange("all"); // All is left by ticking some below
            }}
          />
          All
          <span className="font-normal text-muted-foreground">· {choices.length.toLocaleString()}</span>
        </label>
        {all ? (
          <p className="px-3 pt-2 text-[11px] text-muted-foreground">
            Every one is kept. Tick some to keep only those.
          </p>
        ) : null}
        <div className="max-h-56 overflow-y-auto py-1">
          {matches.slice(0, SHOWN).map((name) => (
            <label
              key={name}
              className="flex cursor-pointer items-center gap-2 px-3 py-1 font-mono text-[12px] hover:bg-muted"
            >
              <input
                type="checkbox"
                className="h-3.5 w-3.5 accent-[hsl(var(--primary))]"
                checked={chosen.has(name)}
                onChange={() => toggle(name)}
              />
              {name}
            </label>
          ))}
          {matches.length > SHOWN ? (
            <p className="px-3 py-1.5 text-[11px] text-muted-foreground">
              {(matches.length - SHOWN).toLocaleString()} more: type to narrow the list.
            </p>
          ) : null}
          {matches.length === 0 ? (
            <p className="px-3 py-1.5 text-[11px] text-muted-foreground">No {noun} match.</p>
          ) : null}
        </div>
      </PopoverContent>
    </Popover>
  );
}

/** The Keep cell of one print.prt row. */
export default function KeepCell({
  row,
  options,
  disabled,
  onChange,
}: {
  row: PrintObject;
  options: KeepOptions | undefined;
  disabled: boolean;
  onChange: (keep: KeepChoice) => void;
}) {
  const printed = row.daily || row.monthly || row.yearly || row.avann;
  if (!printed) return <span className="text-[11.5px] text-muted-foreground">–</span>;
  const keep = keepOf(row);
  const kept = isKept(row);
  return (
    <div className="flex items-center gap-1.5">
      {options ? (
        <>
          <input
            type="checkbox"
            className="h-3.5 w-3.5 accent-[hsl(var(--primary))]"
            checked={kept}
            onChange={() => onChange({ ...keep, kept: !kept })}
            disabled={disabled}
            aria-label={`${row.name} kept by the runs of a batch`}
            title="Kept by every run of a sensitivity analysis, a calibration or a validation"
          />
        </>
      ) : null}
      {options && !kept ? (
        <span className="text-[11.5px] text-muted-foreground" title="Printed for Run SWAT+ only">
          not kept
        </span>
      ) : options ? (
        <>
          <Picker
            title="Variables"
            noun="variables"
            value={keep.variables}
            choices={options.variables}
            disabled={disabled}
            onChange={(variables) => onChange({ ...keep, variables })}
          />
          {options.objects.length > 1 ? (
            <Picker
              title="Objects"
              noun="objects"
              value={keep.objects}
              choices={options.objects}
              disabled={disabled}
              onChange={(objects) => onChange({ ...keep, objects })}
            />
          ) : null}
        </>
      ) : (
        <span
          className="text-[11.5px] text-muted-foreground"
          title="SWAT+ Studio cannot keep this output in the runs of an analysis or a calibration yet; Run SWAT+ prints it."
        >
          Not kept
        </span>
      )}
      {keepsAllDaily(row, options) ? (
        <span title={DAILY_ALL_WARNING} className="text-amber-600">
          <TriangleAlert className="h-3.5 w-3.5" aria-label={DAILY_ALL_WARNING} />
        </span>
      ) : null}
    </div>
  );
}
