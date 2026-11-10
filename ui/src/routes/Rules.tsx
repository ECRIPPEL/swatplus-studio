import { useMemo, useState } from "react";
import { ExternalLink, Search } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import PageHeader from "@/components/PageHeader";
import EndpointPlaceholder from "@/components/EndpointPlaceholder";
import { getRuleCatalog, type CatalogRule, type RuleStage } from "@/lib/resources";
import { dataOf, useEndpoint } from "@/lib/useEndpoint";
import { cn } from "@/lib/utils";

const STAGES: { id: RuleStage; label: string; desc: string }[] = [
  {
    id: "setup",
    label: "Setup check",
    desc: "Run on the input files, before SWAT+ runs.",
  },
  {
    id: "calibration",
    label: "Calibration",
    desc: "Describe the plan and the results of a calibration.",
  },
  {
    id: "evaluation",
    label: "Evaluation",
    desc: "Run on the outputs of a finished SWAT+ run.",
  },
];

const SEVERITY_VARIANT = { error: "destructive", warning: "warning", info: "info" } as const;

/** The last path part of a source link, e.g. "sq_canopyint.f90". */
function sourceLabel(url: string): string {
  return url.replace(/[#?].*$/, "").replace(/\/$/, "").split("/").pop() || url;
}

function matches(rule: CatalogRule, query: string): boolean {
  if (!query) return true;
  const text = `${rule.id} ${rule.description} ${rule.origin ?? ""}`.toLowerCase();
  return query
    .toLowerCase()
    .split(/\s+/)
    .every((word) => text.includes(word));
}

export default function Rules() {
  const state = useEndpoint(getRuleCatalog);
  const rules = dataOf(state);
  const [stage, setStage] = useState<RuleStage | "all">("all");
  const [query, setQuery] = useState("");

  // A rule that runs at several stages is listed under its first one.
  const groups = useMemo(() => {
    const shown = (rules ?? []).filter((r) => matches(r, query.trim()));
    return STAGES.map((s) => ({ ...s, rules: shown.filter((r) => r.stages[0] === s.id) })).filter(
      (g) => stage === "all" || g.id === stage
    );
  }, [rules, query, stage]);
  const total = groups.reduce((n, g) => n + g.rules.length, 0);

  return (
    <div className="mx-auto max-w-[1080px] space-y-6">
      <PageHeader
        overline="Resources"
        title="Rule catalog"
        desc="Every check SWAT+ai can make on a project, in plain words. A rule only reports what it finds in your files; it never changes them."
      />

      <div className="flex flex-wrap items-center gap-2">
        {[{ id: "all" as const, label: "All" }, ...STAGES].map((s) => (
          <button
            key={s.id}
            type="button"
            onClick={() => setStage(s.id)}
            className={cn(
              "h-8 rounded-lg border px-3 text-[12.5px] font-medium transition-colors",
              stage === s.id
                ? "border-foreground bg-foreground text-background"
                : "border-border/70 bg-card text-muted-foreground hover:text-foreground"
            )}
          >
            {s.label}
            {rules ? (
              <span className="ml-1.5 font-mono text-[10.5px] opacity-70">
                {s.id === "all" ? rules.length : rules.filter((r) => r.stages[0] === s.id).length}
              </span>
            ) : null}
          </button>
        ))}
        <div className="relative ml-auto">
          <Search className="absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search the rules…"
            aria-label="Search the rules"
            className="h-8 w-[240px] rounded-lg border border-border/70 bg-card pl-8 pr-3 text-[12.5px] placeholder:text-muted-foreground/70 focus:border-primary/40 focus:outline-none focus:ring-2 focus:ring-primary/25"
          />
        </div>
      </div>

      {rules ? (
        total === 0 ? (
          <p className="text-[13px] text-muted-foreground">No rule matches “{query.trim()}”.</p>
        ) : (
          groups
            .filter((g) => g.rules.length > 0)
            .map((group) => (
              <section key={group.id} className="space-y-2">
                <div className="flex items-baseline gap-2.5">
                  <h2 className="text-[14px] font-semibold">{group.label}</h2>
                  <span className="text-[12px] text-muted-foreground">
                    {group.rules.length} {group.rules.length === 1 ? "rule" : "rules"} ·{" "}
                    {group.desc}
                  </span>
                </div>
                <Card className="shadow-card">
                  <CardContent className="divide-y divide-border/60 px-5 py-1">
                    {group.rules.map((rule) => (
                      <RuleRow key={rule.id} rule={rule} />
                    ))}
                  </CardContent>
                </Card>
              </section>
            ))
        )
      ) : (
        <EndpointPlaceholder
          state={state}
          label="Rule catalog"
          className="h-[240px]"
          skeleton={<Skeleton className="h-[240px] w-full rounded-xl" />}
        />
      )}
    </div>
  );
}

function RuleRow({ rule }: { rule: CatalogRule }) {
  return (
    <div className="flex items-start gap-4 py-3">
      <div className="w-[76px] shrink-0 pt-0.5">
        <Badge variant={SEVERITY_VARIANT[rule.severity]}>{rule.severity}</Badge>
      </div>
      <div className="min-w-0 flex-1">
        <div className="text-[13px] leading-snug">{rule.description}</div>
        <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-muted-foreground">
          <span className="font-mono">{rule.id}</span>
          {rule.stages.length > 1 ? <span>also at: {rule.stages.slice(1).join(", ")}</span> : null}
          {rule.origin ? <span>from the {rule.origin}</span> : null}
          {rule.sources.map((url) => (
            <a
              key={url}
              href={url}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 text-primary underline-offset-2 hover:underline"
            >
              {sourceLabel(url)}
              <ExternalLink className="h-2.5 w-2.5" />
            </a>
          ))}
        </div>
      </div>
    </div>
  );
}
