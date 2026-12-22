// What Streamflow at gauges draws from `GET /api/hydrograph`. The server
// sends every day (or month end) of the gauge's common window, null where
// a value is missing, and computes the metrics itself over the pairs: the
// screen only chooses the dates it shows.
import type { HydrographPoint } from "./types";

const DAY_MS = 86_400_000;

/** A `YYYY-MM-DD` date as the UTC midnight it names (no time zone shift). */
function utcDay(iso: string): number {
  const [year, month, day] = iso.slice(0, 10).split("-").map(Number);
  return Date.UTC(year, month - 1, day);
}

/**
 * The points of the last `days` calendar days of the series, ending at its
 * last date: a cut by date, so a gap counts its days and stays in place.
 */
export function lastDays(points: HydrographPoint[], days: number): HydrographPoint[] {
  const last = points.at(-1);
  if (!last) return points;
  const first = utcDay(last.date) - (days - 1) * DAY_MS;
  return points.filter((p) => utcDay(p.date) >= first);
}

/** The points with both the observed and the simulated value. */
export function pairedCount(points: HydrographPoint[]): number {
  return points.filter((p) => p.observed !== null && p.simulated !== null).length;
}

/** A calibrated model's band at a point, as the chart's range: both limits, or none. */
export function toBand(point: HydrographPoint): [number, number] | null {
  return point.low != null && point.high != null ? [point.low, point.high] : null;
}
