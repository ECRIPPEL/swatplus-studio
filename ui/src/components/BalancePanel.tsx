import { useMemo, useState, type ReactNode } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import EndpointPlaceholder from "@/components/EndpointPlaceholder";
import {
  CarbonCycleDiagram,
  NitrogenCycleDiagram,
  PhosphorusCycleDiagram,
  WaterCycleDiagram,
} from "@/components/BalanceDiagrams";
import { getBalance, getBalanceOptions } from "@/lib/client";
import type { BalanceScope, BalanceView } from "@/lib/types";
import { dataOf, useEndpoint } from "@/lib/useEndpoint";
import { formatNumber } from "@/lib/utils";

// Module 3: the average annual water, nitrogen, phosphorus and carbon balance
// of the whole basin, one subbasin or one HRU, drawn as cycle diagrams with
// the SWAT+ values in their boxes.

type Cycle = "water" | "nitrogen" | "phosphorus" | "carbon";

const SCOPES: { key: BalanceScope; label: string }[] = [
  { key: "basin", label: "Basin" },
  { key: "subbasin", label: "Subbasin" },
  { key: "hru", label: "HRU" },
];

const CYCLES: { key: Cycle; label: string; unit: string }[] = [
  { key: "water", label: "Water", unit: "mm/yr" },
  { key: "nitrogen", label: "Nitrogen", unit: "kg/ha/yr" },
  { key: "phosphorus", label: "Phosphorus", unit: "kg/ha/yr" },
  { key: "carbon", label: "Carbon", unit: "kg C/ha/yr" },
];

const MAX_HRUS_LISTED = 200;

// While the list of sources is loading, a model named in the link fetches nothing.
const NEVER = new Promise<never>(() => {});

const selectClass =
  "h-8 rounded-md border border-input bg-background px-2 text-[12.5px] outline-none focus:ring-1 focus:ring-primary";

/**
 * ``bare``: on a page of its own, without the card around it; its title is
 * then the page's header, under ``overline``, with ``below`` under the title.
 * ``source``: whose outputs, the last run ("last") or a model's mean of its runs.
 */
