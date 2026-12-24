import type { ReactNode } from "react";
import { AlertTriangle, Clock } from "lucide-react";
import type { EndpointState } from "@/lib/useEndpoint";
import { cn } from "@/lib/utils";

/**
 * What to show in place of data that is not loaded.
 *
 * - loading: the caller's skeleton.
 * - unavailable (HTTP 501): a calm note; with the server's reason (such as
 *   the print.prt output the run lacks) it shows that reason, otherwise
 *   "not available yet", because the backend does not serve this data.
 * - error: the failure message, so a stopped `swatplus-studio serve` or a
 *   broken project is visible instead of an endless skeleton.
 *
 * Render it only while `state.status !== "ready"`.
 */
export default function EndpointPlaceholder<T>({
  state,
  skeleton,
  label,
  className,
}: {
  state: EndpointState<T>;
  skeleton: ReactNode;
  /** What the data is, e.g. "Recent activity". */
  label: string;
  className?: string;
}) {
  if (state.status === "loading" || state.status === "ready") {
    return <>{skeleton}</>;
  }
  const unavailable = state.status === "unavailable";
  // "/api/lai needs ..." reads "It needs ..." on screen.
  const detail =
    state.status === "unavailable" && state.detail
      ? state.detail.replace(/^\/api\/[\w/.-]+ needs /, "It needs ")
      : null;
  const Icon = unavailable ? Clock : AlertTriangle;
  return (
    <div
      role="status"
      className={cn(
        "flex h-full min-h-[88px] w-full flex-col items-center justify-center gap-1.5 rounded-lg border border-dashed px-4 py-5 text-center",
        unavailable
          ? "border-border bg-muted/30 text-muted-foreground"
          : "border-destructive/40 bg-destructive/5 text-destructive",
        className
      )}
    >
      <Icon className="h-4 w-4" />
      <div className="text-[12.5px] font-medium">
        {unavailable
          ? `${label}: ${detail ? "not available" : "not available yet"}`
          : `${label}: could not load`}
      </div>
      <div className="max-w-[460px] text-[11px] leading-snug opacity-80">
        {unavailable
          ? (detail ?? "The local swatplus-studio server does not provide this data in this release.")
          : state.message}
      </div>
    </div>
  );
}
