import { useId, type ReactNode } from "react";
import type { CarbonBalance, NitrogenBalance, PhosphorusBalance, WaterBalance } from "@/lib/types";

// Schematic cycles in the manner of the SWAT documentation figures: plants,
// the soil profile, the aquifers and the stream, each process an arrow with
// its average annual value in a box. Hovering a box names the SWAT+ output
// column the value comes from. Drawn here; no figure is copied.

const SOIL_TEXT = "#1f2937";
const POOL = "#7c2d12";

function fmt(value: number | null, unit: string): string {
  if (value === null || Number.isNaN(value)) return "–";
  const abs = Math.abs(value);
  const digits = abs >= 100 ? 0 : abs >= 10 ? 1 : 2;
  const text = value.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  return unit ? `${text} ${unit}` : text;
}

/** The sum of the terms the run wrote; null when it wrote none of them. */
function add(...values: (number | null)[]): number | null {
  const known = values.filter((v): v is number => v !== null);
  return known.length ? known.reduce((a, b) => a + b, 0) : null;
}

/** "DOC x · DIC y" when this SWAT+ version splits the dissolved carbon (61), else nothing. */
function docDic(doc: number | null, dic: number | null): string | undefined {
  return doc === null && dic === null ? undefined : `DOC ${fmt(doc, "")} · DIC ${fmt(dic, "")}`;
}

function ValueBox({
  x,
  y,
  label,
  value,
  unit,
  variable,
  sub,
}: {
  x: number;
  y: number;
  label: string;
  value: number | null;
  unit: string;
  variable: string;
  sub?: string;
}) {
  const text = fmt(value, unit);
  const width = Math.max(label.length * 5.9, text.length * 7.6, (sub?.length ?? 0) * 5.3) + 18;
  const height = sub ? 47 : 35;
  return (
    <g transform={`translate(${x - width / 2},${y - height / 2})`}>
      <title>{variable}</title>
      <rect width={width} height={height} rx={6} fill="#ffffff" fillOpacity={0.96} stroke="#334155" strokeWidth={1} />
      <text x={width / 2} y={13} textAnchor="middle" fontSize={10.5} fill="#475569">
        {label}
      </text>
      <text x={width / 2} y={28} textAnchor="middle" fontSize={13} fontWeight={600} fill="#0f172a">
        {text}
      </text>
      {sub ? (
        <text x={width / 2} y={41} textAnchor="middle" fontSize={9.5} fill="#64748b">
          {sub}
        </text>
      ) : null}
    </g>
  );
}

function Pool({
  x,
  y,
  rx,
  ry,
  children,
  fill = POOL,
}: {
  x: number;
  y: number;
  rx: number;
  ry: number;
  children: ReactNode;
  fill?: string;
}) {
  return (
    <g>
      <ellipse cx={x} cy={y} rx={rx} ry={ry} fill={fill} stroke="#431407" strokeWidth={1.5} />
      <text x={x} y={y + 4} textAnchor="middle" fontSize={12} fontWeight={600} fill="#fff7ed">
        {children}
      </text>
    </g>
  );
}

function Plant({ x, ground, scale = 1 }: { x: number; ground: number; scale?: number }) {
  const leaf = "M0,0 C18,-26 52,-40 86,-38 C58,-26 26,-12 0,0 Z";
  const leaves: [number, number, number][] = [
    [-28, 1, -8],
    [-52, -1, 6],
    [-74, 1, -20],
    [-96, -1, 18],
    [-114, 1, -34],
  ];
  return (
    <g transform={`translate(${x},${ground}) scale(${scale})`}>
      {[-40, -18, 0, 20, 42].map((dx, i) => (
        <path
          key={i}
          d={`M0,0 C${dx * 0.4},30 ${dx},55 ${dx * 1.2},95`}
          stroke="#5b3a1e"
          strokeWidth={1.3}
          fill="none"
        />
      ))}
      <path d="M0,0 L0,-128" stroke="#2f7d32" strokeWidth={4} />
      {leaves.map(([dy, side, rot], i) => (
        <path
          key={i}
          d={leaf}
          transform={`translate(0,${dy}) scale(${side},1) rotate(${rot})`}
          fill="#4caf50"
          stroke="#2e7d32"
          strokeWidth={1}
        />
      ))}
    </g>
  );
}

