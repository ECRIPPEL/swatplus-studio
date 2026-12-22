// The plan of a calibration, apart from the screen: which block opens next
// and why one cannot, the parameters and ranges a waiting block will test
// (the setup's, narrowed by the scale before), the method values it runs
// with, and how many runs and hours it takes. Pure functions
// (calibrationPlan.test.ts); routes/Calibration.tsx draws them.
import { scaleRows, SCALES, type CalibrationSetup } from "./calibrationSetup";
import type { CalibrationOptionsView, MethodValues } from "./calibrationOptions";
import type {
  Block,
  BlockParameter,
  CalibrationBlock,
  CalibrationScale,
  CalibrationStep,
} from "./types";

export function hoursLeft(step: CalibrationStep, workers: number): number | null {
  if (step.meanSeconds === null || step.pending === 0) return null;
  return (Math.ceil(step.pending / workers) * step.meanSeconds) / 3600;
}

export function plannedRuns(block: Block): number {
  if (block.kind === "calibration") return block.settings.runs;
  const active = block.parameters.filter((p) => p.active).length;
  return block.settings.trajectories * (active + 1);
}

/** The method values a waiting block will run with: the standard ones, or the user's (Settings). */
export function methodOf(options: CalibrationOptionsView | null): MethodValues | null {
  if (!options) return null;
  return options.standard ? options.defaults : options.values;
}

/** Why block `index` cannot open yet, or null when it is open (it ran, or it can run now). */
export function closedReason(blocks: Block[], index: number): string | null {
  const block = blocks[index];
  if (block.status !== "waiting" || index === 0) return null;
  const before = blocks[index - 1];
  if (before.status !== "finished") return `Opens when block ${index} has finished.`;
  if (before.kind === "calibration" && (before.accepted ?? 0) < 2) {
    return `Block ${index} accepted fewer than two parameter sets, so the next scale has no ranges to start from.`;
  }
  return null;
}

/** Block numbers (1-based) of each scale: [sensitivity analysis, calibration]. */
export function blockNumbers(blocks: Block[]): Record<CalibrationScale, [number, number]> {
  const find = (scale: CalibrationScale, kind: Block["kind"]) =>
    blocks.findIndex((b) => b.scale === scale && b.kind === kind) + 1;
  return {
    annual: [find("annual", "sensitivity"), find("annual", "calibration")],
    monthly: [find("monthly", "sensitivity"), find("monthly", "calibration")],
    daily: [find("daily", "sensitivity"), find("daily", "calibration")],
  };
}

/** The calibration block of the scale before `scale`, whose accepted sets narrow its ranges. */
export function narrowingBlock(blocks: Block[], scale: CalibrationScale): CalibrationBlock | null {
  const index = SCALES.indexOf(scale);
  if (index === 0) return null;
  const before = SCALES[index - 1];
  return (
    blocks.find((b): b is CalibrationBlock => b.kind === "calibration" && b.scale === before) ?? null
  );
}

export function narrowedRange(blocks: Block[], scale: CalibrationScale, key: string): { min: number; max: number } | null {
  const block = narrowingBlock(blocks, scale);
  if (!block || block.status !== "finished") return null;
  const p = block.parameters.find((q) => q.key === key);
  return p && p.newMin !== null && p.newMax !== null ? { min: p.newMin, max: p.newMax } : null;
}

/** The parameters a waiting block will test, from the setup. */
export function plannedParameters(setup: CalibrationSetup, scale: CalibrationScale, blocks: Block[]): BlockParameter[] {
  return scaleRows(setup, scale)
    .filter((r) => r.parameter.active)
    .map(({ parameter: p, from }) => {
      const range = from ? narrowedRange(blocks, scale, p.key) : null;
      return {
        key: p.key,
        name: p.name,
        change: p.change,
        min: range?.min ?? p.min,
        max: range?.max ?? p.max,
        active: true,
        rangeFrom: from ? "previous" : "initial",
        muStar: null,
        sigma: null,
        group: null,
        newMin: null,
        newMax: null,
      };
    });
}

/** A waiting block as it will run: the setup's parameters and the method values of Settings. */
export function plannedBlock(block: Block, blocks: Block[], setup: CalibrationSetup | null, method: MethodValues | null): Block {
  if (block.status !== "waiting") return block;
  const parameters = setup ? plannedParameters(setup, block.scale, blocks) : block.parameters;
  if (block.kind === "sensitivity") {
    const settings = method ? { trajectories: method.trajectories, delta: method.delta } : block.settings;
    return { ...block, parameters, settings };
  }
  const fit = block.scale === "annual" || !method ? null : method.fit[block.scale];
  const settings = method
    ? {
        runs: method.runs,
        rcPct: method.tolerances.rc,
        bfiPct: method.tolerances.bfi,
        etPct: method.tolerances.et,
        nseMin: fit?.nse ?? null,
        kgeMin: fit?.kge ?? null,
      }
    : block.settings;
  return { ...block, parameters, settings };
}

/**
 * A calibration block uses the parameters and ranges of the sensitivity block
 * before it (same scale); only its narrowed ranges are its own. Once the
 * screening ran, a parameter it left out (Morris auto-drop) is off here.
 */
export function withScreenedParameters(blocks: Block[], index: number): Block {
  const block = blocks[index];
  const screen = blocks[index - 1];
  if (block.kind !== "calibration" || !screen || screen.kind !== "sensitivity") return block;
  const own = new Map(block.parameters.map((p) => [p.key, p]));
  const parameters = screen.parameters.map((p) => ({
    ...p,
    active: p.active && (screen.status === "waiting" || own.has(p.key)),
    muStar: null,
    sigma: null,
    group: null,
    newMin: own.get(p.key)?.newMin ?? null,
    newMax: own.get(p.key)?.newMax ?? null,
  }));
  return { ...block, parameters };
}

/** Block number (1-based) of the last sensitivity analysis up to `index`, or null. */
export function lastScreening(blocks: Block[], index: number): number | null {
  for (let i = index; i >= 0; i--) if (blocks[i].kind === "sensitivity") return i + 1;
  return null;
}
