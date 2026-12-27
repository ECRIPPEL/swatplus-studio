import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import * as client from "@/lib/client";
import type { ValidationJob, ValidationView } from "@/lib/types";
import Validation, { elapsed } from "./Validation";

vi.mock("@/lib/client", async (original) => ({
  ...(await original<typeof import("@/lib/client")>()),
  getValidation: vi.fn(),
  getValidationJob: vi.fn(),
}));

const JOB: ValidationJob = {
  state: "running",
  folder: "validation/v1",
  done: 0,
  total: 1,
  ok: 0,
  startedAt: new Date(Date.now() - 3 * 60000).toISOString(),
  message: null,
  source: null,
  model: "last",
  period: { start: "1996-01-01", end: "2013-12-31", warmupYears: 2 },
};

// The last run first, the calibrated model last: the screen's default
// (the last model listed) is not the model the job runs.
const VIEW: ValidationView = {
  setup: {
    models: [
      {
        id: "last",
        label: "Last run (Run SWAT+)",
        runs: 1,
        window: { start: "1992-01-01", end: "1995-12-31" },
        proposed: { start: "1994-01-01", end: "2013-12-31", warmupYears: 2 },
      },
      {
        id: "calibrated-v1",
        label: "Calibrated model v1 (7 accepted runs)",
        runs: 7,
        window: { start: "1992-01-01", end: "1993-12-31" },
        proposed: { start: "1992-01-01", end: "2013-12-31", warmupYears: 2 },
      },
    ],
    simulated: { start: "1992-01-01", end: "2013-12-31" },
    step: 0,
    outputs: [],
    options: { csvout: false, cropYld: false, mgtout: false, hydcon: false, fdcout: false },
    executable: "swatplus.exe",
  },
  job: JOB,
};

describe("Validation", () => {
  it("shows the model and period of a validation started earlier", async () => {
    vi.mocked(client.getValidation).mockResolvedValue(VIEW);
    vi.mocked(client.getValidationJob).mockResolvedValue(JOB);
    render(
      <MemoryRouter>
        <Validation />
      </MemoryRouter>
    );
    const select = (await screen.findByRole("combobox")) as HTMLSelectElement;
    expect(select.value).toBe("last");
    expect(screen.getByText("1996 – 2013")).toBeTruthy();
    expect(screen.getByText(/running for 3 min/)).toBeTruthy();
  });

  it("says how long a job has run", () => {
    const start = "2026-12-27T12:00:00Z";
    const at = (minutes: number) => Date.parse(start) + minutes * 60000;
    expect(elapsed(start, at(0.5))).toBe("less than a minute");
    expect(elapsed(start, at(12))).toBe("12 min");
    expect(elapsed(start, at(65))).toBe("1 h 05 min");
  });
});