function Tree({ x, ground }: { x: number; ground: number }) {
  const crown: [number, number, number][] = [
    [0, -150, 52],
    [-48, -118, 42],
    [48, -118, 42],
    [-28, -80, 40],
    [30, -82, 40],
    [0, -105, 46],
  ];
  return (
    <g transform={`translate(${x},${ground})`}>
      <path d="M-9,0 C-7,-30 -8,-60 -5,-88 L5,-88 C8,-60 7,-30 10,0 Z" fill="#8b5a2b" stroke="#5b3a1e" />
      <path d="M-2,-60 L-26,-84 M3,-70 L24,-92" stroke="#6b4423" strokeWidth={4} />
      {crown.map(([dx, dy, r], i) => (
        <circle key={i} cx={dx} cy={dy} r={r} fill="#3fa34d" stroke="#2e7d32" strokeWidth={1} />
      ))}
      {[-60, -42, 30, 48].map((dx, i) => (
        <path key={i} d={`M${dx},0 l3,-9 l3,9 l3,-7 l3,7`} stroke="#4caf50" strokeWidth={1.4} fill="none" />
      ))}
    </g>
  );
}

function useMarkers() {
  const id = useId().replace(/:/g, "");
  const defs = (
    <defs>
      <marker id={`a-${id}`} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
        <path d="M0,0 L10,5 L0,10 z" fill="#111827" />
      </marker>
      <marker id={`b-${id}`} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
        <path d="M0,0 L10,5 L0,10 z" fill="#1d4ed8" />
      </marker>
      <linearGradient id={`soil-${id}`} x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stopColor="#c2581b" />
        <stop offset="55%" stopColor="#e9915a" />
        <stop offset="100%" stopColor="#f6d2b3" />
      </linearGradient>
      <linearGradient id={`wet-${id}`} x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stopColor="#2b69a8" />
        <stop offset="100%" stopColor="#a9d1f2" />
      </linearGradient>
      <pattern id={`dots-${id}`} width="10" height="10" patternUnits="userSpaceOnUse">
        <rect width="10" height="10" fill="#f8f3ea" />
        <circle cx="3" cy="3" r="1" fill="#a8a29e" />
        <circle cx="8" cy="8" r="1" fill="#a8a29e" />
      </pattern>
    </defs>
  );
  return {
    defs,
    arrow: `url(#a-${id})`,
    water: `url(#b-${id})`,
    soil: `url(#soil-${id})`,
    wet: `url(#wet-${id})`,
    dots: `url(#dots-${id})`,
  };
}

function Arrow({
  d,
  marker,
  color = "#111827",
  dashed = false,
  dotted = false,
}: {
  d: string;
  marker: string;
  color?: string;
  dashed?: boolean;
  dotted?: boolean;
}) {
  return (
    <path
      d={d}
      stroke={color}
      strokeWidth={dotted ? 2.4 : 2}
      fill="none"
      markerEnd={marker}
      strokeDasharray={dotted ? "2 4" : dashed ? "8 5" : undefined}
      strokeLinecap="round"
    />
  );
}

function ZoneLabel({ y, children }: { y: number; children: ReactNode }) {
  return (
    <text x={14} y={y} fontSize={11} fontWeight={600} className="fill-current">
      {children}
    </text>
  );
}

const svgClass = "h-auto w-full select-none text-foreground";

