import { useState } from "react";
import { ChevronDown, ChevronUp, Loader2, RotateCcw, Search } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import FindObservedDialog from "@/components/FindObservedDialog";
import { updateStation } from "@/lib/client";
import type {
  ChannelPosition,
  ObservedStation,
  ObservedStations,
  StationChange,
  StationMatch,
} from "@/lib/types";
import { cn, formatNumber } from "@/lib/utils";

// The observed data of the open project, on Home: import them (a Weather
// Extractor download in a folder the user chooses, or a flow CSV), see the
// channel each station was paired with, change it by hand, say where along
// the channel the station sits, and leave stations out. The Evaluation and
// Calibration screens use the stations kept here. The table folds away
// under its title.

const MATCH: Record<
  StationMatch,
  { label: string; variant: "success" | "warning" | "secondary" | "destructive" | "outline" }
> = {
  area: { label: "auto · area", variant: "success" },
  area_far: { label: "auto · area, farther", variant: "warning" },
  distance: { label: "auto · distance", variant: "warning" },
  manual: { label: "by hand", variant: "secondary" },
  unmatched: { label: "no channel", variant: "outline" },
  duplicate: { label: "channel taken", variant: "outline" },
  excluded: { label: "left out", variant: "outline" },
};

// Where the station sits along its channel, and the simulated flow it is
// compared with.
const POSITIONS: { value: ChannelPosition; label: string }[] = [
  { value: "inlet", label: "Start · flo_in" },
  { value: "middle", label: "Middle · mean" },
  { value: "outlet", label: "End · flo_out" },
];

const OPEN_KEY = "swatplusai.observedStations.open";

function readOpen(): boolean {
  try {
    return window.localStorage.getItem(OPEN_KEY) !== "0";
  } catch {
    return true;
  }
}

function writeOpen(open: boolean): void {
  try {
    window.localStorage.setItem(OPEN_KEY, open ? "1" : "0");
  } catch {
    // The table just opens again next time.
  }
}

