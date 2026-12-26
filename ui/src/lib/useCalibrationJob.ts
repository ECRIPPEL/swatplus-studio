// The cycle of a calibration on the Calibration screen, apart from its
// steps and blocks: the calibration and its job read again while a block
// runs, the setup kept as it changes, and the start, stop and reset of a
// block. The screen says what to run; this says how it is going.
import { useEffect, useRef, useState } from "react";
import {
  getCalibration,
  getCalibrationJob,
  resetCalibration,
  resetCalibrationBlock,
  startCalibrationBlock,
  stopCalibrationBlock,
} from "./client";
import { getCalibrationSetup, saveCalibrationSetup, type CalibrationSetup } from "./calibrationSetup";
import { getCalibrationOptions } from "./calibrationOptions";
import type { Block } from "./types";
import { dataOf, useEndpoint } from "./useEndpoint";

const MOCK = import.meta.env.VITE_USE_MOCK === "1";

/** Seconds between refreshes while a block runs; nothing is asked while none does or the tab is hidden. */
export const REFRESH_SECONDS = MOCK ? 3 : 30;

/** A counter that ticks every REFRESH_SECONDS while `active` and the page is visible. */
export function useRefresh(active: boolean): [number, Date | null] {
  const [tick, setTick] = useState(0);
  const [at, setAt] = useState<Date | null>(null);
  useEffect(() => {
    if (!active) return;
    const id = window.setInterval(() => {
      if (document.visibilityState === "visible") {
        setTick((t) => t + 1);
        setAt(new Date());
      }
    }, REFRESH_SECONDS * 1000);
    return () => window.clearInterval(id);
  }, [active]);
  return [tick, at];
}

/**
 * The calibration, its setup, the method options and the job, read again
 * every REFRESH_SECONDS while a block runs (and at once after a start).
 */
export function useCalibrationData() {
  const [running, setRunning] = useState(false);
  const [tick, refreshedAt] = useRefresh(running);
  // Bumped after a block is started, to read the calibration again at once.
  const [started, setStarted] = useState(0);
  // The tick reads the same calibration again: its last answer stays meanwhile.
  const state = useEndpoint(getCalibration, `${tick}|${started}`, { keepPrevious: true });
  const view = dataOf(state);
  const setupState = useEndpoint(getCalibrationSetup);
  const options = dataOf(useEndpoint(getCalibrationOptions));
  const job = dataOf(
    useEndpoint(getCalibrationJob, `${tick}|${started}`, { keepPrevious: true })
  );
  useEffect(() => {
    setRunning(Boolean(view?.blocks.some((b) => b.status === "running")));
  }, [view]);
  return {
    state,
    view,
    setupState,
    options,
    job,
    running,
    refreshedAt,
    refresh: () => setStarted((n) => n + 1),
  };
}

/** Keep the setup a moment after it changes (only a change from the one read or last kept). */
export function useSetupAutosave(setup: CalibrationSetup | null): void {
  // The setup as read or last saved: only a change from it is saved.
  const last = useRef<CalibrationSetup | null>(null);
  useEffect(() => {
    if (!setup) return;
    if (last.current === null) last.current = setup;
    if (setup === last.current) return;
    const id = window.setTimeout(() => {
      last.current = setup;
      void saveCalibrationSetup(setup).catch(() => undefined);
    }, 500);
    return () => window.clearTimeout(id);
  }, [setup]);
}

/**
 * Start, stop and reset the blocks of `blocks`; `onChanged` reads the
 * calibration again. A start keeps the setup first (an edit made a moment
 * ago counts).
 */
export function useBlockActions(
  setup: CalibrationSetup | null,
  blocks: Block[],
  onChanged: () => void
) {
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = async (index: number) => {
    setStarting(true);
    setError(null);
    try {
      if (setup) await saveCalibrationSetup(setup);
      await startCalibrationBlock(blocks[index].id);
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setStarting(false);
    }
  };
  const stop = async () => {
    setError(null);
    try {
      await stopCalibrationBlock();
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };
  const reset = async (index: number) => {
    setError(null);
    await resetCalibrationBlock(blocks[index].id);
    onChanged();
  };
  const resetAll = async () => {
    await resetCalibration();
    onChanged();
  };
  return { starting, error, run, stop, reset, resetAll };
}
