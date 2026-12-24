import { describe, expect, it } from "vitest";
import {
  executableRevision,
  groupOutputs,
  missingOutputs,
  periodProblem,
  printedCounts,
  runBlocker,
  runYears,
  withDraft,
  withRecommended,
} from "./runSetup";
import type { PrintObject, PrintOptions } from "./types";

function row(name: string, steps: Partial<Record<"daily" | "monthly" | "yearly" | "avann", boolean>> = {}): PrintObject {
  return { name, daily: false, monthly: false, yearly: false, avann: false, ...steps } as PrintObject;
}
const options = { csvout: false, cropYld: true, mgtout: true, hydcon: false, fdcout: false } as PrintOptions;

describe("the period", () => {
  it("counts calendar years and says what is wrong", () => {
    expect(runYears("1990-01-01", "2013-12-31")).toBe(24);
    expect(runYears("", "2013-12-31")).toBe(0);
    expect(periodProblem("1990-01-01", "2013-12-31", 3)).toBeNull();
    expect(periodProblem("", "2013-12-31", 3)).toMatch(/first and the last day/);
    expect(periodProblem("2013-01-01", "1990-12-31", 0)).toMatch(/ends before it starts/);
    expect(periodProblem("1990-01-01", "1992-12-31", 3)).toBe("3 warm-up years leave no year to print.");
    expect(periodProblem("1990-01-01", "1990-12-31", 1)).toBe("1 warm-up year leave no year to print.");
  });
});

describe("what stops a run", () => {
  it("names the period first, then the model options, then the program", () => {
    expect(runBlocker("bad period", ["bad option"], "")).toBe("bad period");
    expect(runBlocker(null, ["bad option"], "")).toBe("bad option");
    expect(runBlocker(null, [], "")).toBe("Choose a SWAT+ program first.");
    expect(runBlocker(null, [], "C:/SWAT/swatplus.exe")).toBeNull();
  });
});

describe("the outputs", () => {
  it("lists what SWAT+ Studio reads and the run would not print", () => {
    const rows = [row("channel_sd", { daily: true }), row("basin_wb", { avann: true }), row("hru_wb")];
    expect(missingOutputs(rows, { ...options, mgtout: false })).toEqual([
      "channel_sd monthly",
      "channel_sd avg. annual",
      "hru_wb avg. annual",
      "management operations log (mgtout)",
    ]);
  });

  it("ticks the recommended outputs, keeping only the basin's in batches", () => {
    const ticked = withRecommended([row("basin_wb"), row("hru_pw"), row("region_wb")]);
    expect(missingOutputs(ticked, options)).toEqual([]);
    expect(ticked.find((r) => r.name === "basin_wb")?.keep?.kept).toBe(true);
    expect(ticked.find((r) => r.name === "hru_pw")?.keep?.kept).toBe(false);
    expect(ticked.find((r) => r.name === "region_wb")).toEqual(row("region_wb"));
  });

  it("counts the objects printed at each step and groups them as the Editor does", () => {
    const rows = [row("basin_wb", { avann: true }), row("hru_wb", { avann: true, daily: true }), row("odd_one")];
    expect(printedCounts(rows).map((s) => s.count)).toEqual([1, 0, 0, 2]);
    expect(groupOutputs(rows).map((g) => g.label)).toEqual(["Basin", "HRUs", "Other"]);
  });

  it("lays a draft over the project's rows, leaving out rows the project lost", () => {
    const project = [row("basin_wb"), row("hru_wb")];
    const draft = [row("basin_wb", { avann: true }), row("gone")];
    expect(withDraft(project, draft)).toEqual([row("basin_wb", { avann: true }), row("hru_wb")]);
    expect(withDraft(project, undefined)).toBe(project);
  });
});

describe("the executable's revision", () => {
  it("reads it from the file name", () => {
    expect(executableRevision("C:\\SWAT\\rev61.0.2.61_64rel.exe")).toBe("61.0.2.61");
    expect(executableRevision("/opt/swatplus-61.0.1")).toBe("61.0.1");
    expect(executableRevision("C:/SWAT/swatplus.exe")).toBeNull();
  });
});
