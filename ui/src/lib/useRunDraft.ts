// The Run screen's choices, kept as they change (the project's settings,
// swatplus_studio_v1/app/settings/run_setup.json), apart from the form: a moment
// after each change, and once more on leaving the tab if a change was
// waiting. The first draft given is the screen as it was read, not kept.
import { useEffect, useRef } from "react";
import { saveRunDraft } from "./client";
import type { RunDraft } from "./types";

// How long the screen waits after a change before keeping it.
export const DRAFT_DELAY_MS = 400;

export type KeptDraft = RunDraft & { executable: string | null };

/** Keep `draft` (null while the screen is still loading) a moment after it changes. */
export function useRunDraft(draft: KeptDraft | null): void {
  const lastKept = useRef<string | null>(null);
  const pending = useRef<KeptDraft | null>(null);
  const text = draft === null ? null : JSON.stringify(draft);

  useEffect(() => {
    if (draft === null || text === null) return;
    if (lastKept.current === null) {
      lastKept.current = text; // the screen as it was read
      return;
    }
    if (text === lastKept.current) return;
    pending.current = draft;
    const timer = window.setTimeout(() => {
      pending.current = null;
      saveRunDraft(draft).then(
        () => {
          lastKept.current = text;
        },
        () => undefined // a half-typed date: kept once it is whole again
      );
    }, DRAFT_DELAY_MS);
    return () => window.clearTimeout(timer);
    // `text` stands for the draft's content: a new object with the same choices is no change.
  }, [text]);

  // A change made just before leaving the tab is kept too.
  useEffect(
    () => () => {
      if (pending.current) void saveRunDraft(pending.current).catch(() => undefined);
    },
    []
  );
}
