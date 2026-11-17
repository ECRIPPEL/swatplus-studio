import { useState } from "react";
import { FileWarning, Info } from "lucide-react";
import { Button } from "@/components/ui/button";
import type { ModelOption, ModelOptionChoice, ModelOptionNeed } from "@/lib/types";
import { cn } from "@/lib/utils";

// Run SWAT+, step 3: the SWAT+ switches of codes.bsn and file.cio,
// grouped as the model's parts, each a name and its switch or list. Hovering
// the name says what it does, what the choice notes and what it writes. Choosing a value whose files the project lacks opens a
// window that names them (the option stays as it was); a choice with an
// optional file the project lacks says so before it is taken.

export const TIME_STEPS: { value: number; label: string }[] = [
  { value: 0, label: "Daily" },
  { value: 24, label: "Hourly" },
  { value: 48, label: "Every 30 minutes" },
  { value: 96, label: "Every 15 minutes" },
];

const GROUP_TEXT: Record<string, string> = {
  Water: "Runoff, evapotranspiration and soil water",
  "Plants and soil": "Plant growth, soil carbon and phosphorus",
  Channels: "Routing and water quality in the channels",
  Climate: "Inputs from the atmosphere",
};

// The boxes in three columns of about the same height: Water (six options),
// Plants and soil (three), Channels and Climate (three); a group not listed
// joins the last column.
const COLUMNS: string[][] = [["Water"], ["Plants and soil"], ["Channels", "Climate"]];

const daily = (step: number) => step <= 1;

/** The needs of a choice that stop it: missing files, unmet conditions, a daily step. */
export function blockingNeeds(choice: ModelOptionChoice, step: number): ModelOptionNeed[] {
  return choice.needs.filter((n) =>
    n.kind === "subdaily" ? daily(step) : n.kind !== "note" && !n.met
  );
}

/** What the chosen options need that the project or the time step lacks, in words. */
export function optionIssues(
  options: ModelOption[],
  values: Record<string, string>,
  step: number
): string[] {
  const issues: string[] = [];
  for (const option of options) {
    const choice = option.choices.find((c) => c.value === values[option.key]);
    if (!choice) continue;
    for (const need of blockingNeeds(choice, step)) {
      issues.push(`${option.label} (${choice.label}) needs ${need.file ?? need.text}.`);
    }
  }
  return issues;
}

/** The precipitation files whose time step is not ``step`` (a sub-daily run needs them all at it). */
export function precipitationAtOtherSteps(
  files: { file: string; tstep: number }[],
  step: number
): { file: string; tstep: number }[] {
  return daily(step) ? [] : files.filter((f) => f.tstep !== step);
}

export type Requirement = { file?: string | null; text: string };

export function RequirementsDialog({
  title,
  intro,
  items,
  folder,
  confirm,
  onConfirm,
  onClose,
}: {
  title: string;
  intro: string;
  items: Requirement[];
  folder: string | null;
  /** A choice that can be taken anyway (optional files): its button label. */
  confirm?: string;
  onConfirm?: () => void;
  onClose: () => void;
}) {
  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-background/70 backdrop-blur-sm"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="requirements-title"
        className="w-[520px] max-w-[calc(100vw-32px)] rounded-xl border border-border/70 bg-card p-5 shadow-card"
      >
        <div id="requirements-title" className="flex items-center gap-2 text-[15px] font-semibold">
          {confirm ? <Info className="h-4 w-4 text-primary" /> : <FileWarning className="h-4 w-4 text-amber-600" />}
          {title}
        </div>
        <p className="mt-2 text-[12.5px] leading-relaxed text-muted-foreground">{intro}</p>
        <ul className="mt-3 space-y-2">
          {items.map((item) => (
            <li key={`${item.file ?? ""}|${item.text}`} className="rounded-md border border-border/70 bg-muted/30 px-3 py-2">
              {item.file ? <div className="font-mono text-[12px] font-medium">{item.file}</div> : null}
              <div className="text-[12px] text-muted-foreground">{item.text}</div>
            </li>
          ))}
        </ul>
        {folder && items.some((i) => i.file) ? (
          <p className="mt-3 text-[12px] text-muted-foreground">
            The files go in the project&apos;s TxtInOut folder:{" "}
            <span className="break-all font-mono text-[11.5px] text-foreground">{folder}</span>
          </p>
        ) : null}
        <div className="mt-4 flex justify-end gap-2">
          {confirm && onConfirm ? (
            <>
              <Button size="sm" variant="outline" onClick={onClose}>
                Cancel
              </Button>
              <Button size="sm" onClick={onConfirm}>
                {confirm}
              </Button>
            </>
          ) : (
            <Button size="sm" onClick={onClose}>
              OK
            </Button>
          )}
        </div>
      </div>
    </div>
  );
}

type Pending = {
  title: string;
  intro: string;
  items: Requirement[];
  take?: () => void;
};

