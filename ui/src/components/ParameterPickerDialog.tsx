import { useEffect, useMemo, useState } from "react";
import { ListPlus, Search } from "lucide-react";
import { Button } from "@/components/ui/button";
import EndpointPlaceholder from "@/components/EndpointPlaceholder";
import { Skeleton } from "@/components/ui/skeleton";
import { getParameterCatalog, type CatalogParameter } from "@/lib/calibrationSetup";
import { compact, objectLabel, PARAMETER_NOTE } from "@/lib/parameterNotes";
import { dataOf, useEndpoint } from "@/lib/useEndpoint";
import { cn } from "@/lib/utils";

// "Add parameters": the parameters SWAT+ can calibrate in this project (its
// cal_parms.cal), searchable by name or description and filtered by the
// object they change. The ones already tested at this scale show ticked.

export default function ParameterPickerDialog({
  title,
  present,
  onAdd,
  onClose,
}: {
  title: string;
  /** cal_parms.cal names already tested at this scale. */
  present: Set<string>;
  onAdd: (chosen: CatalogParameter[]) => void;
  onClose: () => void;
}) {
  const state = useEndpoint(getParameterCatalog);
  const catalog = dataOf(state);
  const [query, setQuery] = useState("");
  const [object, setObject] = useState<string | null>(null);
  const [chosen, setChosen] = useState<Set<string>>(new Set());

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  // What the parameters change, in the order of the file, with how many each has
  // (the three gwflow object types share one name).
  const objects = useMemo(() => {
    const counts = new Map<string, number>();
    for (const p of catalog ?? []) {
      const label = objectLabel(p.objType);
      counts.set(label, (counts.get(label) ?? 0) + 1);
    }
    return [...counts.entries()];
  }, [catalog]);

  const shown = useMemo(() => {
    const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
    return (catalog ?? []).filter((p) => {
      if (object !== null && objectLabel(p.objType) !== object) return false;
      const text = `${p.name} ${PARAMETER_NOTE[p.name] ?? ""} ${objectLabel(p.objType)}`.toLowerCase();
      return words.every((w) => text.includes(w));
    });
  }, [catalog, query, object]);

  const toggle = (name: string) =>
    setChosen((now) => {
      const next = new Set(now);
      if (next.has(name)) next.delete(name);
      else next.add(name);
      return next;
    });

  const add = () => {
    onAdd((catalog ?? []).filter((p) => chosen.has(p.name)));
    onClose();
  };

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
        aria-labelledby="pick-parameters-title"
        className="flex max-h-[86vh] w-[760px] max-w-[calc(100vw-32px)] flex-col rounded-xl border border-border/70 bg-card p-5 shadow-card"
      >
        <div id="pick-parameters-title" className="flex items-center gap-2 text-[15px] font-semibold">
          <ListPlus className="h-4 w-4 text-primary" />
          {title}
        </div>
        <p className="mt-1.5 text-[12.5px] leading-relaxed text-muted-foreground">
          The parameters SWAT+ can calibrate in this project, from its cal_parms.cal. A new one
          starts as a replaced value over its whole legal range; set its change and range in the
          table afterwards.
        </p>

        <div className="mt-3 flex items-center gap-2">
          <div className="relative min-w-0 flex-1">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
            <input
              autoFocus
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search by name or description, e.g. snow, manning, k"
              aria-label="Search the parameters"
              className="h-9 w-full rounded-md border border-input bg-background pl-8 pr-2.5 text-[12.5px] outline-none focus:border-primary/50 focus:ring-2 focus:ring-primary/20"
            />
          </div>
        </div>
        <div className="mt-2 flex flex-wrap gap-1.5">
          {[[null, catalog?.length ?? 0] as const, ...objects].map(([type, count]) => (
            <button
              key={type ?? "all"}
              type="button"
              onClick={() => setObject(type)}
              className={cn(
                "rounded-full border px-2.5 py-0.5 text-[11.5px] transition-colors",
                object === type
                  ? "border-primary/40 bg-primary/10 text-primary"
                  : "border-border text-muted-foreground hover:text-foreground"
              )}
            >
              {type ?? "All"} · {count}
            </button>
          ))}
        </div>

        <div className="mt-3 min-h-[200px] flex-1 overflow-y-auto rounded-lg border">
          {catalog ? (
            shown.length ? (
              <table className="w-full text-[12.5px]">
                <thead className="sticky top-0 bg-card">
                  <tr className="border-b text-left text-[10.5px] uppercase tracking-[0.1em] text-muted-foreground">
                    <th className="w-8 py-2 pl-3" aria-label="Add" />
                    <th className="py-2 pr-3 font-medium">Parameter</th>
                    <th className="py-2 pr-3 font-medium">Changes</th>
                    <th className="py-2 pr-3 text-right font-medium">Legal range</th>
                    <th className="py-2 pr-3 font-medium">Units</th>
                  </tr>
                </thead>
                <tbody>
                  {shown.map((p) => {
                    const already = present.has(p.name);
                    return (
                      <tr
                        key={p.name}
                        className={cn("border-b last:border-0", already ? "text-muted-foreground" : "cursor-pointer hover:bg-muted/40")}
                        onClick={() => {
                          if (!already) toggle(p.name);
                        }}
                      >
                        <td className="py-1.5 pl-3">
                          <input
                            type="checkbox"
                            className="h-3.5 w-3.5 accent-[hsl(var(--primary))]"
                            checked={already || chosen.has(p.name)}
                            disabled={already}
                            onChange={() => toggle(p.name)}
                            onClick={(e) => e.stopPropagation()}
                            aria-label={`Add ${p.name}`}
                          />
                        </td>
                        <td className="py-1.5 pr-3">
                          <span className="font-mono text-[12px]">{p.name}</span>
                          {already ? <span className="ml-1.5 text-[11px]">already in</span> : null}
                          {PARAMETER_NOTE[p.name] ? (
                            <div className="text-[11.5px] text-muted-foreground">{PARAMETER_NOTE[p.name]}</div>
                          ) : null}
                        </td>
                        <td className="whitespace-nowrap py-1.5 pr-3 text-[12px]">{objectLabel(p.objType)}</td>
                        <td className="whitespace-nowrap py-1.5 pr-3 text-right font-mono text-[11.5px] tabular-nums">
                          {compact(p.absMin)} to {compact(p.absMax)}
                        </td>
                        <td className="py-1.5 pr-3 text-[11.5px] text-muted-foreground">{p.units ?? "–"}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            ) : (
              <div className="px-3 py-6 text-center text-[12.5px] text-muted-foreground">
                No parameter matches. Try another word or another object.
              </div>
            )
          ) : (
            <EndpointPlaceholder
              state={state}
              label="Parameters"
              className="h-[200px]"
              skeleton={<Skeleton className="h-[200px] w-full" />}
            />
          )}
        </div>

        <div className="mt-4 flex items-center justify-between gap-2">
          <span className="text-[12px] text-muted-foreground">
            {chosen.size ? `${chosen.size} chosen` : "Tick the parameters to add"}
          </span>
          <div className="flex gap-2">
            <Button variant="outline" size="sm" onClick={onClose}>
              Cancel
            </Button>
            <Button size="sm" onClick={add} disabled={chosen.size === 0}>
              Add {chosen.size || ""} parameter{chosen.size === 1 ? "" : "s"}
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}
