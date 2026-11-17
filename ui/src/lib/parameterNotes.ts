// Plain words for the parameters of cal_parms.cal: what each object type
// is, and a short description of the parameters used most in water
// balance and streamflow calibrations. A parameter without a note shows
// its name, object type, legal range and units only.

export const OBJECT_LABEL: Record<string, string> = {
  hru: "HRU",
  sol: "soil layers",
  aqu: "aquifers",
  bsn: "basin",
  rte: "channels",
  hlt: "HRUs (lte)",
  res: "reservoirs",
  swq: "channel water quality",
  pst: "pesticides",
  gwf: "gwflow",
  gwf_riv: "gwflow",
  gwf_sgl: "gwflow",
  plt: "plants",
  rdt: "reservoir release",
};

export const objectLabel = (objType: string) => OBJECT_LABEL[objType] ?? objType;

/** A range limit without trailing zeros: 0.001, 5, 1,000,000. */
export const compact = (value: number) =>
  new Intl.NumberFormat("en-US", { maximumFractionDigits: 6 }).format(value);

export const PARAMETER_NOTE: Record<string, string> = {
  // HRU
  cn2: "Curve number for moisture condition II",
  cn3_swf: "Soil water factor of the curve number for moisture condition III",
  usle_p: "USLE support practice factor",
  ovn: "Manning's n of overland flow",
  slope: "Average slope steepness",
  slope_len: "Average slope length",
  lat_ttime: "Lateral flow travel time",
  lat_len: "Slope length of lateral subsurface flow",
  latq_co: "Lateral flow coefficient",
  canmx: "Maximum canopy storage",
  esco: "Soil evaporation compensation factor",
  epco: "Plant uptake compensation factor",
  biomix: "Biological mixing efficiency",
  perco: "Percolation coefficient",
  petco: "Potential evapotranspiration coefficient",
  snofall_tmp: "Snowfall temperature",
  snomelt_tmp: "Snow melt base temperature",
  snomelt_max: "Melt factor for snow on June 21",
  snomelt_min: "Melt factor for snow on December 21",
  snomelt_lag: "Snow pack temperature lag factor",
  tile_dep: "Depth of the tile drains",
  tile_lag: "Tile drain lag time",
  lai_pot: "Maximum potential leaf area index",
  harv_idx: "Harvest index",
  // soil layers
  z: "Depth of the soil layer",
  bd: "Moist bulk density",
  awc: "Available water capacity of the soil layer",
  k: "Saturated hydraulic conductivity",
  cbn: "Organic carbon content",
  clay: "Clay content",
  silt: "Silt content",
  sand: "Sand content",
  rock: "Rock fragment content",
  alb: "Moist soil albedo",
  usle_k: "USLE soil erodibility factor",
  crk: "Crack volume potential of the soil",
  // aquifers
  alpha: "Baseflow recession constant",
  bf_max: "Baseflow rate when the whole aquifer contributes",
  deep_seep: "Share of the recharge that seeps to the deep aquifer",
  sp_yld: "Specific yield of the aquifer",
  flo_min: "Water table threshold for return flow",
  revap_co: "Revap coefficient (water moving up from the aquifer)",
  revap_min: "Water table threshold for revap",
  dep_wt_init: "Initial depth to the water table",
  // basin
  surlag: "Surface runoff lag coefficient",
  plaps: "Precipitation lapse rate",
  tlaps: "Temperature lapse rate",
  ffcb: "Initial soil water as a share of field capacity",
  nperco: "Nitrate percolation coefficient",
  pperco: "Phosphorus percolation coefficient",
  phoskd: "Phosphorus soil partitioning coefficient",
  rsdco: "Residue decomposition coefficient",
  cdn: "Denitrification exponential rate coefficient",
  sdnco: "Denitrification threshold water content",
  // channels
  chn: "Manning's n of the channel",
  chk: "Hydraulic conductivity of the channel bed",
  chw: "Channel width",
  chd: "Channel depth",
  chs: "Channel slope",
  chl: "Channel length",
  cherod: "Channel erodibility factor",
  cov: "Channel cover factor",
  d50: "Median particle size of the bed material",
};

export const CHANGE_LABEL: Record<string, string> = {
  absval: "replace by a value",
  pctchg: "change by a percentage",
  abschg: "add a value",
};

/**
 * The hover note of a range box: the limits of cal_parms.cal (abs_min,
 * abs_max). SWAT+ keeps every changed value inside them (chg_par.f90), so
 * with pctchg or abschg they bound each object's changed value.
 */
export function legalRangeNote(p: {
  name: string;
  change: string;
  absMin: number | null;
  absMax: number | null;
  units: string | null;
}): string {
  if (p.absMin === null || p.absMax === null) return `cal_parms.cal gives no limits for ${p.name}.`;
  const units = p.units && !["null", "none"].includes(p.units.toLowerCase()) ? ` ${p.units}` : "";
  const limits = `${p.name} in cal_parms.cal: ${compact(p.absMin)} to ${compact(p.absMax)}${units}.`;
  if (p.change === "absval") return `${limits} The range sets the value itself, so keep it inside these limits.`;
  const how = p.change === "pctchg" ? "a percent change of" : "added to";
  return `${limits} This range is ${how} each object's own value; SWAT+ keeps the changed value inside these limits.`;
}