export function WaterCycleDiagram({ water }: { water: WaterBalance }) {
  const m = useMarkers();
  const aq = water.aquifer;
  const left = 118;
  const ground = 230;
  const root = 290;
  const vadose = 350;
  const shallow = 430;
  const confining = 452;
  const deep = 520;
  const bank = 770;
  // The land surface: flat across the basin, then down the bank into the stream.
  const surface = `M${left},${ground} L${bank - 60},${ground + 6} C${bank - 20},${ground + 10} ${bank - 6},${ground + 40} ${bank},${vadose - 18}`;
  return (
    <svg viewBox="0 0 960 560" className={svgClass} role="img" aria-label="Water balance">
      {m.defs}
      {/* zones */}
      <rect x={left} y={ground} width={bank - left} height={root - ground} fill="#fbf7ef" />
      <rect x={left} y={root} width={bank - left} height={vadose - root} fill={m.dots} />
      <rect x={left} y={vadose} width={940 - left} height={shallow - vadose} fill="#f8fafc" />
      <rect x={left} y={shallow} width={940 - left} height={confining - shallow} fill="#6b1d1d" />
      <rect x={left} y={confining} width={940 - left} height={deep - confining} fill="#f1f5f9" />
      <path d={`M${left},${root} C400,${root + 4} 600,${root + 2} ${bank - 30},${vadose - 30}`} stroke="#9f1239" strokeWidth={1.6} fill="none" />
      <line x1={left} y1={vadose} x2={940} y2={vadose} stroke="#1d4ed8" strokeWidth={1.6} />
      <path d={surface} stroke="#7f1d1d" strokeWidth={2} fill="none" />
      <path d={`M${bank},${vadose - 18} C${bank + 10},${vadose + 2} ${bank + 30},${vadose + 2} 940,${vadose + 2} L940,${vadose - 26} L${bank + 4},${vadose - 26} Z`} fill="#3b82f6" opacity={0.85} />
      <ZoneLabel y={ground + 4}>Root zone</ZoneLabel>
      <ZoneLabel y={root + 14}>Vadose</ZoneLabel>
      <ZoneLabel y={root + 28}>(unsaturated) zone</ZoneLabel>
      <ZoneLabel y={vadose + 26}>Shallow</ZoneLabel>
      <ZoneLabel y={vadose + 40}>(unconfined) aquifer</ZoneLabel>
      <ZoneLabel y={shallow + 15}>Confining layer</ZoneLabel>
      <ZoneLabel y={confining + 28}>Deep (confined)</ZoneLabel>
      <ZoneLabel y={confining + 42}>aquifer</ZoneLabel>
      <text x={870} y={vadose - 34} textAnchor="middle" fontSize={11.5} fontWeight={600} className="fill-current">
        Stream
      </text>

      {/* atmosphere */}
      <Tree x={420} ground={ground} />
      <Plant x={300} ground={ground} scale={0.45} />
      {[150, 172, 194, 216].map((x) => (
        <Arrow key={x} d={`M${x},${ground - 8} L${x},28`} marker={m.arrow} dotted />
      ))}
      <ValueBox x={183} y={96} label="Evaporation and transpiration" value={water.et} unit="mm" variable="et (hru_wb_aa)" sub={`canopy ${fmt(water.ecanopy, "")} · plants ${fmt(water.eplant, "")} · soil ${fmt(water.esoil, "")}`} />
      <ValueBox x={183} y={152} label="Potential ET" value={water.pet} unit="mm" variable="pet (hru_wb_aa)" />
      {[0, 1, 2, 3, 4, 5].map((i) => (
        <Arrow key={i} d={`M${600 + i * 30},24 L${520 + i * 30},${ground - 40}`} marker={m.arrow} dashed />
      ))}
      <ValueBox x={848} y={60} label="Precipitation" value={water.precip} unit="mm" variable="precip (hru_wb_aa)" sub={`snowfall ${fmt(water.snowfall, "mm")} · snowmelt ${fmt(water.snowmelt, "mm")}`} />
      <ValueBox x={860} y={120} label="Irrigation" value={water.irrigation} unit="mm" variable="irr (hru_wb_aa)" />

      {/* root zone and vadose zone */}
      <Arrow d={`M410,${ground + 2} L410,${ground + 44}`} marker={m.arrow} />
      <Arrow d={`M440,${ground + 2} L440,${ground + 44}`} marker={m.arrow} />
      <ValueBox x={470} y={ground + 32} label="Change in soil water" value={water.soilWaterChange} unit="mm" variable="sw_change (hru_wb_aa)" />
      <Arrow d={`M610,${ground - 4} C680,${ground - 2} 740,${ground + 20} ${bank + 16},${vadose - 32}`} marker={m.water} color="#1d4ed8" />
      <ValueBox x={690} y={ground - 22} label="Surface runoff" value={water.surfaceRunoff} unit="mm" variable="surq_gen (hru_wb_aa)" />
      <Arrow d={`M560,${root + 34} L${bank - 4},${root + 40}`} marker={m.water} color="#1d4ed8" />
      <ValueBox x={640} y={root + 30} label="Lateral flow" value={water.lateralFlow} unit="mm" variable="latq (hru_wb_aa)" />
      <Arrow d={`M560,${ground + 44} L${bank - 40},${ground + 46}`} marker={m.water} color="#1d4ed8" />
      <ValueBox x={600} y={ground + 46} label="Tile flow" value={water.tileFlow} unit="mm" variable="qtile (hru_wb_aa)" />
      <Arrow d={`M430,${root + 6} L430,${vadose + 22}`} marker={m.arrow} />
      <Arrow d={`M455,${root + 6} L455,${vadose + 22}`} marker={m.arrow} />
      <ValueBox x={443} y={root + 38} label="Percolation to shallow aquifer" value={water.percolation} unit="mm" variable="perc (hru_wb_aa)" />

      {/* aquifers */}
      {aq ? (
        <>
          <Arrow d={`M250,${vadose + 30} L250,${root + 4}`} marker={m.arrow} />
          <Arrow d={`M280,${vadose + 30} L280,${root + 4}`} marker={m.arrow} />
          <ValueBox x={265} y={vadose - 2} label="Revap from shallow aquifer" value={aq.revap} unit="mm" variable="revap (aquifer_aa)" />
          <ValueBox x={300} y={vadose + 52} label="Aquifer recharge" value={aq.recharge} unit="mm" variable="rchrg (aquifer_aa)" />
          <Arrow d={`M600,${vadose + 46} L${bank + 30},${vadose + 6}`} marker={m.water} color="#1d4ed8" />
          <ValueBox x={660} y={vadose + 50} label="Return flow" value={aq.returnFlow} unit="mm" variable="flo (aquifer_aa)" />
          <Arrow d={`M520,${vadose + 60} L520,${confining + 30}`} marker={m.arrow} />
          <Arrow d={`M548,${vadose + 60} L548,${confining + 30}`} marker={m.arrow} />
          <ValueBox x={534} y={confining + 44} label="Recharge to deep aquifer" value={aq.deepSeepage} unit="mm" variable="seep (aquifer_aa)" />
          <Arrow d={`M410,${confining + 46} L${left + 20},${confining + 46}`} marker={m.arrow} />
          <text x={270} y={confining + 38} textAnchor="middle" fontSize={10.5} fill={SOIL_TEXT}>
            Flow out of watershed (not in the outputs)
          </text>
        </>
      ) : (
        <text x={500} y={vadose + 46} textAnchor="middle" fontSize={11.5} fill={SOIL_TEXT}>
          An HRU shares its subbasin's aquifers: see the subbasin for revap, return flow and deep recharge.
        </text>
      )}
      <ValueBox x={870} y={ground - 4} label="Water yield" value={water.waterYield} unit="mm" variable="wateryld (hru_wb_aa)" />
    </svg>
  );
}