export default function BalancePanel({
  bare = false,
  overline,
  below,
  source = "last",
}: {
  bare?: boolean;
  overline?: string;
  below?: ReactNode;
  source?: string | null;
}) {
  const optionsState = useEndpoint(getBalanceOptions);
  const options = dataOf(optionsState);
  const [scope, setScope] = useState<BalanceScope>("basin");
  const [subbasin, setSubbasin] = useState<string | null>(null);
  const [hru, setHru] = useState<string | null>(null);
  const [cycle, setCycle] = useState<Cycle>("water");
  const [hruQuery, setHruQuery] = useState("");

  // A basin has thousands of HRUs: list those matching the search, by name or land use.
  const hruMatches = useMemo(() => {
    const query = hruQuery.trim().toLowerCase();
    const all = options?.hrus ?? [];
    const found = query
      ? all.filter((o) => o.label.toLowerCase().includes(query) || (o.landUse ?? "").toLowerCase().includes(query))
      : all;
    return { shown: found.slice(0, MAX_HRUS_LISTED), total: found.length };
  }, [options, hruQuery]);

  const id =
    scope === "basin"
      ? "basin"
      : scope === "subbasin"
        ? (subbasin ?? options?.subbasins[0]?.id ?? null)
        : (hru ?? options?.hrus[0]?.id ?? null);
  // A model named in the link waits for the list of sources (source null).
  const viewState = useEndpoint(
    () =>
      source === null
        ? NEVER
        : id
          ? getBalance(scope, id, source)
          : Promise.reject(new Error(`no ${scope} to show`)),
    `${scope}|${id ?? ""}|${source ?? ""}`
  );
  const view = dataOf(viewState);
  const unit = CYCLES.find((c) => c.key === cycle)?.unit ?? "";

  const header = (
    <>
        <div className="flex flex-wrap items-start justify-between gap-3">
          {bare ? (
            <div className="min-w-0">
              {overline ? (
                <div className="mb-1.5 text-[10.5px] font-medium uppercase tracking-[0.14em] text-muted-foreground">
                  {overline}
                </div>
              ) : null}
              <h1 className="text-[26px] font-semibold leading-[1.15] tracking-[-0.02em]">
                Water and Nutrient Balance
              </h1>
              {below ? <div className="mt-3">{below}</div> : null}
            </div>
          ) : (
            <div>
              <CardTitle className="text-[15px] font-semibold">Water and nutrient balance</CardTitle>
              <div className="text-[12px] text-muted-foreground">
                Evaluates the annual average balances from SWAT+ outputs in {unit}.
              </div>
            </div>
          )}
          <div className="flex flex-wrap items-center gap-2">
            <div className="flex gap-1">
              {SCOPES.map((s) => (
                <Button
                  key={s.key}
                  size="sm"
                  variant={s.key === scope ? "default" : "outline"}
                  onClick={() => setScope(s.key)}
                >
                  {s.label}
                </Button>
              ))}
            </div>
            {scope === "subbasin" && options ? (
              <select className={selectClass} value={id ?? ""} onChange={(e) => setSubbasin(e.target.value)}>
                {options.subbasins.map((o) => (
                  <option key={o.id} value={o.id}>
                    {o.label} · {formatNumber(o.areaHa / 100, 0)} km² · {o.hrus} HRUs
                  </option>
                ))}
              </select>
            ) : null}
            {scope === "hru" && options ? (
              <>
                <input
                  className={`${selectClass} w-[180px]`}
                  placeholder="Find an HRU or land use"
                  value={hruQuery}
                  onChange={(e) => setHruQuery(e.target.value)}
                />
                <select className={selectClass} value={id ?? ""} onChange={(e) => setHru(e.target.value)}>
                  {id && !hruMatches.shown.some((o) => o.id === id) ? <option value={id}>{id}</option> : null}
                  {hruMatches.shown.map((o) => (
                    <option key={o.id} value={o.id}>
                      {o.label} · {o.landUse} · subbasin {o.subbasin ?? "–"} · {formatNumber(o.areaHa, 0)} ha
                    </option>
                  ))}
                </select>
                {hruMatches.total > hruMatches.shown.length ? (
                  <span className="text-[11.5px] text-muted-foreground">
                    first {hruMatches.shown.length} of {hruMatches.total.toLocaleString()}; refine the search
                  </span>
                ) : null}
              </>
            ) : null}
          </div>
        </div>
        <div className="flex flex-wrap gap-1 border-b">
          {CYCLES.map((c) => (
            <button
              key={c.key}
              type="button"
              onClick={() => setCycle(c.key)}
              className={
                c.key === cycle
                  ? "border-b-2 border-primary px-3 py-1.5 text-[12.5px] font-medium"
                  : "border-b-2 border-transparent px-3 py-1.5 text-[12.5px] text-muted-foreground hover:text-foreground"
              }
            >
              {c.label}
            </button>
          ))}
        </div>
    </>
  );
  const body = (
    <>
        {view ? (
          <>
            <Summary view={view} />
            {cycle === "water" ? <WaterCycleDiagram water={view.water} /> : null}
            {cycle === "nitrogen" ? <NitrogenCycleDiagram n={view.nitrogen} /> : null}
            {cycle === "phosphorus" ? <PhosphorusCycleDiagram p={view.phosphorus} /> : null}
            {cycle === "carbon" ? <CarbonCycleDiagram c={view.carbon} model={view.carbonModel} /> : null}
            {view.notes.map((note) => (
              <div key={note} className="text-[12px] text-muted-foreground">
                {note}
              </div>
            ))}
          </>
        ) : (
          <EndpointPlaceholder
            state={optionsState.status === "ready" ? viewState : optionsState}
            label="Water and nutrient balance"
            className="h-[420px]"
            skeleton={<Skeleton className="h-[420px] w-full rounded-none" />}
          />
        )}
    </>
  );
  if (bare) {
    return (
      <section className="space-y-3">
        <div className="space-y-3">{header}</div>
        {body}
      </section>
    );
  }
  return (
    <Card result className="shadow-card">
      <CardHeader className="space-y-3 pb-2">{header}</CardHeader>
      <CardContent className="space-y-3">{body}</CardContent>
    </Card>
  );
}

function Summary({ view }: { view: BalanceView }) {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[12.5px]">
      <span className="font-medium">{view.label}</span>
      <span className="text-muted-foreground">
        {formatNumber(view.areaHa / 100, 1)} km² · {view.hrus.toLocaleString()} HRUs
      </span>
      {view.landUses.length > 1 ? (
        <span className="flex flex-wrap gap-1">
          {view.landUses.map((lu) => (
            <Badge key={lu.name} variant="muted">
              {lu.name} {formatNumber(lu.sharePct, 0)}%
            </Badge>
          ))}
        </span>
      ) : view.landUses[0] ? (
        <Badge variant="muted">{view.landUses[0].name}</Badge>
      ) : null}
    </div>
  );
}
