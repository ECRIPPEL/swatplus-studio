import { useSearchParams } from "react-router-dom";
import { getEvaluationSources } from "@/lib/client";
import type { EvaluationSource } from "@/lib/types";
import { dataOf, useEndpoint, type EndpointState } from "@/lib/useEndpoint";

// Whose results the Evaluation shows, the same on both of its pages: the
// last Run SWAT+, a calibrated model or a validated one. The link holds it
// (?source=calibrated-v1); the sidebar's links do not, so the choice is also
// kept for this browser session and read back when the link has none.

const KEY = "swatplus_studio_v1.evaluation.source";

function stored(): string | null {
  try {
    return window.sessionStorage.getItem(KEY);
  } catch {
    return null;
  }
}

function store(id: string): void {
  try {
    window.sessionStorage.setItem(KEY, id);
  } catch {
    // The choice then lasts only while the link holds it.
  }
}

/** Keep ``id`` as the Evaluation's source, for a link that opens it (Validation's "Open Evaluation"). */
export function keepEvaluationSource(id: string): void {
  store(id);
}

export interface EvaluationSourceChoice {
  sources: EvaluationSource[] | null;
  sourcesState: EndpointState<EvaluationSource[]>;
  /** The source shown; null while a model named in the link waits for the list. */
  source: string | null;
  /** What the link or the session asks for (shown in the selector meanwhile). */
  wanted: string;
  choose: (id: string) => void;
}

export function useEvaluationSource(): EvaluationSourceChoice {
  const sourcesState = useEndpoint(getEvaluationSources);
  const sources = dataOf(sourcesState);
  const [params, setParams] = useSearchParams();
  const wanted = params.get("source") ?? stored() ?? "last";
  // A model asked for waits for the list (the last run does not); one the
  // list does not have, or a list that failed, means the last run.
  const source: string | null =
    wanted === "last"
      ? "last"
      : sourcesState.status === "loading"
        ? null
        : sources?.some((s) => s.id === wanted)
          ? wanted
          : "last";
  const choose = (id: string) => {
    store(id);
    setParams(id === "last" ? {} : { source: id }, { replace: true });
  };
  return { sources, sourcesState, source, wanted, choose };
}
