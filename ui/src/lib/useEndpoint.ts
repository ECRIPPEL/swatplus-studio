// Loading state for one `@/lib/client` call.
//
// Components used to do `getX().then(setX)` and render a skeleton while
// the value was null. A rejected promise never set anything, so in real
// mode the endpoints that `swatplus-studio serve` answers with HTTP 501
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

export interface EndpointOptions {
  /**
   * Keep the last answer on screen while a new key loads. For a caller
   * whose key only says "fetch again" (a polling tick, a reload counter),
   * where the answers are of the same thing. Off by default: when the key
   * names what is shown (a gauge, a time step, a block), the old answer
   * would sit under the new name.
   */
  keepPrevious?: boolean;
}

const LOADING = { status: "loading" } as const;

export function useEndpoint<T>(
  fetcher: () => Promise<T>,
  key = "",
  options: EndpointOptions = {}
): EndpointState<T> {
  // Each answer is kept with the key it was fetched for.
  const [held, setHeld] = useState<{ key: string; state: EndpointState<T> }>({
    key,
    state: LOADING,
  });

  useEffect(() => {
    let cancelled = false;
    fetcher().then(
      (data) => {
        if (!cancelled) setHeld({ key, state: { status: "ready", data } });
      },
      (err: unknown) => {
        if (cancelled) return;
        if (err instanceof EndpointNotImplementedError) {
          setHeld({
            key,
            state: { status: "unavailable", message: err.message, detail: err.detail },
          });
        } else {
          setHeld({
            key,
            state: { status: "error", message: err instanceof Error ? err.message : String(err) },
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
    // An answer that arrives after the key changed is dropped.
  }, [key]);

  // From the first render with a new key, the answer held is another
  // key's: loading, unless the caller asked to keep it meanwhile.
  if (held.key !== key && !options.keepPrevious) return LOADING;
  return held.state;
}

/** The loaded value, or `null` while loading or after a failure. */
export function dataOf<T>(state: EndpointState<T>): T | null {
  return state.status === "ready" ? state.data : null;
}
