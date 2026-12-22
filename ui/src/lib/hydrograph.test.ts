import { describe, expect, it } from "vitest";
import { lastDays, pairedCount, toBand } from "./hydrograph";
import type { HydrographPoint } from "./types";

// 395 days from 2025-01-01, a constant simulated flow, no observed value
// from 2025-03-02 to 2025-03-31: the series the server sends (every day of
// the common window, null where a value is missing).
function withMarchGap(): HydrographPoint[] {
  const points: HydrographPoint[] = [];
  for (let i = 0; i < 395; i += 1) {
    const date = new Date(Date.UTC(2025, 0, 1 + i)).toISOString().slice(0, 10);
    const gap = date >= "2025-03-02" && date <= "2025-03-31";
    points.push({ date, observed: gap ? null : 1, simulated: 2 });
  }
  return points;
}

describe("lastDays", () => {
  it("cuts by calendar days, not by the number of pairs", () => {
    const shown = lastDays(withMarchGap(), 365);
    expect(shown[0].date).toBe("2025-01-31");
    expect(shown.at(-1)?.date).toBe("2026-01-30");
    expect(shown).toHaveLength(365);
    expect(pairedCount(shown)).toBe(335);
    // The gap stays in place, as nulls: the line breaks there.
    expect(shown.find((p) => p.date === "2025-03-15")?.observed).toBeNull();
  });

  it("counts February 29 in a leap year", () => {
    const points: HydrographPoint[] = ["2024-02-27", "2024-02-28", "2024-02-29", "2024-03-01"].map(
      (date) => ({ date, observed: 1, simulated: 1 })
    );
    expect(lastDays(points, 2).map((p) => p.date)).toEqual(["2024-02-29", "2024-03-01"]);
    expect(lastDays(points, 3).map((p) => p.date)).toEqual([
      "2024-02-28",
      "2024-02-29",
      "2024-03-01",
    ]);
  });

  it("keeps a series shorter than the cut whole, and an empty one empty", () => {
    const points = withMarchGap().slice(0, 10);
    expect(lastDays(points, 365)).toEqual(points);
    expect(lastDays([], 365)).toEqual([]);
  });

  it("ends at the window's last day even when it has no pair", () => {
    const points = withMarchGap();
    points[points.length - 1] = { ...points[points.length - 1], observed: null };
    const shown = lastDays(points, 365);
    expect(shown.at(-1)?.date).toBe("2026-01-30");
    expect(pairedCount(shown)).toBe(334);
  });
});

describe("toBand", () => {
  it("draws the band only where both limits exist", () => {
    expect(toBand({ date: "2025-01-01", observed: 1, simulated: 1, low: 0.5, high: 2 })).toEqual([
      0.5, 2,
    ]);
    expect(toBand({ date: "2025-01-01", observed: 1, simulated: 1, low: 0.5, high: null })).toBeNull();
    expect(toBand({ date: "2025-01-01", observed: 1, simulated: 1 })).toBeNull();
    expect(toBand({ date: "2025-01-01", observed: 1, simulated: 1, low: 0, high: 0 })).toEqual([0, 0]);
  });
});
