import { useEffect, useMemo, useRef, useState } from "react";
import { CheckCircle2, Info, Loader2, RotateCcw, Search, TriangleAlert } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import NumberField from "@/components/NumberField";
import { getRuleSettings, saveRuleSettings } from "@/lib/client";
import { useProject } from "@/lib/project";
import type { RuleChoices, RuleSetting, RuleSettings } from "@/lib/types";
import { cn } from "@/lib/utils";

// The Setup Check's rules for the open project: each one on or off, and the
// limits of those that test a value against a range. The choices are kept in
// the project (swatplus_studio_v1/app/settings/rules.json) and travel with it; the
// Setup Check uses them from its next run. The rules that reproduce the SWAT+
// Editor's model check are a group of their own, with the Editor's limits as
// defaults. Changes are kept a moment after they are made.

const SAVE_DELAY_MS = 500;

const GROUPS: { origin: RuleSetting["origin"]; title: string; note: string }[] = [
  {
    origin: "swatplus_studio",
    title: "SWAT+ Studio rules",
    note: "Written for this app, from the SWAT+ source code and modelling practice.",
  },
  {
    origin: "swatplus_check_editor_original",
    title: "SWAT+ Editor model check",
    note: "Reproduced from the SWAT+ Editor's model check, with its limits and its texts as the Editor's code has them (some of its texts quote other numbers than the ones it tests).",
  },
];

const CATEGORY_ORDER = [
  "structural",
  "numerical",
  "physical",
  "run_configuration",
  "empirical_screening",
  "observational",
  "characterization",
  "calibration_diagnostics",
];

const SEVERITY_STYLE: Record<RuleSetting["severity"], string> = {
  error: "bg-destructive/10 text-destructive",
  warning: "bg-amber-500/15 text-amber-700 dark:text-amber-300",
  info: "bg-muted text-muted-foreground",
};

/** The project's choices as the server keeps them, from the rules as shown. */
export function choicesOf(rules: RuleSetting[]): RuleChoices {
  const thresholds: RuleChoices["thresholds"] = {};
  for (const r of rules) {
    const changed = r.parameters.filter((p) => p.value !== p.default);
    if (changed.length) thresholds[r.id] = Object.fromEntries(changed.map((p) => [p.name, p.value]));
  }
  return { disabled: rules.filter((r) => !r.enabled).map((r) => r.id), thresholds };
}

const isChanged = (r: RuleSetting) => !r.enabled || r.parameters.some((p) => p.value !== p.default);

export default function RuleSettingsPanel() {
  const { project } = useProject();
  const [rules, setRules] = useState<RuleSetting[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [saveState, setSaveState] = useState<"idle" | "saving" | "saved" | "refused">("idle");
  const [saveError, setSaveError] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [changedOnly, setChangedOnly] = useState(false);
  // What the server keeps now: only a change from it is saved.
  const kept = useRef<string | null>(null);

  useEffect(() => {
    if (!project) return;
    getRuleSettings().then(
      (view: RuleSettings) => {
        kept.current = JSON.stringify(choicesOf(view.rules));
        setRules(view.rules);
      },
      (err: unknown) => setLoadError(err instanceof Error ? err.message : String(err))
    );
  }, [project?.path]);

  const choices = rules ? JSON.stringify(choicesOf(rules)) : null;
  useEffect(() => {
    if (!rules || choices === null || choices === kept.current) return;
    const id = window.setTimeout(() => {
      setSaveState("saving");
      saveRuleSettings(JSON.parse(choices) as RuleChoices).then(
        () => {
          kept.current = choices;
          setSaveState("saved");
          setSaveError(null);
        },
        (err: unknown) => {
          setSaveState("refused");
          setSaveError(err instanceof Error ? err.message : String(err));
        }
      );
    }, SAVE_DELAY_MS);
    return () => window.clearTimeout(id);
  }, [choices]);

  const update = (id: string, change: (r: RuleSetting) => RuleSetting) =>
    setRules((all) => (all ? all.map((r) => (r.id === id ? change(r) : r)) : all));

  const shown = useMemo(() => {
    if (!rules) return [];
    const words = search.trim().toLowerCase();
    return rules.filter(
      (r) =>
        (!changedOnly || isChanged(r)) &&
        (!words || `${r.id} ${r.description}`.toLowerCase().includes(words))
    );
  }, [rules, search, changedOnly]);

  if (!project) {
    return (
      <Card className="shadow-card">
        <CardContent className="px-5 py-8 text-center text-[13px] text-muted-foreground">
          Open a project: its rules and their limits are kept with it.
        </CardContent>
      </Card>
    );
  }
  if (loadError) {
    return <p className="text-[12.5px] text-destructive">The rules could not be read: {loadError}</p>;
  }
  if (!rules) return <Skeleton className="h-[420px] w-full rounded-xl" />;

  const changedCount = rules.filter(isChanged).length;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <label className="relative flex-1">
          <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-muted-foreground" />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Find a rule (id or words)"
            aria-label="Find a rule"
            className="h-9 w-full rounded-md border border-input bg-background pl-8 pr-3 text-[12.5px]"
          />
        </label>
        <Button
          variant={changedOnly ? "default" : "outline"}
          size="sm"
          onClick={() => setChangedOnly((v) => !v)}
          aria-pressed={changedOnly}
        >
          Changed only ({changedCount})
        </Button>
        <Button
          variant="outline"
          size="sm"
          className="gap-1.5"
          disabled={changedCount === 0}
          onClick={() =>
            setRules((all) =>
              all
                ? all.map((r) => ({
                    ...r,
                    enabled: true,
                    parameters: r.parameters.map((p) => ({ ...p, value: p.default })),
                  }))
                : all
            )
          }
        >
          <RotateCcw className="h-3.5 w-3.5" />
          Restore all defaults
        </Button>
      </div>

      <div className="flex items-start gap-2 text-[12px] text-muted-foreground">
        <SaveStatus state={saveState} />
        <span>
          Kept in this project and with it wherever it goes. The Setup Check uses them from its next
          run; the assistant at once.
        </span>
      </div>
      {saveError ? (
        <p className="flex items-start gap-1.5 text-[12px] text-destructive">
          <TriangleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          Not kept: {saveError}
        </p>
      ) : null}

      {GROUPS.map((group) => {
        const inGroup = shown.filter((r) => r.origin === group.origin);
        if (!inGroup.length) return null;
        const categories = CATEGORY_ORDER.filter((c) => inGroup.some((r) => r.category === c));
        return (
          <Card key={group.origin} className="shadow-card">
            <CardContent className="px-5 py-4">
              <h2 className="text-[14px] font-semibold">
                {group.title}{" "}
                <span className="font-normal text-muted-foreground">({inGroup.length})</span>
              </h2>
              <p className="mt-0.5 text-[12px] text-muted-foreground">{group.note}</p>
              {categories.map((category) => {
                const rows = inGroup.filter((r) => r.category === category);
                return (
                  <section key={category} className="mt-4">
                    <h3 className="text-[10.5px] font-medium uppercase tracking-[0.14em] text-muted-foreground">
                      {rows[0].categoryLabel}
                    </h3>
                    <ul className="mt-1.5 divide-y divide-border/60">
                      {rows.map((rule) => (
                        <RuleRow
                          key={rule.id}
                          rule={rule}
                          refusal={refusalOf(saveError, rule.id)}
                          onChange={(change) => update(rule.id, change)}
                        />
                      ))}
                    </ul>
                  </section>
                );
              })}
            </CardContent>
          </Card>
        );
      })}
      {shown.length === 0 ? (
        <p className="text-[12.5px] text-muted-foreground">No rule matches.</p>
      ) : null}
    </div>
  );
}

