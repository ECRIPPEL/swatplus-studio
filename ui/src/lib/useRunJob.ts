// The cycle of a SWAT+ run on the Run screen, apart from its form: the
// status read when the screen opens, a poll every second while SWAT+ runs,
// and the start and stop calls. The screen gives what to run; this says how
// the run is going.
import { useEffect, useState } from "react";
import { getRunStatus, startRun, stopRun } from "./client";
import type { RunChoice, RunStatus } from "./types";

const POLL_MS = 1000;

export interface RunJob {
  status: RunStatus | null;
  /** SWAT+ is reading the project or running. */
  running: boolean;
  /** Why the last start or stop failed, or null. */
  error: string | null;
  start: (choice: RunChoice) => Promise<void>;
  stop: () => Promise<void>;
}

export function useRunJob(): RunJob {
  const [status, setStatus] = useState<RunStatus | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getRunStatus().then(setStatus, () => undefined);
  }, []);

  const running = status?.state === "running" || status?.state === "reading";
  useEffect(() => {
    if (!running) return;
    const id = window.setInterval(() => {
      getRunStatus().then(setStatus, () => undefined);
    }, POLL_MS);
    return () => window.clearInterval(id);
  }, [running]);

  const call = async (action: () => Promise<RunStatus>) => {
    setError(null);
    try {
      setStatus(await action());
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  return {
    status,
    running,
    error,
    start: (choice) => call(() => startRun(choice)),
    stop: () => call(stopRun),
  };
}
