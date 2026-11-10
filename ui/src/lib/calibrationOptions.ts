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

export interface MethodValues {
  // parameter sets run in each calibration block
  runs: number;
  sampling: SamplingMethod;
  // Morris screening
  trajectories: number;
  delta: number;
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
