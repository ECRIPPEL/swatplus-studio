import { useEffect, useState } from "react";
import { FileUp, FolderOpen, Loader2, RefreshCw, Search } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  findObservedData,
  importObserved,
  importObservedDownloads,
  pickObservedFile,
  revealObservedFolder,
} from "@/lib/client";
import type { ObservedSearch, ObservedStations } from "@/lib/types";

// "Find observed data": the Weather Extractor downloads found in the
// project's swatplusai/observed/ folder, with a box for each flow dataset
// they hold (the ones the download selected come ticked, except daily
// maxima and minima), then the import of the datasets the user keeps.

type Kept = Record<string, string[]>; // download path -> dataset keys

export default function FindObservedDialog({
  onClose,
  onImported,
}: {
  onClose: () => void;
  onImported: (next: ObservedStations) => void;
}) {
  const [search, setSearch] = useState<ObservedSearch | null>(null);
  const [kept, setKept] = useState<Kept>({});
  const [busy, setBusy] = useState<"searching" | "importing" | null>("searching");
  const [error, setError] = useState<string | null>(null);

  const find = async () => {
    setBusy("searching");
    setError(null);
    try {
      const found = await findObservedData();
      setSearch(found);
      setKept(
        Object.fromEntries(
          found.downloads.map((d) => [
            d.path,
            d.datasets.filter((ds) => ds.comparable).map((ds) => ds.key),
          ])
        )
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  useEffect(() => {
    void find();
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && busy !== "importing") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [busy, onClose]);

  const toggle = (path: string, key: string) =>
    setKept((prev) => {
      const now = prev[path] ?? [];
      return { ...prev, [path]: now.includes(key) ? now.filter((k) => k !== key) : [...now, key] };
    });

  const run = async (action: () => Promise<ObservedStations | null>) => {
    setBusy("importing");
    setError(null);
    try {
      const next = await action();
      if (next) {
        onImported(next);
        onClose();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const choices = Object.entries(kept)
    .filter(([, keys]) => keys.length > 0)
    .map(([path, datasets]) => ({ path, datasets }));
  const downloads = search?.downloads ?? [];

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-background/70 backdrop-blur-sm"
      onMouseDown={(e) => {
        if (busy !== "importing" && e.target === e.currentTarget) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="find-observed-title"
        className="w-[560px] max-w-[calc(100vw-32px)] rounded-xl border border-border/70 bg-card p-5 shadow-card"
      >
        <div id="find-observed-title" className="flex items-center gap-2 text-[15px] font-semibold">
          <Search className="h-4 w-4 text-primary" />
          Find observed data
        </div>
        <p className="mt-2 text-[12.5px] text-muted-foreground">
          SWAT+ai reads the Weather Extractor downloads in the project&apos;s folder:
        </p>
        <div className="mt-1.5 flex items-center gap-2">
          <code className="min-w-0 flex-1 truncate rounded-md bg-muted px-2 py-1 font-mono text-[11.5px]" title={search?.folder}>
            {search?.folder ?? "…"}
          </code>
          <Button size="sm" variant="outline" className="h-7 gap-1.5 px-2 text-[12px]" onClick={() => void revealObservedFolder()} disabled={busy !== null}>
            <FolderOpen className="h-3.5 w-3.5" />
            Open folder
          </Button>
          <Button size="sm" variant="outline" className="h-7 gap-1.5 px-2 text-[12px]" onClick={() => void find()} disabled={busy !== null}>
            <RefreshCw className={busy === "searching" ? "h-3.5 w-3.5 animate-spin" : "h-3.5 w-3.5"} />
            Search again
          </Button>
        </div>

        <div className="mt-4 max-h-[50vh] space-y-4 overflow-y-auto">
          {busy === "searching" && !search ? (
            <div className="flex items-center gap-2 text-[12.5px] text-muted-foreground">
              <Loader2 className="h-3.5 w-3.5 animate-spin" /> Looking for downloads…
            </div>
          ) : downloads.length === 0 && search ? (
            <p className="rounded-lg border border-dashed px-3 py-4 text-[12.5px] text-muted-foreground">
              No download found. Copy the Weather Extractor download folder (the one with
              README.txt, available_data.csv and quantity/) into this folder, then search again.
            </p>
          ) : (
            downloads.map((d) => (
              <div key={d.path}>
                <div className="text-[12.5px] font-medium">{d.name}</div>
                <div className="text-[11.5px] text-muted-foreground">
                  {[d.accessed && `accessed ${d.accessed}`, d.period].filter(Boolean).join(" · ")}
                </div>
                <ul className="mt-2 space-y-1.5">
                  {d.datasets.map((ds) => (
                    <li key={ds.key}>
                      <label className="flex cursor-pointer items-start gap-2.5 text-[12.5px]">
                        <input
                          type="checkbox"
                          className="mt-0.5 h-3.5 w-3.5 accent-[hsl(var(--primary))]"
                          checked={(kept[d.path] ?? []).includes(ds.key)}
                          onChange={() => toggle(d.path, ds.key)}
                          disabled={busy !== null}
                        />
                        <span>
                          {ds.label}
                          <span className="text-muted-foreground">
                            {" "}
                            · {ds.stations} station{ds.stations === 1 ? "" : "s"}
                          </span>
                          {ds.comparable ? null : (
                            <span className="block text-[11px] text-muted-foreground">
                              Not a daily mean, so not comparable with the simulated daily flow.
                            </span>
                          )}
                        </span>
                      </label>
                    </li>
                  ))}
                </ul>
              </div>
            ))
          )}
          {downloads.length ? (
            <p className="text-[11px] text-muted-foreground">
              Each station keeps one series: its daily mean first, then tide-filtered values,
              then continuous readings averaged by local day. The stations are then paired with
              the channels by their coordinates and drainage area.
            </p>
          ) : null}
        </div>

        {error ? <p className="mt-3 text-[12px] text-destructive">{error}</p> : null}
        <div className="mt-4 flex items-center justify-between gap-2">
          <button
            type="button"
            onClick={() =>
              void run(async () => {
                const path = await pickObservedFile();
                return path ? importObserved(path) : null;
              })
            }
            disabled={busy !== null}
            className="flex items-center gap-1 text-[12px] text-muted-foreground underline-offset-2 hover:text-foreground hover:underline"
          >
            <FileUp className="h-3.5 w-3.5" />
            Import a flow CSV instead
          </button>
          <div className="flex gap-2">
            <Button variant="outline" size="sm" onClick={onClose} disabled={busy === "importing"}>
              Cancel
            </Button>
            <Button
              size="sm"
              className="gap-1.5"
              onClick={() => void run(() => importObservedDownloads(choices))}
              disabled={busy !== null || choices.length === 0}
            >
              {busy === "importing" ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}
              Import
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}
