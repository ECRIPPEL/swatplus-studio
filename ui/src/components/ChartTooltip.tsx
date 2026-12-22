import type { TooltipProps } from "recharts";
import type { NameType, ValueType } from "recharts/types/component/DefaultTooltipContent";

interface ChartTooltipProps
  extends Omit<TooltipProps<ValueType, NameType>, "formatter" | "labelFormatter"> {
  /** A number as the chart shows it, unit included (the older form, for one value per series). */
  formatter?: (value: number, name?: string) => string;
  /** A number as the chart shows it, without the unit; `unit` follows once. */
  format?: (value: number) => string;
  unit?: string;
  labelFormatter?: (label: string | number) => string;
}

// A series' value at the hovered date: one number, or a band's two limits
// (Recharts hands a range area's value as `[low, high]`).
type Value = number | [number | null, number | null];

function toValue(raw: unknown): Value | null {
  if (Array.isArray(raw)) {
    const [low, high] = raw.map((v) => (typeof v === "number" && Number.isFinite(v) ? v : null));
    return low === null && high === null ? null : [low ?? null, high ?? null];
  }
  if (raw === null || raw === undefined || raw === "") return null;
  const n = Number(raw);
  return Number.isFinite(n) ? n : null;
}

export default function ChartTooltip({
  active,
  payload,
  label,
  formatter,
  format,
  unit,
  labelFormatter,
}: ChartTooltipProps) {
  if (!active || !payload || payload.length === 0) return null;

  const rows = payload.flatMap((p) => {
    const value = toValue(p.value);
    return value === null ? [] : [{ p, value }];
  });
  if (rows.length === 0) return null;

  const show = (value: Value, name?: string): string => {
    const one = (n: number | null): string => {
      if (n === null) return "n/a";
      if (format) return format(n);
      if (formatter) return formatter(n, name);
      return String(n);
    };
    // With `format`, the unit is written once, after the value or the band.
    const suffix = format && unit ? ` ${unit}` : "";
    return Array.isArray(value)
      ? `${one(value[0])}–${one(value[1])}${suffix}`
      : `${one(value)}${suffix}`;
  };

  return (
    <div className="rounded-lg border bg-popover/97 px-3 py-2 text-xs shadow-pop backdrop-blur">
      {label !== undefined && (
        <div className="mb-1 font-mono text-[10px] uppercase tracking-[0.1em] text-muted-foreground">
          {labelFormatter ? labelFormatter(label as string | number) : label}
        </div>
      )}
      <div className="space-y-1">
        {rows.map(({ p, value }, i) => (
          <div key={i} className="flex items-center gap-2.5">
            <span
              className="h-2 w-2 shrink-0 rounded-sm"
              style={{ background: (p.color as string) ?? "hsl(var(--primary))" }}
            />
            {p.name !== undefined && (
              <span className="text-muted-foreground">{p.name}</span>
            )}
            <span className="ml-auto font-mono tabular-nums text-foreground">
              {show(value, p.name as string | undefined)}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}