export default function ObservedStationsCard({
  observed,
  onChange,
}: {
  observed: ObservedStations | null;
  onChange: (next: ObservedStations) => void;
}) {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [finding, setFinding] = useState(false);
  const [open, setOpen] = useState(readOpen);
  const [showLeftOut, setShowLeftOut] = useState(false);

  const change = async (station: string, what: StationChange) => {
    setBusy(station);
    setError(null);
    try {
      onChange(await updateStation(station, what));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const toggleOpen = () => {
    setOpen((now) => {
      writeOpen(!now);
      return !now;
    });
  };

  const stations = observed?.stations ?? [];
  const leftOut = stations.filter((s) => s.match === "excluded");
  const kept = stations.filter((s) => s.match !== "excluded");
  const shown = showLeftOut ? stations : kept;
  const paired = stations.filter((s) => s.channelId !== null).length;

  return (
    <Card className="shadow-card">
      <CardHeader className="flex flex-row items-start justify-between gap-3 pb-2">
        <div className="min-w-0">
          <CardTitle className="text-[14px] font-semibold">Observed data</CardTitle>
          <div className={cn("mt-0.5 text-[11.5px] text-muted-foreground", observed?.source && "truncate")}>
            {observed?.source
              ? `${paired} of ${kept.length} stations paired with a channel${
                  leftOut.length ? ` (${leftOut.length} left out)` : ""
                } · ${observed.source}`
              : "Import the observed streamflow once for the project: the Evaluation and Calibration screens use it. Point at the folder of a Weather Extractor download (USGS water data or ANA HidroWeb), or import a flow CSV."}
          </div>
        </div>
        <div className="flex shrink-0 gap-2">
          {stations.length ? (
            <Button size="sm" variant="outline" className="gap-1.5" onClick={toggleOpen}>
              {open ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
              {open ? "Hide" : "Show"}
            </Button>
          ) : null}
          <Button
            size="sm"
            variant={observed?.source ? "outline" : "default"}
            className="gap-1.5"
            onClick={() => setFinding(true)}
            disabled={busy !== null}
          >
            <Search className="h-3.5 w-3.5" />
            Import observed data
          </Button>
        </div>
      </CardHeader>
      {finding ? (
        <FindObservedDialog onClose={() => setFinding(false)} onImported={onChange} />
      ) : null}
      {open || error ? (
        <CardContent>
          {error ? <p className="mb-2 text-[12px] text-destructive">{error}</p> : null}
          {open && stations.length ? (
            <div className="overflow-x-auto">
              <table className="w-full text-[12.5px]">
                <thead>
                  <tr className="whitespace-nowrap border-b text-left text-[10.5px] uppercase tracking-[0.1em] text-muted-foreground">
                    <th className="w-7 py-2 pr-2 font-medium" aria-label="Use" />
                    <th className="py-2 pr-3 font-medium">Station</th>
                    <th className="py-2 pr-3 text-right font-medium">Area km²</th>
                    <th className="py-2 pr-3 font-medium">Record</th>
                    <th className="py-2 pr-3 font-medium">Series</th>
                    <th className="py-2 pr-3 font-medium">Channel</th>
                    <th className="py-2 pr-3 font-medium">Position</th>
                    <th className="py-2 pr-3 text-right font-medium">Distance</th>
                    <th className="py-2 pr-3 text-right font-medium">Area ratio</th>
                    <th className="py-2 font-medium">Pairing</th>
                  </tr>
                </thead>
                <tbody>
                  {shown.map((s) => (
                    <StationRow
                      key={`${s.code}:${s.channelId ?? ""}:${s.match}`}
                      station={s}
                      busy={busy === s.code}
                      onChange={(what) => void change(s.code, what)}
                    />
                  ))}
                </tbody>
              </table>
              <div className="mt-2 flex flex-wrap items-baseline justify-between gap-2 text-[11px] text-muted-foreground">
                <p className="max-w-[760px]">
                  Automatic pairing: the channel within 2 km whose drainage area (chandeg.con) is
                  within 25 % of the station&apos;s, or the nearest one when the station has no
                  drainage area; failing that, a channel within 10 km whose drainage area is within
                  10 % (on a large river a channel&apos;s coordinates can lie kilometres from a gauge
                  on it: check these). Type another channel number to compare the station with it, and
                  set where the station sits along the channel: its start reads the
                  channel&apos;s flo_in, its middle the mean of flo_in and flo_out, its end flo_out.
                  Untick a station to leave it out.
                </p>
                {leftOut.length ? (
                  <button
                    type="button"
                    onClick={() => setShowLeftOut((now) => !now)}
                    className="underline-offset-2 hover:text-foreground hover:underline"
                  >
                    {showLeftOut
                      ? "Hide the stations left out"
                      : `${leftOut.length} station${leftOut.length === 1 ? "" : "s"} left out · show`}
                  </button>
                ) : null}
              </div>
            </div>
          ) : null}
        </CardContent>
      ) : null}
    </Card>
  );
}

// "Streamflow (00060), daily mean" -> "daily mean"; tide-filtered kept.
function shortSeries(series: string | null): string {
  if (!series) return "–";
  return series
    .replace("Streamflow (00060), ", "")
    .replace("Streamflow, tide-filtered (72137), ", "tide-filtered, ")
    .replace("continuous, averaged by day", "continuous → daily")
    .replace("Discharge (ANA HidroWeb), daily", "ANA daily");
}

function StationRow({
  station: s,
  busy,
  onChange,
}: {
  station: ObservedStation;
  busy: boolean;
  onChange: (what: StationChange) => void;
}) {
  const [draft, setDraft] = useState(s.channelId === null ? "" : String(s.channelId));
  const match = MATCH[s.match];
  const leftOut = s.match === "excluded";
  const commit = () => {
    const value = draft.trim();
    const next = value === "" ? null : Number(value);
    if (next !== null && (!Number.isInteger(next) || next <= 0)) return;
    if (next !== s.channelId) onChange({ channelId: next });
  };
  return (
    <tr className={leftOut ? "border-b text-muted-foreground last:border-0" : "border-b last:border-0"}>
      <td className="py-2 pr-2">
        <input
          type="checkbox"
          className="h-3.5 w-3.5 accent-[hsl(var(--primary))]"
          checked={!leftOut}
          onChange={() => onChange({ included: leftOut })}
          disabled={busy}
          aria-label={`Use ${s.code}`}
        />
      </td>
      <td className="max-w-[240px] py-2 pr-3">
        <div className="font-mono text-[11.5px]">{s.code}</div>
        <div className="truncate text-[11.5px] text-muted-foreground" title={s.name ?? undefined}>
          {s.name}
        </div>
      </td>
      <td className="py-2 pr-3 text-right font-mono tabular-nums">
        {s.areaKm2 === null ? "–" : formatNumber(s.areaKm2, 1)}
      </td>
      <td className="whitespace-nowrap py-2 pr-3 font-mono text-[11.5px] text-muted-foreground">
        {s.firstDate.slice(0, 7)} → {s.lastDate.slice(0, 7)}
      </td>
      <td className="whitespace-nowrap py-2 pr-3 text-[11.5px] text-muted-foreground" title={s.series ?? undefined}>
        {shortSeries(s.series)}
      </td>
      <td className="py-2 pr-3">
        <div className="flex items-center gap-1.5">
          <span className="text-[11.5px] text-muted-foreground">cha</span>
          <input
            value={draft}
            inputMode="numeric"
            onChange={(e) => setDraft(e.target.value)}
            onBlur={commit}
            onKeyDown={(e) => {
              if (e.key === "Enter") commit();
            }}
            disabled={busy || leftOut}
            className="h-7 w-[64px] rounded-md border border-input bg-background px-2 font-mono text-[12px] disabled:opacity-50"
            aria-label={`Channel of ${s.code}`}
          />
          {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin text-muted-foreground" /> : null}
          {s.match === "manual" && !busy ? (
            <button
              type="button"
              title="Back to the automatic pairing"
              onClick={() => onChange({ channelId: null })}
              className="text-muted-foreground hover:text-foreground"
            >
              <RotateCcw className="h-3.5 w-3.5" />
            </button>
          ) : null}
        </div>
      </td>
      <td className="py-2 pr-3">
        <select
          value={s.position}
          onChange={(e) => onChange({ position: e.target.value as ChannelPosition })}
          disabled={busy || leftOut || s.channelId === null}
          className="h-7 rounded-md border border-input bg-background px-1.5 text-[12px] disabled:opacity-50"
          aria-label={`Position of ${s.code} along its channel`}
        >
          {POSITIONS.map((p) => (
            <option key={p.value} value={p.value}>
              {p.label}
            </option>
          ))}
        </select>
      </td>
      <td className="py-2 pr-3 text-right font-mono tabular-nums">
        {s.distanceKm === null ? "–" : `${formatNumber(s.distanceKm, 2)} km`}
      </td>
      <td className="py-2 pr-3 text-right font-mono tabular-nums">
        {s.areaRatio === null ? "–" : formatNumber(s.areaRatio, 2)}
      </td>
      <td className="whitespace-nowrap py-2">
        <Badge variant={match.variant}>{match.label}</Badge>
      </td>
    </tr>
  );
}