export function NitrogenCycleDiagram({ n }: { n: NitrogenBalance }) {
  const m = useMarkers();
  const ground = 220;
  const kg = "kg/ha";
  return (
    <svg viewBox="0 0 960 640" className={svgClass} role="img" aria-label="Nitrogen balance">
      {m.defs}
      <rect x={20} y={ground} width={170} height={400} fill={m.wet} />
      <rect x={190} y={ground} width={600} height={400} fill={m.soil} />
      <text x={105} y={ground + 380} textAnchor="middle" fontSize={11.5} fill="#0f172a">
        anaerobic conditions
      </text>
      <Plant x={470} ground={ground} />

      {/* inputs */}
      <Arrow d={`M225,40 L240,${ground + 230}`} marker={m.arrow} />
      <ValueBox x={225} y={92} label="Atmospheric NO₃" value={n.atmosphericNo3} unit={kg} variable="no3atmo (hru_nb_aa)" />
      <Arrow d={`M310,40 L270,${ground + 222}`} marker={m.arrow} />
      <ValueBox x={318} y={150} label="Fertilizer" value={n.fertilizer} unit={kg} variable="fertn (hru_nb_aa)" />
      <Arrow d={`M375,110 C385,${ground - 20} 400,${ground + 20} 432,${ground + 52}`} marker={m.arrow} />
      <ValueBox x={370} y={88} label="Fixation" value={n.fixation} unit={kg} variable="fixn (hru_nb_aa)" />
      <Arrow d={`M650,170 C650,${ground + 20} 620,${ground + 120} 560,${ground + 182}`} marker={m.arrow} />
      <ValueBox x={650} y={150} label="Manure (grazing)" value={n.manure} unit={kg} variable="grzn (hru_nb_aa)" />
      <Arrow d={`M720,40 L705,${ground + 230}`} marker={m.arrow} />
      <ValueBox x={720} y={92} label="Atmospheric NH₄" value={n.atmosphericNh4} unit={kg} variable="nh4atmo (hru_nb_aa)" />
      <Arrow d={`M505,96 L560,72`} marker={m.arrow} />
      <text x={566} y={68} fontSize={11} className="fill-current">
        Harvest (not in the N outputs)
      </text>

      {/* pools */}
      <Pool x={480} y={ground + 215} rx={98} ry={46}>
        Soil organic N
      </Pool>
      <Pool x={250} y={ground + 260} rx={48} ry={28}>
        NO₃⁻
      </Pool>
      <Pool x={705} y={ground + 260} rx={48} ry={28}>
        NH₄⁺
      </Pool>
      <ValueBox x={480} y={ground + 292} label="Active → stable organic N" value={n.activeToStable} unit={kg} variable="act_sta_n (hru_nb_aa)" />

      {/* transformations */}
      <Arrow d={`M470,${ground + 100} L475,${ground + 165}`} marker={m.arrow} />
      <ValueBox x={575} y={ground + 128} label="Residue mineralization" value={n.residueMineralization} unit={kg} variable="rsd_nitorg_n (hru_nb_aa)" />
      <Arrow d={`M385,${ground + 228} C340,${ground + 240} 320,${ground + 250} 300,${ground + 255}`} marker={m.arrow} />
      <ValueBox x={355} y={ground + 190} label="Mineralization" value={n.mineralization} unit={kg} variable="act_nit_n (hru_nb_aa)" />
      <Arrow d={`M262,${ground + 232} C290,${ground + 150} 360,${ground + 95} 418,${ground + 78}`} marker={m.arrow} />
      <ValueBox x={300} y={ground + 112} label="Plant uptake" value={n.uptake} unit={kg} variable="nuptake (hru_nb_aa)" />
      <Arrow d={`M215,${ground + 245} C160,${ground + 160} 120,${ground + 60} 110,${ground - 40}`} marker={m.arrow} />
      <text x={110} y={ground - 50} textAnchor="middle" fontSize={12} className="fill-current">
        N₂, N₂O
      </text>
      <ValueBox x={105} y={ground + 140} label="Denitrification" value={n.denitrification} unit={kg} variable="denit (hru_nb_aa)" />
      <Arrow d={`M250,${ground + 290} L250,${ground + 395}`} marker={m.arrow} />
      <ValueBox x={250} y={ground + 352} label="Leached NO₃" value={n.leachedNo3} unit={kg} variable="percn (hru_ls_aa)" />
      <Arrow d={`M735,${ground + 236} L800,${ground - 60}`} marker={m.arrow} dashed />
      <text x={850} y={ground - 92} textAnchor="middle" fontSize={11} className="fill-current">
        NH₃ volatilization
      </text>
      <text x={850} y={ground - 78} textAnchor="middle" fontSize={10.5} className="fill-current">
        (not in the outputs)
      </text>

      {/* losses to streams */}
      <text x={875} y={ground - 8} textAnchor="middle" fontSize={12} fontWeight={600} className="fill-current">
        To streams
      </text>
      <Arrow d={`M560,${ground + 8} L800,${ground + 8}`} marker={m.water} color="#1d4ed8" />
      <ValueBox x={875} y={ground + 22} label="NO₃ in surface runoff" value={n.surfaceNo3} unit={kg} variable="surqno3 (hru_ls_aa)" />
      <Arrow d={`M560,${ground + 172} C640,${ground + 120} 720,${ground + 80} 800,${ground + 76}`} marker={m.water} color="#1d4ed8" />
      <ValueBox x={875} y={ground + 76} label="Organic N with sediment" value={n.organicSediment} unit={kg} variable="sedorgn (hru_ls_aa)" />
      <Arrow d={`M296,${ground + 272} C420,${ground + 350} 690,${ground + 330} 800,${ground + 146}`} marker={m.water} color="#1d4ed8" />
      <ValueBox x={875} y={ground + 140} label="NO₃ in lateral flow" value={n.lateralNo3} unit={kg} variable="lat3no3 (hru_ls_aa)" />
      <ValueBox x={875} y={ground + 196} label="NO₃ in tile flow" value={n.tileNo3} unit={kg} variable="tileno3 (hru_ls_aa)" />
    </svg>
  );
}

