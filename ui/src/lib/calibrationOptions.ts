// The advanced calibration options of the open project (Settings screen):
// GET / POST /api/calibration/options. `values` are the user's own, kept
// even while the standard method is on; `defaults` are the standard values,
// read by the server from the calibration code. The mock
// (VITE_USE_MOCK=1) keeps the options in memory.

export type SamplingMethod = "lhs" | "random";

// The share of the accepted sets' values kept as the next range, in percent.
export interface QuantileInterval {
  low: number;
  high: number;
}

// One interval per Morris class.
export interface Narrowing {
  highInteraction: QuantileInterval;
  high: QuantileInterval;
  low: QuantileInterval;
  notScreened: QuantileInterval;
}

// The largest accepted relative error of each water balance target, in percent.
export interface Tolerances {
  rc: number;
  bfi: number;
  et: number;
}

// The smallest accepted NSE and KGE at one scale.
export interface FitLimits {
  nse: number;
  kge: number;
}

export interface MethodValues {
  // parameter sets run in each calibration block
  runs: number;
  sampling: SamplingMethod;
  // Morris screening
  trajectories: number;
  delta: number;
  // when a run is accepted
  tolerances: Tolerances;
  fit: { monthly: FitLimits; daily: FitLimits };
  narrowing: Narrowing;
}

export interface CalibrationOptions {
  standard: boolean;
  values: MethodValues;
}

export interface CalibrationOptionsView extends CalibrationOptions {
  defaults: MethodValues;
}

const MOCK = import.meta.env.VITE_USE_MOCK === "1";
const PATH = "/api/calibration/options";

const MOCK_DEFAULTS: MethodValues = {
  runs: 250,
  sampling: "lhs",
  trajectories: 15,
  delta: 0.2,
  tolerances: { rc: 20, bfi: 20, et: 20 },
  fit: { monthly: { nse: 0.7, kge: 0.7 }, daily: { nse: 0.5, kge: 0.5 } },
  narrowing: {
    highInteraction: { low: 5, high: 95 },
    high: { low: 10, high: 90 },
    low: { low: 25, high: 75 },
    notScreened: { low: 5, high: 95 },
  },
};
let mockOptions: CalibrationOptions = { standard: true, values: MOCK_DEFAULTS };

async function answer(res: Response): Promise<CalibrationOptionsView> {
  if (!res.ok) {
    const detail = await res
      .json()
      .then((b: { detail?: unknown }) => (typeof b.detail === "string" ? b.detail : null))
      .catch(() => null);
    throw new Error(detail ?? `${PATH} failed: ${res.status} ${res.statusText}`);
  }
  return (await res.json()) as CalibrationOptionsView;
}

export async function getCalibrationOptions(): Promise<CalibrationOptionsView> {
  if (MOCK) return { ...mockOptions, defaults: MOCK_DEFAULTS };
  return answer(await fetch(PATH, { headers: { accept: "application/json" } }));
}

export async function saveCalibrationOptions(
  options: CalibrationOptions
): Promise<CalibrationOptionsView> {
  if (MOCK) {
    mockOptions = options;
    return { ...options, defaults: MOCK_DEFAULTS };
  }
  return answer(
    await fetch(PATH, {
      method: "POST",
      headers: { "content-type": "application/json", accept: "application/json" },
      body: JSON.stringify(options),
    })
  );
}
