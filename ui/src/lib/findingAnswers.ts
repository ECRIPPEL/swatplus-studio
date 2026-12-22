// The AI's answers on the Setup Check's findings ("Detail this error"),
// kept for the session outside the screen: leaving the tab or picking
// another finding no longer loses an answer, and one still arriving keeps
// arriving. An answer belongs to the open project (its `version`) and to
// the finding as it reads (id, title, evidence), so a finding that changes
// after a new check is asked again.
import { useSyncExternalStore } from "react";
import type { Finding } from "./types";

export interface FindingAnswer {
  text: string;
  state: "asking" | "done" | "failed";
  error: string | null;
}

type Stream = (onChunk: (chunk: string) => void, signal: AbortSignal) => Promise<void>;

const answers = new Map<string, FindingAnswer>();
const running = new Map<string, AbortController>();
const listeners = new Set<() => void>();

function emit(): void {
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

function set(key: string, answer: FindingAnswer): void {
  answers.set(key, answer);
  emit();
}

export function answerKey(version: number, finding: Finding): string {
  return JSON.stringify([version, finding.id, finding.title, finding.evidence]);
}

/** Ask (or ask again) about a finding; the answer streams into the store. */
export async function askAbout(key: string, stream: Stream): Promise<void> {
  running.get(key)?.abort();
  const abort = new AbortController();
  running.set(key, abort);
  set(key, { text: "", state: "asking", error: null });
  try {
    await stream((chunk) => {
      const current = answers.get(key);
      if (current && !abort.signal.aborted) set(key, { ...current, text: current.text + chunk });
    }, abort.signal);
    if (!abort.signal.aborted) set(key, { ...answers.get(key)!, state: "done" });
  } catch (err) {
    if (abort.signal.aborted) return;
    const error = err instanceof Error ? err.message : String(err);
    set(key, { ...answers.get(key)!, state: "failed", error });
  } finally {
    if (running.get(key) === abort) running.delete(key);
  }
}

/** Forget every answer and stop those arriving (another project opened, tests). */
export function forgetAnswers(): void {
  for (const abort of running.values()) abort.abort();
  running.clear();
  answers.clear();
  emit();
}

/** The answer kept for `key`, or undefined before the first question. */
export function useFindingAnswer(key: string): FindingAnswer | undefined {
  return useSyncExternalStore(subscribe, () => answers.get(key));
}
