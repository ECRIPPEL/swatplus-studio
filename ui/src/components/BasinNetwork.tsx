import { useEffect, useMemo, useRef, useState, type PointerEvent } from "react";
import type { BasinNetwork as Network, NetworkChannel } from "@/lib/types";
import { formatNumber } from "@/lib/utils";

// The basin drawn from chandeg.con alone: each channel is a line from its
// centroid to the centroid of the channel it drains to, wider as its
// drainage area grows (square root, so the small headwaters still show).
// No GIS file is read; thousands of channels stay light. The outlet, the
// reservoirs that get water and the observed stations (bright red triangles
// with a black border, on top, the ones imported on Home) are marked; the
// channel nearest the pointer is named in a tooltip.

const WIDTH = 1000;
// The same in both themes: a vivid red stands out from the blue rivers.
const GAUGE_FILL = "#ff1a1a";
const GAUGE_STROKE = "#000000";
const PAD = 24;
const MIN_STROKE = 0.6;
const MAX_STROKE = 5;

interface Drawn {
  points: Map<number, [number, number]>;
  place: (lat: number, lon: number) => [number, number];
  height: number;
  maxArea: number;
  segments: { id: number; from: [number, number]; to: [number, number]; width: number }[];
}

function draw(network: Network): Drawn {
  const channels = network.channels;
  const lats = channels.map((c) => c.lat);
  const lons = channels.map((c) => c.lon);
  const [minLat, maxLat] = [Math.min(...lats), Math.max(...lats)];
  const [minLon, maxLon] = [Math.min(...lons), Math.max(...lons)];
  // Equirectangular around the basin's mean latitude: east-west distances shrink by cos(lat).
  const k = Math.cos((((minLat + maxLat) / 2) * Math.PI) / 180);
  const spanX = Math.max((maxLon - minLon) * k, 1e-6);
  const spanY = Math.max(maxLat - minLat, 1e-6);
  const scale = (WIDTH - 2 * PAD) / Math.max(spanX, spanY * 1.6);
  const height = spanY * scale + 2 * PAD;
  const offsetX = (WIDTH - spanX * scale) / 2;
  const place = (lat: number, lon: number): [number, number] => [
    offsetX + (lon - minLon) * k * scale,
    PAD + (maxLat - lat) * scale,
  ];
  const points = new Map<number, [number, number]>();
  for (const c of channels) points.set(c.id, place(c.lat, c.lon));
  const maxArea = Math.max(...channels.map((c) => c.areaKm2), 1e-9);
  const segments = channels
    .flatMap((c) =>
      c.to.flatMap((down) => {
        const from = points.get(c.id);
        const to = points.get(down);
        if (!from || !to) return [];
        const width = MIN_STROKE + (MAX_STROKE - MIN_STROKE) * Math.sqrt(c.areaKm2 / maxArea);
        return [{ id: c.id, from, to, width }];
      })
    )
    .sort((a, b) => a.width - b.width); // the main stem on top
  return { points, place, height, maxArea, segments };
}

/** An upward triangle of side about ``size`` centred on (x, y). */
function triangle(x: number, y: number, size: number): string {
  const h = (size * Math.sqrt(3)) / 2;
  return `M${x} ${y - (2 * h) / 3} L${x + size / 2} ${y + h / 3} L${x - size / 2} ${y + h / 3} Z`;
}

const MAX_ZOOM = 40;

interface View {
  x: number;
  y: number;
  w: number;
  h: number;
}

/** ``view`` kept inside the drawing (``height`` tall, ``WIDTH`` wide). */
function bounded(view: View, height: number): View {
  const w = Math.min(Math.max(view.w, WIDTH / MAX_ZOOM), WIDTH);
  const h = (height * w) / WIDTH;
  return {
    x: Math.min(Math.max(view.x, 0), WIDTH - w),
    y: Math.min(Math.max(view.y, 0), height - h),
    w,
    h,
  };
}

