import { Cell, Pie, PieChart, ResponsiveContainer } from "recharts";
import type { LanduseClass } from "@/lib/types";

// Ten distinct colours for the ten largest classes the server sends;
// its eleventh slice, "other", is grey.
const COLORS = [
  "hsl(var(--chart-1))",
  "hsl(var(--chart-2))",
  "hsl(var(--chart-3))",
  "hsl(var(--chart-4))",
  "hsl(var(--chart-5))",
  "hsl(var(--chart-1) / 0.5)",
  "hsl(var(--chart-2) / 0.5)",
  "hsl(var(--chart-3) / 0.5)",
  "hsl(var(--chart-4) / 0.5)",
  "hsl(var(--chart-5) / 0.5)",
];
const OTHER_COLOR = "hsl(var(--muted-foreground) / 0.45)";

function colorOf(d: LanduseClass, i: number): string {
  return d.className === "other" ? OTHER_COLOR : COLORS[i % COLORS.length];
}

interface LanduseDonutProps {
  data: LanduseClass[];
}

// A donut of the basin's area by class (land use or soil), with the legend
// below it: the card is a third of the page wide, too narrow for both side
// by side once class names are long.
export default function LanduseDonut({ data }: LanduseDonutProps) {
  return (
    <div className="flex flex-col items-center gap-4">
      <div className="h-[170px] w-[170px] shrink-0">
        <ResponsiveContainer width="100%" height="100%">
          <PieChart>
            <Pie
              data={data}
              dataKey="pct"
              nameKey="className"
              cx="50%"
              cy="50%"
              innerRadius={46}
              outerRadius={74}
              paddingAngle={1.5}
              stroke="hsl(var(--background))"
              strokeWidth={2}
              isAnimationActive={false}
            >
              {data.map((d, i) => (
                <Cell key={d.className} fill={colorOf(d, i)} />
              ))}
            </Pie>
          </PieChart>
        </ResponsiveContainer>
      </div>
      <ul className="w-full min-w-0 space-y-1.5">
        {data.map((d, i) => (
          <li key={d.className} className="flex items-center gap-2.5 text-[12px] leading-tight">
            <span className="h-2 w-2 shrink-0 rounded-[2px]" style={{ background: colorOf(d, i) }} />
            {/* A project's own classes carry their code as the name too. */}
            {d.className !== d.name && d.className !== "other" ? (
              <span className="w-12 shrink-0 font-mono text-[11px] text-muted-foreground">
                {d.className}
              </span>
            ) : null}
            <span className="min-w-0 flex-1 truncate" title={d.name}>
              {d.name}
            </span>
            <span className="shrink-0 font-mono tabular-nums text-muted-foreground">
              {d.pct.toFixed(1)}%
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
