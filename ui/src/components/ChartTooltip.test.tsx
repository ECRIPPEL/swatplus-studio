import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { Area, ComposedChart, Tooltip } from "recharts";
import ChartTooltip from "./ChartTooltip";
import { formatNumber } from "@/lib/utils";

const fmt = (v: number) => formatNumber(v, 2);

// The rows Recharts hands a custom tooltip: one per series at the hovered date.
function payload(rows: { name: string; value: unknown }[]) {
  return rows.map((r) => ({ ...r, color: "#000", dataKey: r.name })) as never;
}

describe("ChartTooltip", () => {
  it("formats a band's two limits with the unit once", () => {
    render(
      <ChartTooltip
        active
        label="2025-07-01"
        format={fmt}
        unit="m³/s"
        payload={payload([
          { name: "95 % band", value: [1.25, 2.75] },
          { name: "Observed", value: 2 },
        ])}
      />
    );
    expect(screen.getByText("1.25–2.75 m³/s")).toBeTruthy();
    expect(screen.getByText("2.00 m³/s")).toBeTruthy();
    expect(screen.queryByText(/NaN/)).toBeNull();
  });

  it("shows zero, skips a missing value and marks a missing limit", () => {
    render(
      <ChartTooltip
        active
        format={fmt}
        unit="m³/s"
        payload={payload([
          { name: "Simulated", value: 0 },
          { name: "Observed", value: null },
          { name: "95 % band", value: [1.5, null] },
        ])}
      />
    );
    expect(screen.getByText("0.00 m³/s")).toBeTruthy();
    expect(screen.queryByText("Observed")).toBeNull();
    expect(screen.getByText("1.50–n/a m³/s")).toBeTruthy();
  });

  it("leaves out a band with neither limit", () => {
    const { container } = render(
      <ChartTooltip
        active
        format={fmt}
        unit="m³/s"
        payload={payload([{ name: "95 % band", value: [null, null] }])}
      />
    );
    expect(container.textContent).toBe("");
  });

  it("keeps the older formatter for scalar charts", () => {
    render(
      <ChartTooltip
        active
        formatter={(v) => `${formatNumber(v, 1)} mm`}
        payload={payload([{ name: "ET", value: 12.34 }])}
      />
    );
    expect(screen.getByText("12.3 mm")).toBeTruthy();
  });

  it("reads the payload of the installed Recharts", () => {
    const data = [
      { date: "2025-07-01", band: [1.25, 2.75], observed: 2, simulated: 1.8 },
      { date: "2025-07-02", band: [1.3, 2.9], observed: 2.1, simulated: 1.9 },
    ];
    render(
      <ComposedChart width={400} height={200} data={data}>
        <Tooltip
          defaultIndex={0}
          active
          isAnimationActive={false}
          content={<ChartTooltip format={fmt} unit="m³/s" />}
        />
        <Area dataKey="band" name="95 % band" isAnimationActive={false} />
        <Area dataKey="observed" name="Observed" isAnimationActive={false} />
      </ComposedChart>
    );
    expect(screen.getByText("1.25–2.75 m³/s")).toBeTruthy();
    expect(screen.getByText("2.00 m³/s")).toBeTruthy();
  });
});
