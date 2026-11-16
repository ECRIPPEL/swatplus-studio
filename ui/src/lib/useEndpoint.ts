// Loading state for one `@/lib/client` call.
//
// Components used to do `getX().then(setX)` and render a skeleton while
// the value was null. A rejected promise never set anything, so in real
// mode the endpoints that `swatplus-ai serve` answers with HTTP 501
// (`EndpointNotImplementedError`) left their skeletons spinning forever.
// This hook settles every call into one of four states, and the
// `EndpointPlaceholder` component renders the two failure states.

import { useEffect, useState } from "react";
import { EndpointNotImplementedError } from "./client";

export type EndpointState<T> =
  | { status: "loading" }
  | { status: "ready"; data: T }
  // The backend does not serve this endpoint (HTTP 501); `detail` is its
  // reason when it gave one, such as the output a run must print first.
  | { status: "unavailable"; message: string; detail: string | null }
  // Network failure, server error, or anything else.
  | { status: "error"; message: string };

export function useEndpoint<T>(fetcher: () => Promise<T>, key = ""): EndpointState<T> {
  const [state, setState] = useState<EndpointState<T>>({ status: "loading" });

  useEffect(() => {
    let cancelled = false;
    fetcher().then(
      (data) => {
        if (!cancelled) setState({ status: "ready", data });
      },
      (err: unknown) => {
        if (cancelled) return;
        if (err instanceof EndpointNotImplementedError) {
          setState({ status: "unavailable", message: err.message, detail: err.detail });
        } else {
          setState({
            status: "error",
            message: err instanceof Error ? err.message : String(err),
          });
        }
      }
    );
    return () => {
      cancelled = true;
    };
    // Fetch once on mount, like the `useEffect(..., [])` calls this hook
    // replaces, and again whenever `key` changes: a caller whose fetcher
    // closes over parameters (a gauge, a time step) encodes them in `key`.
    // The previous data stays on screen until the new response arrives.
  }, [key]);

  return state;
}

/** The loaded value, or `null` while loading or after a failure. */
export function dataOf<T>(state: EndpointState<T>): T | null {
  return state.status === "ready" ? state.data : null;
}
