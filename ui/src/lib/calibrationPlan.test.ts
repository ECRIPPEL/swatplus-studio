import { describe, expect, it } from "vitest";
import calibrationData from "@/mock/calibration.json";
import {
  blockNumbers,
  closedReason,
  hoursLeft,
  lastScreening,
  methodOf,
  narrowedRange,
  plannedBlock,
  plannedRuns,
  withScreenedParameters,
} from "./calibrationPlan";
import type { Block, CalibrationStep, CalibrationView } from "./types";

// The Robit example's calibration (the mock's): six finished blocks, the last
// one (daily) with no accepted set.
const robit = (calibrationData as unknown as CalibrationView).blocks;
const waiting = (blocks: Block[], from: number): Block[] =>
  blocks.map((b, i) => (i >= from ? ({ ...b, status: "waiting", accepted: null } as Block) : b));

describe("which block opens", () => {
  it("opens a block when the one before has finished and accepted at least two sets", () => {
    const blocks = waiting(robit, 2);
    expect(closedReason(blocks, 0)).toBeNull();
    expect(closedReason(blocks, 2)).toBeNull(); // block 2 accepted 10 sets
    expect(closedReason(blocks, 3)).toBe("Opens when block 3 has finished.");
    const fewAccepted = blocks.map((b, i) => (i === 1 ? ({ ...b, accepted: 1 } as Block) : b));
    expect(closedReason(fewAccepted, 2)).toMatch(/fewer than two parameter sets/);
  });

  it("numbers the blocks of each scale", () => {
    expect(blockNumbers(robit)).toEqual({ annual: [1, 2], monthly: [3, 4], daily: [5, 6] });
    expect(lastScreening(robit, 3)).toBe(3);
    expect(lastScreening(robit, 0)).toBe(1);
  });
});

describe("the ranges a block tests", () => {
  it("starts a scale from the ranges the scale before narrowed", () => {
    expect(narrowedRange(robit, "monthly", "cn2")).toEqual({ min: -23.027, max: 8.629 });
    expect(narrowedRange(robit, "annual", "cn2")).toBeNull(); // the first scale
    expect(narrowedRange(waiting(robit, 1), "monthly", "cn2")).toBeNull(); // not finished
  });

  it("gives a calibration block the screening's parameters, with its own narrowed ranges", () => {
    const block = withScreenedParameters(robit, 1);
    expect(block.parameters.map((p) => p.key)).toEqual(robit[0].parameters.map((p) => p.key));
    expect(block.parameters.find((p) => p.key === "cn2")?.newMin).toBe(-23.027);
    expect(withScreenedParameters(robit, 0)).toBe(robit[0]); // a screening is left as it is
  });
});

describe("what a block runs", () => {
  it("counts the runs of a screening and a calibration", () => {
    expect(plannedRuns(robit[0])).toBe(15 * (14 + 1)); // trajectories x (parameters + 1)
    expect(plannedRuns(robit[1])).toBe(250);
  });

  it("estimates the hours left from the mean run time and the workers", () => {
    const step = { pending: 100, meanSeconds: 36 } as CalibrationStep;
    expect(hoursLeft(step, 4)).toBeCloseTo(0.25);
    expect(hoursLeft({ ...step, meanSeconds: null }, 4)).toBeNull();
    expect(hoursLeft({ ...step, pending: 0 }, 4)).toBeNull();
  });

  it("runs a waiting block with the method values of Settings, a finished one as it ran", () => {
    const options = {
      standard: false,
      defaults: null,
      values: {
        trajectories: 20, delta: 0.25, runs: 300,
        tolerances: { rc: 15, bfi: 15, et: 15 },
        fit: { monthly: { nse: 0.6, kge: 0.6 }, daily: { nse: 0.4, kge: 0.4 } },
      },
    } as never;  // prettier-ignore
    const method = methodOf(options);
    const blocks = waiting(robit, 2);
    const screening = plannedBlock(blocks[2], blocks, null, method);
    expect(screening.settings).toEqual({ trajectories: 20, delta: 0.25 });
    const calibration = plannedBlock(blocks[3], blocks, null, method);
    expect(calibration.settings).toMatchObject({ runs: 300, rcPct: 15, nseMin: 0.6, kgeMin: 0.6 });
    expect(plannedBlock(robit[1], robit, null, method)).toBe(robit[1]);
  });
});
