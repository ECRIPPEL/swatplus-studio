// Mock ET by landscape unit (VITE_USE_MOCK=1): the Robit example's 91
// channels, each with a floodplain and an upslope LSU (LSUID = channel * 10
// + 1 or 2, as QSWAT+ numbers them), a simulated run over 2001-2010 and an
// observed MODIS file over 2001-2012, all made up. The simulated ET peaks in
// August, after the main rains; each LSU has its own bias.

import networkData from "@/mock/network.json";
import type { EtComparison, EtImport, EtLsu, EtSeriesList } from "./types";

const SIM = { first: 2001, last: 2010 };
const OBS = { first: 2001, last: 2012 };

interface MockLsu {
  lsu: number;
  name: string;
  channel: number;
  subbasin: number | null;
  landscape: "floodplain" | "upslope";
  areaKm2: number;
  base: number; // mean monthly ET, mm
  bias: number; // (sim - obs) / obs
  observed: boolean;
}

function unit(text: string): number {
  let h = 2166136261;
  for (let i = 0; i < text.length; i++) h = Math.imul(h ^ text.charCodeAt(i), 16777619);
  return ((h >>> 0) % 100000) / 100000;
}

const round = (v: number) => Math.round(v * 100) / 100;

const LSUS: MockLsu[] = (networkData as { channels: { id: number; subbasin: number | null }[] }).channels.flatMap(
  (c) =>
    ([1, 2] as const).map((k) => {
      const lsu = c.id * 10 + k;
      const r = unit(`lsu${lsu}`);
      const floodplain = k === 1;
      return {
        lsu,
        name: `rtu${String(lsu).padStart(4, "0")}`,
        channel: c.id,
        subbasin: c.subbasin,
        landscape: floodplain ? "floodplain" : "upslope",
        areaKm2: round(floodplain ? 0.01 + 0.05 * r : 0.03 + 0.12 * unit(`area${lsu}`)),
        base: 62 + 20 * unit(`base${lsu}`) + (floodplain ? 8 : 0),
        bias: (floodplain ? 0.12 : -0.02) + 0.36 * (unit(`bias${lsu}`) - 0.5),
        observed: unit(`obs${lsu}`) > 0.06, // a few small LSUs the source saw too little of
      };
    })
);

function sim(l: MockLsu, year: number, month: number): number {
  const season = 1 + 0.5 * Math.cos((2 * Math.PI * (month - 8)) / 12);
  const wet = 0.9 + 0.2 * unit(`wet${year}`);
  return round(l.base * season * wet);
}

function obs(l: MockLsu, year: number, month: number): number {
  const season = 1 + 0.42 * Math.cos((2 * Math.PI * (month - 8.4)) / 12);
  const noise = 0.92 + 0.16 * unit(`n${l.lsu}-${year}-${month}`);
  return round(((l.base * season) / (1 + l.bias)) * noise);
}

function months(span: { first: number; last: number }): [number, number][] {
  const out: [number, number][] = [];
  for (let y = span.first; y <= span.last; y++) for (let m = 1; m <= 12; m++) out.push([y, m]);
  return out;
}

const iso = (y: number, m: number) => `${y}-${String(m).padStart(2, "0")}-01`;

export const MOCK_ET_IMPORT: EtImport = {
  file: "C:/Weather Extractor/robit/evapotranspiration/et_monthly_lsu.csv",
  source: "modis",
  valueColumn: "modis_et_mm",
  coverageColumn: "modis_valid_fraction",
  sources: ["modis", "openet"],
  lsus: LSUS.filter((l) => l.observed).length,
  projectLsus: LSUS.length,
  unmatched: [],
  unmatchedCount: 0,
  months: LSUS.filter((l) => l.observed).length * 12 * (OBS.last - OBS.first + 1),
  firstMonth: iso(OBS.first, 1),
  lastMonth: iso(OBS.last, 12),
  imported: "2026-11-16T15:00:00+00:00",
};

function mean(values: number[]): number | null {
  return values.length ? round(values.reduce((a, b) => a + b, 0) / values.length) : null;
}

export function mockEtComparison(observed: EtImport | null): EtComparison {
  const common = months({ first: Math.max(SIM.first, OBS.first), last: Math.min(SIM.last, OBS.last) });
  const rows: EtLsu[] = LSUS.map((l) => {
    const withObs = observed !== null && l.observed;
    const basis = withObs ? common : months(SIM);
    const s = basis.map(([y, m]) => sim(l, y, m));
    const o = withObs ? basis.map(([y, m]) => obs(l, y, m)) : null;
    const seasonal = (values: number[]) =>
      Array.from({ length: 12 }, (_, i) => mean(values.filter((_, j) => basis[j][1] === i + 1)));
    const meanSim = mean(s);
    const meanObs = o ? mean(o) : null;
    return {
      lsu: l.lsu,
      name: l.name,
      channel: l.channel,
      subbasin: l.subbasin,
      landscape: l.landscape,
      areaKm2: l.areaKm2,
      seasonalSim: seasonal(s),
      seasonalObs: o ? seasonal(o) : null,
      meanSim,
      meanObs,
      pairedMonths: o ? o.length : 0,
      bias: meanSim !== null && meanObs ? Math.round(((meanSim - meanObs) / meanObs) * 10000) / 10000 : null,
    };
  });
  rows.sort((a, b) => Number(a.meanObs === null) - Number(b.meanObs === null) || (b.areaKm2 ?? 0) - (a.areaKm2 ?? 0));
  const biases = rows.flatMap((r) => (r.bias === null ? [] : [Math.abs(r.bias)])).sort((a, b) => a - b);
  const mid = biases.length / 2;
  const median = biases.length
    ? biases.length % 2
      ? biases[Math.floor(mid)]
      : (biases[mid - 1] + biases[mid]) / 2
    : null;
  return {
    source: "lsunit_wb_mon",
    listedInFilesOut: true,
    simFirstMonth: iso(SIM.first, 1),
    simLastMonth: iso(SIM.last, 12),
    observed,
    commonFirstMonth: observed ? iso(common[0][0], common[0][1]) : null,
    commonLastMonth: observed ? iso(common[common.length - 1][0], common[common.length - 1][1]) : null,
    medianAbsBias: median === null ? null : Math.round(median * 10000) / 10000,
    lsus: rows,
  };
}

export function mockEtSeries(lsus: number[], observed: EtImport | null): EtSeriesList {
  const byId = new Map(LSUS.map((l) => [l.lsu, l]));
  return {
    series: lsus.flatMap((id) => {
      const l = byId.get(id);
      if (!l) return [];
      const all = months({ first: Math.min(SIM.first, OBS.first), last: Math.max(SIM.last, OBS.last) });
      return [
        {
          lsu: id,
          points: all.map(([y, m]) => ({
            date: iso(y, m),
            sim: y >= SIM.first && y <= SIM.last ? sim(l, y, m) : null,
            obs: observed && l.observed && y >= OBS.first && y <= OBS.last ? obs(l, y, m) : null,
          })),
        },
      ];
    }),
  };
}
