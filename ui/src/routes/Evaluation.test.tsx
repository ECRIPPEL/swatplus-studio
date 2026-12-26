import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import * as client from "@/lib/client";
import type { EvaluationSource, GaugeFit, HydrographPoint } from "@/lib/types";
import EvaluationStreamflow from "./Evaluation";

vi.mock("@/lib/client", async (original) => ({
  ...(await original<typeof import("@/lib/client")>()),
  getObservedStations: vi.fn(),
  getEvaluationSources: vi.fn(),
  getGauges: vi.fn(),
  getHydrograph: vi.fn(),
}));
// The other cards of the screen fetch their own data: not under test here.
vi.mock("@/components/EtComparisonCard", () => ({ default: () => null }));
vi.mock("@/components/OutputPlotsCard", () => ({ default: () => null }));
vi.mock("@/components/LaiCurvesCard", () => ({ default: () => null }));
vi.mock("@/components/ObservedDataNotice", () => ({ default: () => null }));

// Answers the test releases one at a time, keyed by what was asked.
const pending = new Map<string, (value: unknown) => void>();
function deferred(key: string) {
  return new Promise<never>((resolve) => pending.set(key, resolve as (v: unknown) => void));
}
async function release(key: string, value: unknown) {
  const resolve = pending.get(key);
  if (!resolve) throw new Error(`nothing asked for ${key}; asked: ${[...pending.keys()].join(", ")}`);
  await act(async () => resolve(value));
}

function gauge(timestep: "daily" | "monthly", nse: number, extra: Partial<GaugeFit> = {}): GaugeFit {
  return {
    code: "G1", channel: "cha63", timestep, windowStart: "2020-01-01", windowEnd: "2020-12-31",
    nPairs: 366, nse, kge: 0.5, pbias: 1, r2: 0.6, note: null, ...extra,
  };  // prettier-ignore
}
const SOURCES: EvaluationSource[] = [
  { id: "last", label: "Last run (Run SWAT+)", accepted: null },
  { id: "calibrated-v1", label: "Calibrated model v1 (3 accepted runs)", accepted: 3 },
];
const points: HydrographPoint[] = [{ date: "2020-01-31", observed: 1, simulated: 1 }];

function open(url = "/evaluation") {
  render(
    <MemoryRouter initialEntries={[url]}>
      <EvaluationStreamflow />
    </MemoryRouter>
  );
}
// The NSE metric card (the first "NSE" on the screen; the gauge table has one too).
const nseCard = () => screen.queryAllByText("NSE")[0]?.parentElement ?? null;

describe("Streamflow at gauges", () => {
  beforeEach(() => {
    // The source chosen in one test is kept for the session: each test starts without it.
    window.sessionStorage.clear();
    pending.clear();
    window.localStorage.setItem("swatplus_studio_v1.section.gauges.open", "1");
    vi.mocked(client.getObservedStations).mockImplementation(() => new Promise(() => {}));
    vi.mocked(client.getEvaluationSources).mockImplementation(() => deferred("sources"));
    vi.mocked(client.getGauges).mockImplementation((source = "last") => deferred(`gauges:${source}`));
    vi.mocked(client.getHydrograph).mockImplementation((code, step, source) =>
      deferred(`hydro:${code}|${step}|${source}`)
    );
  });

  it("does not show the last run while a calibrated model in the link is confirmed", async () => {
    open("/evaluation?source=calibrated-v1");
    expect(pending.has("gauges:last")).toBe(false);
    await release("sources", SOURCES);
    expect(pending.has("gauges:calibrated-v1")).toBe(true);
    expect(pending.has("gauges:last")).toBe(false);
  });

  it("keeps the source chosen for the other Evaluation page, opened without the link", async () => {
    open();
    await release("sources", SOURCES);
    await userEvent.selectOptions(screen.getByLabelText("Results of"), "calibrated-v1");
    expect(window.sessionStorage.getItem("swatplus_studio_v1.evaluation.source")).toBe("calibrated-v1");
    pending.clear();
    open("/evaluation/balance");
    await release("sources", SOURCES);
    expect(pending.has("gauges:calibrated-v1")).toBe(true);
    expect(pending.has("gauges:last")).toBe(false);
  });

  it("never asks for a hydrograph without a gauge", async () => {
    open();
    await release("sources", SOURCES);
    await release("gauges:last", [
      gauge("monthly", 0.7, { channel: null, note: "channel id does not resolve in chandeg.con" }),
    ]);
    expect([...pending.keys()].some((k) => k.startsWith("hydro:"))).toBe(false);
    expect(screen.getAllByText(/No gauge could be scored/).length).toBeGreaterThan(0);
  });

  it("draws the simulated flow of a gauge with no observed value in the run's period", async () => {
    open();
    await release("sources", SOURCES);
    const note = "observed and simulated values do not overlap";
    await release("gauges:last", [
      gauge("monthly", 0.7, { windowStart: null, windowEnd: null, nPairs: 0, note }),
    ]);
    // No metric cards (the line stands in their place), but the simulated flow is drawn.
    expect(screen.getByText(/No gauge could be scored at the monthly step/)).toBeTruthy();
    await release("hydro:G1|monthly|last", [
      { date: "1980-01-31", observed: null, simulated: 3 },
      { date: "1980-02-29", observed: null, simulated: 4 },
    ]);
    expect(screen.getByText(/shown: 1980-01-31 to 1980-02-29$/)).toBeTruthy();
    expect(screen.getByText("Observed: no data found in this period for this channel")).toBeTruthy();
  });

  it("shows no number of the previous source under the new one", async () => {
    open();
    await release("sources", SOURCES);
    await release("gauges:last", [gauge("monthly", 0.71)]);
    await release("hydro:G1|monthly|last", points);
    expect(within(nseCard()!).getByText("0.710")).toBeTruthy();

    await userEvent.selectOptions(screen.getByLabelText("Results of"), "calibrated-v1");
    // The calibrated model's rows are not here yet: the last run's NSE is gone.
    expect(screen.queryByText("0.710")).toBeNull();
    await release("gauges:calibrated-v1", [gauge("monthly", 0.85, { pFactor: 0.9, rFactor: 1.1 })]);
    expect(within(nseCard()!).getByText("0.850")).toBeTruthy();
    expect(screen.getByText(/p-factor 0\.90 · r-factor 1\.10/)).toBeTruthy();
  });

  it("shows no monthly series under the daily step", async () => {
    open();
    await release("sources", SOURCES);
    await release("gauges:last", [gauge("monthly", 0.71), gauge("daily", 0.42)]);
    await release("hydro:G1|monthly|last", points);
    expect(screen.getByText(/shown: 2020-01-31 to 2020-01-31/)).toBeTruthy();

    await userEvent.click(screen.getByRole("button", { name: "Daily" }));
    expect(within(nseCard()!).getByText("0.420")).toBeTruthy();
    // The daily hydrograph has not arrived: the monthly one is not drawn as daily.
    expect(screen.queryByText(/shown: 2020-01-31/)).toBeNull();
    await release("hydro:G1|daily|last", [
      { date: "2020-12-30", observed: 2, simulated: 2 },
      { date: "2020-12-31", observed: null, simulated: 2 },
    ]);
    expect(screen.getByText(/shown: 2020-12-30 to 2020-12-31$/)).toBeTruthy();
  });
});
