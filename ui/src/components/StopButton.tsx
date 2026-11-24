import { useEffect, useState } from "react";
import { Loader2, Square } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

// The red button that takes the place of Run while SWAT+ runs (a run, a
// sensitivity analysis, a calibration block, a validation). After a click it
// says "Stopping…" until the work ends and the screen shows Run again; if
// nothing has ended after a while (the stop request failed), it can be
// clicked again.

const RETRY_AFTER_MS = 15_000;

export default function StopButton({
  onStop,
  size,
  className,
}: {
  onStop: () => Promise<void> | void;
  size?: "sm" | "default";
  className?: string;
}) {
  const [stopping, setStopping] = useState(false);

  useEffect(() => {
    if (!stopping) return;
    const again = window.setTimeout(() => setStopping(false), RETRY_AFTER_MS);
    return () => window.clearTimeout(again);
  }, [stopping]);

  const stop = async () => {
    setStopping(true);
    try {
      await onStop();
    } catch {
      setStopping(false);
    }
  };

  return (
    <Button
      variant="destructive"
      size={size}
      className={cn("gap-1.5", className)}
      onClick={() => void stop()}
      disabled={stopping}
      title="Stop SWAT+: the runs going on are ended, the finished ones are kept"
    >
      {stopping ? (
        <Loader2 className="h-3.5 w-3.5 animate-spin" />
      ) : (
        <Square className="h-3 w-3 fill-current" />
      )}
      {stopping ? "Stopping…" : "Stop"}
    </Button>
  );
}