export function PhosphorusCycleDiagram({ p }: { p: PhosphorusBalance }) {
  const m = useMarkers();
  const ground = 220;
  const kg = "kg/ha";
  return (
    <svg viewBox="0 0 960 650" className={svgClass} role="img" aria-label="Phosphorus balance">
      {m.defs}
      <rect x={20} y={ground} width={770} height={420} fill={m.soil} />
      <Plant x={470} ground={ground} />

      {/* inputs */}
      <Arrow d={`M230,40 L235,${ground + 200}`} marker={m.arrow} />
      <ValueBox x={230} y={110} label="Fertilizer" value={p.fertilizer} unit={kg} variable="fertp (hru_nb_aa)" />
      <Arrow d={`M700,40 L700,${ground + 172}`} marker={m.arrow} />
      <ValueBox x={700} y={110} label="Manure (grazing)" value={p.manure} unit={kg} variable="grzp (hru_nb_aa)" />
      <Arrow d={`M505,96 L560,72`} marker={m.arrow} />
      <text x={566} y={68} fontSize={11} className="fill-current">
        Harvest (not in the P outputs)
      </text>

      {/* pools */}
      <Pool x={250} y={ground + 230} rx={78} ry={34}>
        Solution P
      </Pool>
      <Pool x={700} y={ground + 230} rx={82} ry={42}>
        Soil organic P
      </Pool>
      <Pool x={470} y={ground + 330} rx={110} ry={36}>
        Mineral P (active, stable)
      </Pool>

      {/* transformations */}
      <Arrow d={`M262,${ground + 196} C290,${ground + 110} 360,${ground + 80} 420,${ground + 70}`} marker={m.arrow} />
      <ValueBox x={300} y={ground + 100} label="Plant uptake" value={p.uptake} unit={kg} variable="puptake (hru_nb_aa)" />
      <Arrow d={`M520,${ground + 72} C590,${ground + 90} 650,${ground + 130} 680,${ground + 186}`} marker={m.arrow} />
      <ValueBox x={615} y={ground + 92} label="Residue to soil P" value={p.residueMineralization} unit={kg} variable="rsd_laborg_p (hru_nb_aa)" />
      <Arrow d={`M618,${ground + 230} L332,${ground + 230}`} marker={m.arrow} />
      <ValueBox x={475} y={ground + 230} label="Mineralization" value={p.mineralization} unit={kg} variable="org_lab_p (hru_nb_aa)" />
      <Arrow d={`M285,${ground + 262} L380,${ground + 306}`} marker={m.arrow} />
      <ValueBox x={300} y={ground + 300} label="Labile → active mineral" value={p.labileToActive} unit={kg} variable="lab_min_p (hru_nb_aa)" />
      <ValueBox x={470} y={ground + 388} label="Active → stable mineral" value={p.activeToStable} unit={kg} variable="act_sta_p (hru_nb_aa)" />
      <Arrow d={`M180,${ground + 250} L180,${ground + 365}`} marker={m.arrow} />
      <ValueBox x={160} y={ground + 330} label="Leached P" value={p.leached} unit={kg} variable="lchlabp (hru_ls_aa)" />

      {/* losses to streams */}
      <text x={875} y={ground - 8} textAnchor="middle" fontSize={12} fontWeight={600} className="fill-current">
        To streams
      </text>
      <Arrow d={`M560,${ground + 8} L800,${ground + 8}`} marker={m.water} color="#1d4ed8" />
      <ValueBox x={875} y={ground + 22} label="Soluble P in runoff" value={p.surfaceSoluble} unit={kg} variable="surqsolp (hru_ls_aa)" />
      <ValueBox x={875} y={ground + 76} label="Organic P with sediment" value={p.organicSediment} unit={kg} variable="sedorgp (hru_ls_aa)" />
      <ValueBox x={875} y={ground + 130} label="Mineral P with sediment" value={p.mineralSediment} unit={kg} variable="sedminp (hru_ls_aa)" />
      <ValueBox x={875} y={ground + 184} label="P in tile flow" value={p.tile} unit={kg} variable="tilelabp (hru_ls_aa)" />
    </svg>
  );
}

