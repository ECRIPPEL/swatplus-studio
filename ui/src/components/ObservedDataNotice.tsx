import { Link } from "react-router-dom";
import { ArrowRight, Database } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

// The observed data are imported once for the project, on Home; the
// Evaluation and Calibration screens use them. This line says what the
// project holds and leads to Home to import more or change the pairing.

/** Home's observed data card, the target of the links to it. */
export const OBSERVED_ON_HOME = "/#observed";

export default function ObservedDataNotice({
  paired,
  use,
  className,
}: {
  /** The project's stations kept and paired with a channel. */
  paired: number;
  /** What this screen does with the stations, e.g. "compared here with the simulated flow". */
  use: string;
  className?: string;
}) {
  const none = paired === 0;
  return (
    <div
      className={cn(
        "flex flex-wrap items-center gap-x-3 gap-y-2 rounded-lg border px-3 py-2 text-[12.5px]",
        none ? "border-dashed" : "bg-muted/30",
        className
      )}
    >
      <Database className="h-4 w-4 shrink-0 text-muted-foreground" />
      <span className={cn("min-w-0 flex-1", none && "text-muted-foreground")}>
        {none ? (
          <>No observed data in this project yet. They are imported on Home, then {use}.</>
        ) : (
          <>
            <span className="font-medium">
              {paired} observed station{paired === 1 ? "" : "s"}
            </span>{" "}
            paired with a channel, {use}. They are imported and paired on Home.
          </>
        )}
      </span>
      <Button asChild size="sm" variant={none ? "default" : "outline"} className="h-7 gap-1.5 text-[12px]">
        <Link to={OBSERVED_ON_HOME}>
          {none ? "Import observed data on Home" : "Import more or change on Home"}
          <ArrowRight className="h-3.5 w-3.5" />
        </Link>
      </Button>
    </div>
  );
}