function SaveStatus({ state }: { state: "idle" | "saving" | "saved" | "refused" }) {
  if (state === "saving") return <Loader2 className="mt-0.5 h-3.5 w-3.5 shrink-0 animate-spin" />;
  if (state === "saved") return <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-600" />;
  return null;
}

// The part of the server's refusal about one rule ("wb.gw_ratio: low (0.9) is above...").
function refusalOf(error: string | null, id: string): string | null {
  const parts = (error ?? "").split("; ").filter((part) => part.startsWith(`${id}:`));
  return parts.length ? parts.map((part) => part.slice(id.length + 1).trim()).join("; ") : null;
}

function RuleRow({
  rule,
  refusal,
  onChange,
}: {
  rule: RuleSetting;
  refusal: string | null;
  onChange: (change: (r: RuleSetting) => RuleSetting) => void;
}) {
  const moved = rule.parameters.some((p) => p.value !== p.default);
  return (
    <li className={cn("py-2.5", !rule.enabled && "opacity-60")}>
      <div className="flex items-start gap-3">
        <input
          type="checkbox"
          checked={rule.enabled}
          onChange={(e) => onChange((r) => ({ ...r, enabled: e.target.checked }))}
          aria-label={`${rule.id} on`}
          className="mt-1 h-4 w-4 shrink-0 accent-[hsl(var(--primary))]"
        />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-[12px]">{rule.id}</span>
            <span className={cn("rounded px-1.5 py-0.5 text-[10.5px] font-medium", SEVERITY_STYLE[rule.severity])}>
              {rule.severity}
            </span>
            <span className="text-[11px] text-muted-foreground">{rule.stages.join(", ")}</span>
            {rule.caveat ? (
              <span title={rule.caveat} className="text-muted-foreground" aria-label={rule.caveat}>
                <Info className="h-3.5 w-3.5" />
              </span>
            ) : null}
          </div>
          <p className="mt-0.5 text-[12.5px] text-muted-foreground">{rule.description}</p>
          {rule.parameters.length ? (
            <div className="mt-2 flex flex-wrap items-end gap-x-4 gap-y-2">
              {rule.parameters.map((p) => (
                <label key={p.name} className="text-[11.5px]" title={`Default ${p.default}`}>
                  <span className="block text-muted-foreground">
                    {p.label}
                    {p.value !== p.default ? (
                      <span className="ml-1 text-amber-700 dark:text-amber-300">(default {p.default})</span>
                    ) : null}
                  </span>
                  <span className="mt-0.5 flex items-center gap-1.5">
                    <NumberField
                      value={p.value}
                      label={`${rule.id} ${p.label}`}
                      disabled={!rule.enabled}
                      onChange={(value) =>
                        onChange((r) => ({
                          ...r,
                          parameters: r.parameters.map((q) => (q.name === p.name ? { ...q, value } : q)),
                        }))
                      }
                      className={cn("w-24", p.value !== p.default && "border-amber-500")}
                    />
                    {p.unit ? <span className="text-muted-foreground">{p.unit}</span> : null}
                  </span>
                </label>
              ))}
              {moved ? (
                <button
                  type="button"
                  onClick={() =>
                    onChange((r) => ({
                      ...r,
                      parameters: r.parameters.map((q) => ({ ...q, value: q.default })),
                    }))
                  }
                  className="pb-1.5 text-[11.5px] text-muted-foreground underline-offset-2 hover:text-foreground hover:underline"
                >
                  Defaults
                </button>
              ) : null}
            </div>
          ) : null}
          {refusal ? (
            <p className="mt-1.5 text-[11.5px] text-destructive">Not kept: {refusal}</p>
          ) : null}
        </div>
      </div>
    </li>
  );
}