export function CarbonCycleDiagram({ c, model }: { c: CarbonBalance; model: number | null }) {
  const m = useMarkers();
  const ground = 270;
  const kg = "kg C/ha";
  return (
    <svg viewBox="0 0 960 810" className={svgClass} role="img" aria-label="Carbon balance">
      {m.defs}
      <rect x={20} y={ground} width={770} height={510} fill={m.soil} />
      <text x={92} y={30} textAnchor="middle" fontSize={13} fontWeight={600} className="fill-current">
        Atmosphere CO₂
      </text>
      <Plant x={430} ground={ground} />

      {/* plant */}
      <Arrow d={`M150,46 C250,62 330,100 400,140`} marker={m.arrow} />
      <ValueBox x={250} y={100} label="Net primary production" value={c.npp} unit={kg} variable="npp_c (hru_carb_gl_aa or hru_plcarb_aa)" />
      <Arrow d={`M400,178 C300,150 200,110 132,58`} marker={m.arrow} dashed />
      <ValueBox x={300} y={206} label="Burning (plants)" value={c.plantBurn} unit={kg} variable="plant_emit_c (hru_carb_gl_aa) or emit_c (hru_plcarb_aa)" />
      <Arrow d={`M462,135 L640,94`} marker={m.arrow} />
      <ValueBox x={720} y={82} label="Harvest (grain, biomass)" value={c.harvestAboveGround} unit={kg} variable="harv_abgr_c, tuber harvest harv_root_c (hru_carb_gl_aa or hru_plcarb_aa)" sub={`tuber harvest ${fmt(c.harvestRoot, kg)}`} />
      <Arrow d={`M462,168 L640,156`} marker={m.arrow} />
      <ValueBox x={720} y={152} label="Grazing" value={c.grazing} unit={kg} variable="grazeat_c (hru_carb_gl_aa or hru_plcarb_aa)" />
      <Arrow d={`M462,220 C530,230 585,252 605,268`} marker={m.arrow} />
      <ValueBox x={610} y={214} label="Leaf drop and kill" value={c.leafDrop} unit={kg} variable="drop_c (hru_carb_gl_aa or hru_plcarb_aa)" />
      <Pool x={680} y={ground + 16} rx={92} ry={22} fill="#92400e">
        Surface residue
      </Pool>
      <Arrow d={`M762,${ground + 8} L835,236`} marker={m.arrow} />
      <ValueBox x={872} y={218} label="Residue harvest" value={c.residueHarvest} unit={kg} variable="harv_stov_c (hru_carb_gl_aa or hru_rescarb_aa)" />

      {/* residue to soil */}
      <Arrow d={`M430,${ground + 62} L430,${ground + 102}`} marker={m.arrow} />
      <ValueBox x={300} y={ground + 80} label="Root kill to soil residue" value={c.residueFromRoots} unit={kg} variable="plant_root_c (hru_carb_gl_aa or hru_rescarb_aa)" />
      <Arrow d={`M650,${ground + 38} C610,${ground + 70} 550,${ground + 100} 512,${ground + 116}`} marker={m.arrow} />
      <ValueBox x={690} y={ground + 80} label="Surface residue decay" value={c.surfaceResidueDecay} unit={kg} variable="rsd_surfdecay_c (hru_carb_gl_aa or hru_rescarb_aa)" />
      <Pool x={430} y={ground + 125} rx={92} ry={22} fill="#92400e">
        Soil and root residue
      </Pool>
      <Arrow d={`M372,${ground + 142} L300,${ground + 190}`} marker={m.arrow} />
      <Arrow d={`M488,${ground + 142} L560,${ground + 190}`} marker={m.arrow} />
      <ValueBox x={430} y={ground + 176} label="Residue decay in soil" value={c.rootResidueDecay} unit={kg} variable="rsd_rootdecay_c (hru_carb_gl_aa or hru_rescarb_aa)" />

      {/* soil organic matter pools */}
      <Pool x={255} y={ground + 210} rx={72} ry={22}>
        Metabolic litter
      </Pool>
      <Pool x={615} y={ground + 210} rx={76} ry={22}>
        Structural litter
      </Pool>
      <Pool x={430} y={ground + 290} rx={86} ry={25}>
        Microbial (S1)
      </Pool>
      <Pool x={250} y={ground + 390} rx={76} ry={24}>
        Slow humus (S2)
      </Pool>
      <Pool x={610} y={ground + 390} rx={84} ry={24}>
        Passive humus (S3)
      </Pool>
      <Arrow d={`M300,${ground + 228} L362,${ground + 270}`} marker={m.arrow} />
      <ValueBox x={240} y={ground + 262} label="Metabolic → S1" value={c.metabolicToMicrobial} unit={kg} variable="meta_micr (hru_scf_aa)" />
      <Arrow d={`M560,${ground + 228} L500,${ground + 270}`} marker={m.arrow} />
      <ValueBox x={620} y={ground + 262} label="Structural → S1" value={c.structuralToMicrobial} unit={kg} variable="str_micr (hru_scf_aa)" />
      <Arrow d={`M672,${ground + 226} C700,${ground + 320} 420,${ground + 330} 314,${ground + 372}`} marker={m.arrow} dashed />
      <ValueBox x={748} y={ground + 300} label="Structural → S2" value={c.structuralToSlow} unit={kg} variable="str_hs (hru_scf_aa)" />
      <Arrow d={`M378,${ground + 312} L300,${ground + 368}`} marker={m.arrow} />
      <ValueBox x={120} y={ground + 330} label="S1 → S2" value={c.microbialToSlow} unit={kg} variable="micr_hs (hru_scf_aa)" />
      <Arrow d={`M482,${ground + 312} L560,${ground + 368}`} marker={m.arrow} />
      <ValueBox x={520} y={ground + 340} label="S1 → S3" value={c.microbialToPassive} unit={kg} variable="micr_hp (hru_scf_aa)" />
      <Arrow d={`M326,${ground + 390} L526,${ground + 390}`} marker={m.arrow} />
      <ValueBox x={430} y={ground + 414} label="S2 → S3" value={c.slowToPassive} unit={kg} variable="hs_hp (hru_scf_aa)" />
      <ValueBox x={120} y={ground + 440} label="S2 → S1" value={c.slowToMicrobial} unit={kg} variable="hs_micr (hru_scf_aa)" />
      <ValueBox x={748} y={ground + 440} label="S3 → S1" value={c.passiveToMicrobial} unit={kg} variable="hp_micr (hru_scf_aa)" />

      {/* respiration, manure, leaching */}
      <Arrow d={`M344,${ground + 290} L80,${ground + 290} L80,48`} marker={m.arrow} dotted />
      <ValueBox x={152} y={ground + 150} label="Soil respiration (CO₂)" value={c.soilRespiration} unit={kg} variable="rsp_c (hru_carb_gl_aa or hru_soilcarb_aa); by pool: co2_meta, co2_str, co2_micr, co2_hs, co2_hp (hru_scf_aa)" sub={`litter ${fmt(add(c.co2Metabolic, c.co2Structural), "")} · S1 ${fmt(c.co2Microbial, "")} · S2 ${fmt(c.co2Slow, "")} · S3 ${fmt(c.co2Passive, "")}`} />
      <Arrow d={`M150,${ground - 12} L222,${ground + 190}`} marker={m.arrow} />
      <ValueBox x={110} y={ground - 34} label="Manure" value={add(c.manureApplied, c.manureGrazing)} unit={kg} variable="man_app_c + man_graz_c (hru_carb_gl_aa or hru_soilcarb_aa)" sub={`applied ${fmt(c.manureApplied, "")} · grazing ${fmt(c.manureGrazing, "")}`} />
      <Arrow d={`M250,${ground + 414} L250,${ground + 500}`} marker={m.arrow} />
      <ValueBox x={250} y={ground + 466} label="Dissolved C in percolation" value={c.percolationDissolved} unit={kg} variable="perc_c (hru_carb_gl_aa, or hru_soilcarb_aa with perc_doc, perc_dic)" sub={docDic(c.percolationDoc, c.percolationDic)} />

      {/* losses to streams */}
      <text x={875} y={ground + 40} textAnchor="middle" fontSize={12} fontWeight={600} className="fill-current">
        To streams
      </text>
      <Arrow d={`M772,${ground + 70} L800,${ground + 70}`} marker={m.water} color="#1d4ed8" />
      <ValueBox x={875} y={ground + 70} label="C with sediment" value={c.sediment} unit={kg} variable="sed_c (hru_carb_gl_aa or hru_soilcarb_aa)" />
      <ValueBox x={875} y={ground + 130} label="Dissolved C in surface runoff" value={c.surfaceDissolved} unit={kg} variable="surq_c (hru_carb_gl_aa, or hru_soilcarb_aa with surq_doc, surq_dic)" sub={docDic(c.surfaceDoc, c.surfaceDic)} />
      <Arrow d={`M700,${ground + 200} C740,${ground + 196} 770,${ground + 192} 800,${ground + 192}`} marker={m.water} color="#1d4ed8" />
      <ValueBox x={875} y={ground + 196} label="Dissolved C in lateral flow" value={c.lateralDissolved} unit={kg} variable="latq_c (hru_carb_gl_aa, or hru_soilcarb_aa with latq_doc, latq_dic)" sub={docDic(c.lateralDoc, c.lateralDic)} />
      {model !== 2 ? (
        <text x={430} y={ground + 530} textAnchor="middle" fontSize={11.5} className="fill-current">
          codes.bsn carbon = {model ?? "?"}: the soil carbon pools are simulated with carbon = 2 (Century); their fluxes are 0 here.
        </text>
      ) : null}
    </svg>
  );
}