export default function BasinNetwork({ network }: { network: Network }) {
  const drawn = useMemo(() => draw(network), [network]);
  const byId = useMemo(() => new Map(network.channels.map((c) => [c.id, c])), [network]);
  const gaugeAt = useMemo(() => new Map(network.gauges.map((g) => [g.channelId, g])), [network]);
  const svg = useRef<SVGSVGElement>(null);
  const [hover, setHover] = useState<{ channel: NetworkChannel; left: number; top: number } | null>(null);
  // The part of the drawing on screen: the wheel zooms around the pointer, a drag moves it.
  const whole = useMemo(() => ({ x: 0, y: 0, w: WIDTH, h: drawn.height }), [drawn]);
  const [view, setView] = useState<View>(whole);
  useEffect(() => setView(whole), [whole]);
  const drag = useRef<{ x: number; y: number; view: View; scale: number; moved: boolean } | null>(null);
  const [dragging, setDragging] = useState(false);

  useEffect(() => {
    const el = svg.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      const matrix = el.getScreenCTM();
      if (!matrix) return;
      e.preventDefault(); // the wheel zooms the map instead of scrolling the page
      const at = new DOMPoint(e.clientX, e.clientY).matrixTransform(matrix.inverse());
      const factor = Math.exp(Math.max(-1, Math.min(1, e.deltaY / 300)) * 0.6);
      setView((v) => {
        const w = Math.min(Math.max(v.w * factor, WIDTH / MAX_ZOOM), WIDTH);
        const f = w / v.w;
        return bounded({ x: at.x - (at.x - v.x) * f, y: at.y - (at.y - v.y) * f, w, h: v.h * f }, drawn.height);
      });
      setHover(null);
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, [drawn]);

  const onPointerDown = (e: PointerEvent<SVGSVGElement>) => {
    const matrix = svg.current?.getScreenCTM();
    if (!matrix || e.button !== 0) return;
    drag.current = { x: e.clientX, y: e.clientY, view, scale: matrix.a, moved: false };
    svg.current?.setPointerCapture(e.pointerId);
  };

  const onPointerUp = (e: PointerEvent<SVGSVGElement>) => {
    drag.current = null;
    setDragging(false);
    svg.current?.releasePointerCapture(e.pointerId);
  };

  const onMove = (e: PointerEvent<SVGSVGElement>) => {
    const el = svg.current;
    const matrix = el?.getScreenCTM();
    if (!el || !matrix) return;
    const held = drag.current;
    if (held) {
      const dx = (e.clientX - held.x) / held.scale;
      const dy = (e.clientY - held.y) / held.scale;
      if (!held.moved && Math.hypot(e.clientX - held.x, e.clientY - held.y) < 3) return;
      held.moved = true;
      setDragging(true);
      setHover(null);
      setView(bounded({ ...held.view, x: held.view.x - dx, y: held.view.y - dy }, drawn.height));
      return;
    }
    const at = new DOMPoint(e.clientX, e.clientY).matrixTransform(matrix.inverse());
    let best: NetworkChannel | null = null;
    let bestDistance = Infinity;
    for (const c of network.channels) {
      const p = drawn.points.get(c.id);
      if (!p) continue;
      const d = (p[0] - at.x) ** 2 + (p[1] - at.y) ** 2;
      if (d < bestDistance) {
        bestDistance = d;
        best = c;
      }
    }
    const box = el.getBoundingClientRect();
    // Within about 18 px of a channel centroid, else no tooltip.
    const near = Math.sqrt(bestDistance) * matrix.a < 18;
    setHover(best && near ? { channel: best, left: e.clientX - box.left, top: e.clientY - box.top } : null);
  };

  const zoomed = view.w < WIDTH - 1e-6;
  // Marker sizes in drawing units, so they keep their size on screen at any zoom.
  const u = view.w / WIDTH;
  const outfalls = network.channels.filter((c) => c.outfall);
  const hovered = hover ? drawn.points.get(hover.channel.id) : undefined;
  const gauge = hover ? gaugeAt.get(hover.channel.id) : undefined;

  return (
    <div className="relative w-full">
      <svg
        ref={svg}
        viewBox={`${view.x} ${view.y} ${view.w} ${view.h}`}
        className={`h-[300px] w-full touch-none select-none ${dragging ? "cursor-grabbing" : zoomed ? "cursor-grab" : ""}`}
        preserveAspectRatio="xMidYMid meet"
        role="img"
        aria-label={`River network of ${network.channels.length} channels`}
        onPointerDown={onPointerDown}
        onPointerMove={onMove}
        onPointerUp={onPointerUp}
        onPointerCancel={onPointerUp}
        onPointerLeave={() => setHover(null)}
        onDoubleClick={() => setView(whole)}
      >
        <g className="stroke-sky-600 dark:stroke-sky-400" strokeLinecap="round" fill="none">
          {drawn.segments.map((s, i) => (
            <line
              key={`${s.id}-${i}`}
              x1={s.from[0]}
              y1={s.from[1]}
              x2={s.to[0]}
              y2={s.to[1]}
              strokeWidth={s.width}
              strokeOpacity={0.55 + 0.45 * (s.width / MAX_STROKE)}
              vectorEffect="non-scaling-stroke"
            />
          ))}
        </g>
        {hovered ? (
          <circle cx={hovered[0]} cy={hovered[1]} r={11 * u} className="fill-sky-500/25 stroke-sky-600 dark:stroke-sky-300" strokeWidth={1.5} vectorEffect="non-scaling-stroke" />
        ) : null}
        {network.reservoirs.map((r) => {
          const [x, y] = drawn.place(r.lat, r.lon);
          return (
            <rect
              key={r.id}
              x={x - 7 * u}
              y={y - 7 * u}
              width={14 * u}
              height={14 * u}
              className="fill-sky-200 stroke-sky-700 dark:fill-sky-900 dark:stroke-sky-300"
              strokeWidth={1.2}
              vectorEffect="non-scaling-stroke"
            >
              <title>{r.name}</title>
            </rect>
          );
        })}
        {outfalls.map((c) => {
          const p = drawn.points.get(c.id);
          return p ? (
            <g key={c.id}>
              <circle cx={p[0]} cy={p[1]} r={18 * u} fill="hsl(var(--primary) / 0.18)" />
              <circle cx={p[0]} cy={p[1]} r={8.5 * u} fill="hsl(var(--primary))" className="stroke-background" strokeWidth={2} vectorEffect="non-scaling-stroke" />
            </g>
          ) : null;
        })}
        {network.gauges.map((g) => {
          const p = drawn.points.get(g.channelId);
          return p ? (
            <path
              key={g.code}
              d={triangle(p[0], p[1], 22 * u)}
              fill={GAUGE_FILL}
              stroke={GAUGE_STROKE}
              strokeWidth={1.5}
              strokeLinejoin="round"
              vectorEffect="non-scaling-stroke"
            />
          ) : null;
        })}
      </svg>
      {zoomed ? (
        <button
          type="button"
          onClick={() => setView(whole)}
          className="absolute right-1 top-1 rounded-md border bg-card/90 px-2 py-0.5 text-[11px] text-muted-foreground shadow-sm hover:text-foreground"
        >
          Reset · {formatNumber(WIDTH / view.w, 1)}×
        </button>
      ) : null}
      {hover ? (
        <div
          className="pointer-events-none absolute z-10 min-w-[170px] rounded-md border bg-popover px-2.5 py-1.5 text-[11.5px] shadow-md"
          style={{ left: Math.min(hover.left + 12, 640), top: hover.top + 12 }}
        >
          <div className="font-mono font-medium">{hover.channel.name}</div>
          <div className="text-muted-foreground">
            drains {formatNumber(hover.channel.areaKm2, 0)} km²
            {hover.channel.subbasin !== null ? ` · subbasin ${hover.channel.subbasin}` : ""}
          </div>
          <div className="text-muted-foreground">
            {hover.channel.outfall
              ? "basin outlet"
              : `flows to ${hover.channel.to.map((id) => byId.get(id)?.name ?? id).join(", ")}`}
            {hover.channel.subbasinOutlet && !hover.channel.outfall ? " · subbasin outlet" : ""}
          </div>
          {gauge ? (
            <div className="font-medium text-foreground">
              station {gauge.code}
              {gauge.name ? ` · ${gauge.name}` : ""}
            </div>
          ) : null}
        </div>
      ) : null}
      <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-muted-foreground">
        <span className="flex items-center gap-1.5">
          <svg width="26" height="8" aria-hidden="true">
            <line x1="1" y1="4" x2="25" y2="4" className="stroke-sky-600 dark:stroke-sky-400" strokeWidth="1" />
          </svg>
          <svg width="26" height="8" aria-hidden="true">
            <line x1="1" y1="4" x2="25" y2="4" className="stroke-sky-600 dark:stroke-sky-400" strokeWidth="4" />
          </svg>
          line width: drainage area, up to {formatNumber(drawn.maxArea, 0)} km²
        </span>
        <span className="flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-full bg-primary" /> outlet
        </span>
        {network.reservoirs.length ? (
          <span className="flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 border border-sky-700 bg-sky-200 dark:border-sky-300 dark:bg-sky-900" /> reservoir
          </span>
        ) : null}
        {network.gauges.length ? (
          <span className="flex items-center gap-1.5">
            <svg width="11" height="10" viewBox="0 0 11 10" aria-hidden="true">
              <path d="M5.5 0.8 L10.2 9.3 L0.8 9.3 Z" fill={GAUGE_FILL} stroke={GAUGE_STROKE} strokeWidth="1" strokeLinejoin="round" />
            </svg>
            observed station ({network.gauges.length})
          </span>
        ) : null}
        <span className="ml-auto">
          scroll to zoom, drag to move ·{" "}
          <span className="font-mono">
            {network.channels.length} channels · {network.subbasins} subbasins
          </span>
        </span>
      </div>
    </div>
  );
}
