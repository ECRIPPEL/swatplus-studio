import { useState } from "react";
import { FileUp, Loader2, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { clearObservedEt, getObservedEt, importObservedEt, pickObservedFile } from "@/lib/client";
import { sourceLabel } from "@/lib/et";
import type { EtImport } from "@/lib/types";
import { dataOf, useEndpoint } from "@/lib/useEndpoint";
import { formatNumber } from "@/lib/utils";

// The observed ET of the open project, on Home: one CSV with the mean ET of
// every LSU polygon by month (the Weather Extractor's polygon download over
// the QSWAT+ LSU shapefile, MODIS or OpenET). The Evaluation screen compares
// it with the simulated ET; the Calibration screen can use it as a criterion.

const month = (iso: string) => iso.slice(0, 7);

export default function ObservedEtCard() {
  const state = useEndpoint(getObservedEt);
  const [record, setRecord] = useState<EtImport | null | undefined>(undefined);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const current = record === undefined ? dataOf(state) : record;

  const run = async (what: string, action: () => Promise<EtImport | null>) => {
    setBusy(what);
    setError(null);
    try {
      setRecord(await action());
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const importFile = () =>
    run("import", async () => {
      const path = await pickObservedFile();
      if (!path) return current ?? null;
      return importObservedEt(path);
    });

  return (
    <Card className="shadow-card">
      <CardHeader className="flex flex-row items-start justify-between gap-3 pb-2">
        <div className="min-w-0">
          <CardTitle className="text-[14px] font-semibold">Observed evapotranspiration (ET) by LSU</CardTitle>
          <div className="mt-0.5 text-[11.5px] text-muted-foreground">
            {current
              ? `${sourceLabel(current.source)} · ${current.lsus} of ${current.projectLsus} LSUs · ${month(current.firstMonth)} → ${month(current.lastMonth)} · ${formatNumber(current.months, 0)} LSU-months`
              : "Monthly ET by landscape unit, for the Evaluation screen and the calibration: a CSV with one row per LSU and month (lsu, date, modis_et_mm or openet_et_mm), such as the Weather Extractor's mean over the QSWAT+ LSU polygons. lsu is the shapefile's LSUID."}
          </div>
        </div>
        <div className="flex shrink-0 gap-2">
          {current ? (
            <Button
              size="sm"
              variant="outline"
              className="gap-1.5"
              disabled={busy !== null}
              onClick={() => run("clear", async () => (await clearObservedEt(), null))}
              title="Remove the observed ET from the project"
            >
              {busy === "clear" ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Trash2 className="h-3.5 w-3.5" />}
              Remove
            </Button>
          ) : null}
          <Button
            size="sm"
            variant={current ? "outline" : "default"}
            className="gap-1.5"
            disabled={busy !== null}
            onClick={importFile}
          >
            {busy === "import" ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <FileUp className="h-3.5 w-3.5" />}
            {current ? "Replace" : "Import ET file"}
          </Button>
        </div>
      </CardHeader>
      {current || error ? (
        <CardContent className="space-y-2 pt-0 text-[12px]">
          {current ? (
            <>
              <div className="truncate text-muted-foreground" title={current.file}>
                {current.file}
              </div>
              {current.sources.length > 1 ? (
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-muted-foreground">Dataset kept</span>
                  {current.sources.map((s) => (
                    <Button
                      key={s}
                      size="sm"
                      variant={s === current.source ? "default" : "outline"}
                      className="h-7 px-2 text-[11.5px]"
                      disabled={busy !== null || s === current.source}
                      onClick={() => run(s, () => importObservedEt(current.file, s))}
                    >
                      {busy === s ? <Loader2 className="mr-1 h-3 w-3 animate-spin" /> : null}
                      {sourceLabel(s)}
                    </Button>
                  ))}
                </div>
              ) : null}
              {current.unmatchedCount ? (
                <div className="text-amber-700 dark:text-amber-300">
                  {current.unmatchedCount} LSU{current.unmatchedCount === 1 ? "" : "s"} of the file{" "}
                  {current.unmatchedCount === 1 ? "is" : "are"} not in this project (
                  {current.unmatched.slice(0, 6).join(", ")}
                  {current.unmatchedCount > 6 ? ", …" : ""}) and {current.unmatchedCount === 1 ? "was" : "were"} left
                  out: check that the file comes from this project's LSU shapefile.
                </div>
              ) : null}
            </>
          ) : null}
          {error ? <div className="text-destructive">{error}</div> : null}
        </CardContent>
      ) : null}
    </Card>
  );
}