export default function ModelOptionsCard({
  options,
  values,
  initial,
  step,
  folder,
  disabled,
  onChange,
}: {
  options: ModelOption[];
  values: Record<string, string>;
  /** The values in the project's files, to mark the ones changed here. */
  initial: Record<string, string>;
  step: number;
  folder: string | null;
  disabled: boolean;
  onChange: (key: string, value: string) => void;
}) {
  const [pending, setPending] = useState<Pending | null>(null);

  const choose = (option: ModelOption, value: string) => {
    const choice = option.choices.find((c) => c.value === value);
    if (!choice) return;
    const blocking = blockingNeeds(choice, step);
    if (blocking.length) {
      setPending({
        title: switchValues(option)
          ? `${option.label} cannot be turned on yet`
          : `${option.label}: "${choice.label}" cannot be chosen yet`,
        intro: blocking.some((n) => n.kind === "file")
          ? "The project does not have these files, so the option stays as it was. Add them and choose it again."
          : "The option stays as it was until these are in place.",
        items: blocking.map((n) => ({
          file: n.kind === "file" ? n.file : null,
          text: n.kind === "subdaily" ? `Needs ${n.text}.` : n.kind === "condition" ? `Needs ${n.text}.` : n.text,
        })),
      });
      return;
    }
    const optional = choice.needs.filter((n) => n.kind === "note" && n.file && !n.met);
    if (optional.length) {
      setPending({
        title: `${option.label}: ${choice.label}`,
        intro: "The project does not have this optional file:",
        items: optional.map((n) => ({ file: n.file, text: n.text })),
        take: () => onChange(option.key, value),
      });
      return;
    }
    onChange(option.key, value);
  };

  const groups = [...new Set(options.map((o) => o.group))];
  const placed = new Set(COLUMNS.flat());
  const columns = COLUMNS.map((c, i) =>
    (i === COLUMNS.length - 1 ? [...c, ...groups.filter((g) => !placed.has(g))] : c).filter((g) =>
      groups.includes(g)
    )
  ).filter((c) => c.length);
  return (
    <>
      <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
        {columns.map((column) => (
          <div key={column.join("|")} className="flex min-w-0 flex-col gap-3">
        {column.map((group, index) => (
          <section
            key={group}
            className={cn(
              "min-w-0 rounded-lg border border-border/70 px-3 pb-1.5 pt-2",
              index === column.length - 1 && "flex-1"
            )}
          >
            <div
              className="mb-0.5 text-[10.5px] font-medium uppercase tracking-[0.12em] text-muted-foreground"
              title={GROUP_TEXT[group]}
            >
              {group}
            </div>
            <div>
              {options
                .filter((o) => o.group === group)
                .map((o) => (
                  <OptionRow
                    key={o.key}
                    option={o}
                    value={values[o.key] ?? o.value}
                    changed={(values[o.key] ?? o.value) !== (initial[o.key] ?? o.value)}
                    disabled={disabled}
                    onChoose={(v) => choose(o, v)}
                  />
                ))}
            </div>
          </section>
        ))}
          </div>
        ))}
      </div>
      {pending ? (
        <RequirementsDialog
          title={pending.title}
          intro={pending.intro}
          items={pending.items}
          folder={folder}
          confirm={pending.take ? "Use it anyway" : undefined}
          onConfirm={
            pending.take
              ? () => {
                  pending.take?.();
                  setPending(null);
                }
              : undefined
          }
          onClose={() => setPending(null)}
        />
      ) : null}
    </>
  );
}

/** An option whose two choices are Off and On shows as a switch. */
function switchValues(option: ModelOption): { off: string; on: string } | null {
  const [a, b] = option.choices;
  if (option.choices.length !== 2 || a.label !== "Off" || b.label !== "On") return null;
  return { off: a.value, on: b.value };
}

/** The hover note of an option: what it does, what the choice notes, and what it writes. */
function hoverNote(option: ModelOption, choice: ModelOptionChoice | undefined): string {
  const notes = (choice?.needs ?? []).filter((n) => n.kind === "note").map((n) => n.text);
  return [option.text, ...notes, `Writes ${option.where}.`].join("\n");
}

function OptionRow({
  option,
  value,
  changed,
  disabled,
  onChoose,
}: {
  option: ModelOption;
  value: string;
  changed: boolean;
  disabled: boolean;
  onChoose: (value: string) => void;
}) {
  const choice = option.choices.find((c) => c.value === value);
  const toggle = switchValues(option);
  const note = hoverNote(option, choice);
  return (
    <div className="flex h-8 items-center justify-between gap-2">
      <span
        title={note}
        className="flex min-w-0 cursor-help items-center gap-1.5 truncate text-[12.5px] underline decoration-muted-foreground/30 decoration-dotted underline-offset-4"
      >
        {changed ? (
          <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-primary" title="Changed: written when SWAT+ runs" />
        ) : null}
        <span className="truncate">{option.label}</span>
      </span>
      {toggle ? (
        <button
          type="button"
          role="switch"
          aria-checked={value === toggle.on}
          aria-label={option.label}
          title={note}
          disabled={disabled}
          onClick={() => onChoose(value === toggle.on ? toggle.off : toggle.on)}
          className={cn(
            "relative h-5 w-9 shrink-0 rounded-full transition-colors disabled:opacity-50",
            value === toggle.on ? "bg-primary" : "bg-muted-foreground/30"
          )}
        >
          <span
            className={cn(
              "absolute top-0.5 h-4 w-4 rounded-full bg-white shadow transition-[left]",
              value === toggle.on ? "left-[18px]" : "left-0.5"
            )}
          />
        </button>
      ) : (
        <select
          value={value}
          disabled={disabled}
          onChange={(e) => onChoose(e.target.value)}
          aria-label={option.label}
          title={note}
          className={cn(
            "h-7 w-[48%] min-w-[110px] max-w-[170px] shrink-0 rounded-md border border-input bg-background px-1.5 text-[12px]",
            changed && "border-primary/60"
          )}
        >
          {option.choices.map((c) => (
            <option key={c.value} value={c.value}>
              {c.label}
            </option>
          ))}
        </select>
      )}
    </div>
  );
}
