import { useEffect, useState } from "react";
import { FileUp, FolderOpen, Loader2, Search } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  findObservedData,
  importObserved,
  importObservedDownloads,
  pickDownloadFolder,
  pickObservedFile,
} from "@/lib/client";
import type { ObservedSearch, ObservedStations } from "@/lib/types";

// "Import observed data" (Home): the user points at the folder of a Weather Extractor
// download (or a folder above it) by browsing, typing or pasting its path;
// the downloads found there are listed with a box for each flow dataset they
// hold (the ones the download selected come ticked, except daily maxima and
// minima), then the datasets the user keeps are imported. The dialog opens on
// the folder searched last for the project, else the project's own folder.

type Kept = Record<string, string[]>; // download path -> dataset keys

export default function FindObservedDialog({
  onClose,
  onImported,
}: {
  onClose: () => void;
  onImported: (next: ObservedStations) => void;
}) {
  const [search, setSearch] = useState<ObservedSearch | null>(null);
  // What the path box shows: the folder searched, or what the user is typing.
  const [folder, setFolder] = useState("");
  const [kept, setKept] = useState<Kept>({});
  const [busy, setBusy] = useState<"searching" | "browsing" | "importing" | null>("searching");
  const [searchError, setSearchError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const find = async (where?: string) => {
    setBusy("searching");
    setSearchError(null);
    setError(null);
    try {
      const found = await findObservedData(where);
      setSearch(found);
      setFolder(found.folder);
      setKept(
        Object.fromEntries(
          found.downloads.map((d) => [
            d.path,
            d.datasets.filter((ds) => ds.comparable).map((ds) => ds.key),
          ])
        )
      );
    } catch (err) {
      setSearchError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const browse = async () => {
    setBusy("browsing");
    setSearchError(null);
    let chosen: string | null = null;
    try {
      chosen = await pickDownloadFolder(folder.trim() || search?.folder);
    } catch (err) {
      setSearchError(err instanceof Error ? err.message : String(err));
    }
    setBusy(null);
    if (chosen) {
      setFolder(chosen);
      await find(chosen);
    }
  };

  useEffect(() => {
    void find();
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && busy !== "importing" && busy !== "browsing") onClose();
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
  // The path box differs from the folder last searched: Search applies it.
  const edited = search !== null && folder.trim() !== search.folder;
  const awayFromProject = search !== null && search.folder !== search.projectFolder;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-background/70 backdrop-blur-sm"
      onMouseDown={(e) => {
        if (busy === null && e.target === e.currentTarget) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="find-observed-title"
        className="w-[600px] max-w-[calc(100vw-32px)] rounded-xl border border-border/70 bg-card p-5 shadow-card"
      >
        <div id="find-observed-title" className="flex items-center gap-2 text-[15px] font-semibold">
          <Search className="h-4 w-4 text-primary" />
          Import observed data
        </div>
        <p className="mt-2 text-[12.5px] leading-relaxed text-muted-foreground">
          Choose the folder of a Weather Extractor download, or a folder above it: SWAT+ai looks
          in it and up to three levels below. Browse, or type or paste the path.
        </p>

        <form
          className="mt-3 flex items-center gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (folder.trim()) void find(folder);
          }}
        >
          <input
            type="text"
            value={folder}
            onChange={(e) => setFolder(e.target.value)}
            placeholder="C:\SWAT\my_project\weather_extractor\usgs_water_data"
            aria-label="Folder to search"
            spellCheck={false}
            disabled={busy === "importing"}
            className="h-9 min-w-0 flex-1 rounded-md border border-input bg-background px-2.5 font-mono text-[12px] outline-none focus:border-primary/50 focus:ring-2 focus:ring-primary/20"
          />
          <Button
            type="button"
            size="sm"
            variant="outline"
            className="h-9 shrink-0 gap-1.5"
            onClick={() => void browse()}
            disabled={busy !== null}
          >
            {busy === "browsing" ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <FolderOpen className="h-3.5 w-3.5" />
            )}
            Browse…
          </Button>
          <Button
            type="submit"
            size="sm"
            variant={edited ? "default" : "outline"}
            className="h-9 shrink-0 gap-1.5"
            disabled={busy !== null || !folder.trim()}
          >
            {busy === "searching" ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Search className="h-3.5 w-3.5" />
            )}
            Search
          </Button>
        </form>
        <div className="mt-1.5 flex min-h-[18px] flex-wrap items-center gap-x-3 text-[11.5px]">
          {searchError ? (
            <span className="text-destructive">{searchError}</span>
          ) : edited ? (
            <span className="text-muted-foreground">Press Search (or Enter) to look in this folder.</span>
          ) : null}
          {awayFromProject && search ? (
            <button
              type="button"
              onClick={() => void find(search.projectFolder)}
              disabled={busy !== null}
              className="text-muted-foreground underline-offset-2 hover:text-foreground hover:underline"
            >
              Search the project&apos;s observed folder instead
            </button>
          ) : null}
        </div>

        <div className="mt-3 max-h-[46vh] space-y-4 overflow-y-auto">
          {busy === "searching" ? (
            <div className="flex items-center gap-2 text-[12.5px] text-muted-foreground">
              <Loader2 className="h-3.5 w-3.5 animate-spin" /> Looking for downloads…
            </div>
          ) : downloads.length === 0 && search ? (
            <div className="rounded-lg border border-dashed px-3 py-4 text-[12.5px] leading-relaxed text-muted-foreground">
              No Weather Extractor download in this folder or the three levels below it. A
              USGS download folder holds{" "}
              <span className="font-mono text-[11.5px]">available_data.csv</span> and a{" "}
              <span className="font-mono text-[11.5px]">quantity</span> folder; an ANA HidroWeb
              one holds <span className="font-mono text-[11.5px]">hidroweb_index.csv</span> and a{" "}
              <span className="font-mono text-[11.5px]">daily</span> folder. Choose it with
              Browse…, or type or paste its path above.
            </div>
          ) : (
            downloads.map((d) => (
              <div key={d.path}>
                <div className="text-[12.5px] font-medium">{d.name}</div>
                <div className="truncate font-mono text-[11px] text-muted-foreground" title={d.path}>
                  {d.path}
                </div>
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
                            {ds.near != null && ds.near < ds.stations
                              ? `, ${ds.near} near the project's channels (the ones read)`
                              : ""}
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
          {downloads.length && busy !== "searching" ? (
            <p className="text-[11px] text-muted-foreground">
              Each station keeps one series: its daily mean first, then tide-filtered values,
              then continuous readings averaged by local day. Only the stations near the
              project&apos;s channels are read; they are then paired with the channels by their
              coordinates and drainage area, and their series are saved in the project, so the
              download folder can stay where it is.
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
