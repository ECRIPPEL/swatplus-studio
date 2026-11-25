import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, Loader2, RotateCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { getCalibrationFinal, postprocessCalibration } from "@/lib/client";
import type { CalibrationFinal } from "@/lib/types";
import { formatNumber } from "@/lib/utils";

// After the calibration's last block: the post-processing's final ranges (the
// range of the last block's accepted sets beside the one each parameter
// started from) and the calibrated model the Evaluation shows.

function value(n: number): string {
  return formatNumber(n, Math.abs(n) >= 10 ? 2 : 4);
}

export default function CalibrationFinalCard({
  finishedAt,
  disabled,
}: {
  // changes when the last block finishes again, to read the post-processing anew
  finishedAt: string;
  disabled: boolean;
}) {
  const [final, setFinal] = useState<CalibrationFinal | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getCalibrationFinal().then(setFinal, (err: unknown) =>
      setError(err instanceof Error ? err.message : String(err))
    );
  }, [finishedAt]);

  const again = async () => {
    setBusy(true);
    setError(null);
    try {
      setFinal(await postprocessCalibration());
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const model = final?.model ?? null;
  return (
    <Card result className="shadow-card">
      <CardHeader className="space-y-1.5 pb-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <CardTitle className="text-[15px] font-semibold">Calibrated model</CardTitle>
          <div className="flex items-center gap-2">
            <Button size="sm" variant="outline" className="h-8 gap-1.5" onClick={() => void again()} disabled={busy || disabled}>
              {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RotateCw className="h-3.5 w-3.5" />}
              Post-process again
            </Button>
            {model ? (
              <Button asChild size="sm" className="h-8 gap-1.5">
                <Link to={`/evaluation/streamflow?source=${encodeURIComponent(model.id)}`}>
                  Go to Evaluation
                  <ArrowRight className="h-3.5 w-3.5" />
                </Link>
              </Button>
            ) : null}
          </div>
        </div>
        <div className="text-[12.5px] text-muted-foreground">
          {model
            ? `${model.label}: the Evaluation shows the mean of the last block's accepted sets, with their 95 % band at the gauges.`
            : busy
              ? "Post-processing…"
              : "The calibration ended; post-process it to give the Evaluation its calibrated model."}
        </div>
        {error ? <p className="text-[12px] text-destructive">{error}</p> : null}
      </CardHeader>
      {final && final.ranges.length ? (
        <CardContent className="pt-0">
          <table className="w-full text-[12.5px]">
            <thead>
              <tr className="border-b text-left text-[10.5px] uppercase tracking-[0.1em] text-muted-foreground">
                <th className="py-2 pr-3 font-medium">Parameter</th>
                <th className="py-2 pr-3 font-medium">Change</th>
                <th className="py-2 pr-3 text-right font-medium">Initial min</th>
                <th className="py-2 pr-3 text-right font-medium">Initial max</th>
                <th className="py-2 pr-3 text-right font-medium">Final min</th>
                <th className="py-2 text-right font-medium">Final max</th>
              </tr>
            </thead>
            <tbody>
              {final.ranges.map((r) => (
                <tr key={r.parameter} className="border-b last:border-0">
                  <td className="py-1.5 pr-3 font-mono text-[12px]">{r.parameter}</td>
                  <td className="py-1.5 pr-3 font-mono text-[11.5px] text-muted-foreground">{r.change}</td>
                  <td className="py-1.5 pr-3 text-right font-mono tabular-nums text-muted-foreground">{value(r.initialMin)}</td>
                  <td className="py-1.5 pr-3 text-right font-mono tabular-nums text-muted-foreground">{value(r.initialMax)}</td>
                  <td className="py-1.5 pr-3 text-right font-mono tabular-nums">{value(r.finalMin)}</td>
                  <td className="py-1.5 text-right font-mono tabular-nums">{value(r.finalMax)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="mt-2 text-[11.5px] text-muted-foreground">
            Final: the lowest and the highest value among the accepted sets of the last block. Kept
            in the calibration folder as final_ranges.csv.
          </p>
        </CardContent>
      ) : null}
    </Card>
  );
}
