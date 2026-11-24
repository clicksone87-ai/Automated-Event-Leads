"use client";

// Single-series bar charts (Recharts). Per the dataviz rules: one hue (series-1), bars capped
// at 24px with a 4px rounded data end, hairline solid grid, hover tooltip, no legend box
// (the card title names the series), values in text tokens. A table view sits beside each
// chart on the page.
// TODO: click a month/city bar to open /events pre-filtered.

import {
  Bar,
  BarChart,
  CartesianGrid,
  LabelList,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { formatMonth, nf } from "@/lib/format";

const tick = { fill: "var(--text-secondary)", fontSize: 12 };

type TipProps = {
  active?: boolean;
  label?: string | number;
  payload?: ReadonlyArray<{ value?: unknown; payload?: Record<string, unknown> }>;
  title: (label: string, row: Record<string, unknown>) => string;
};

function ChartTip({ active, label, payload, title }: TipProps) {
  if (!active || !payload?.length) return null;
  const row = payload[0];
  return (
    <div className="rounded-md border border-line bg-surface px-3 py-2 text-sm shadow-sm">
      <p className="text-ink-2">{title(String(label ?? ""), row.payload ?? {})}</p>
      <p className="tabular font-semibold">{nf.format(Number(row.value ?? 0))} events</p>
    </div>
  );
}

export function EventsByMonthChart({ data }: { data: { month: string; count: number }[] }) {
  if (!data.length) return <p className="py-10 text-center text-sm text-muted">No dated events.</p>;
  return (
    <ResponsiveContainer width="100%" height={260}>
      <BarChart data={data} margin={{ top: 8, right: 8, left: 0, bottom: 0 }} barCategoryGap={2}>
        <CartesianGrid vertical={false} stroke="var(--grid)" strokeWidth={1} />
        <XAxis
          dataKey="month"
          tickFormatter={formatMonth}
          tick={tick}
          tickLine={false}
          axisLine={{ stroke: "var(--border)" }}
          interval="preserveStartEnd"
          minTickGap={12}
        />
        <YAxis allowDecimals={false} tick={tick} tickLine={false} axisLine={false} width={40} />
        <Tooltip
          cursor={{ fill: "var(--surface-2)" }}
          content={<ChartTip title={(label) => formatMonth(label)} />}
        />
        <Bar
          dataKey="count"
          fill="var(--series-1)"
          radius={[4, 4, 0, 0]}
          maxBarSize={24}
          isAnimationActive={false}
        />
      </BarChart>
    </ResponsiveContainer>
  );
}

export function TopCitiesChart({
  data,
}: {
  data: { city: string; country: string; count: number }[];
}) {
  if (!data.length) return <p className="py-10 text-center text-sm text-muted">No cities yet.</p>;
  const rows = data.map((d) => ({ ...d, label: `${d.city}, ${d.country}` }));
  return (
    <ResponsiveContainer width="100%" height={rows.length * 30 + 16}>
      <BarChart
        data={rows}
        layout="vertical"
        margin={{ top: 0, right: 40, left: 0, bottom: 0 }}
        barCategoryGap={6}
      >
        <CartesianGrid horizontal={false} stroke="var(--grid)" strokeWidth={1} />
        <XAxis type="number" hide allowDecimals={false} />
        <YAxis
          type="category"
          dataKey="label"
          tick={tick}
          tickLine={false}
          axisLine={{ stroke: "var(--border)" }}
          width={150}
        />
        <Tooltip
          cursor={{ fill: "var(--surface-2)" }}
          content={<ChartTip title={(label) => label} />}
        />
        <Bar
          dataKey="count"
          fill="var(--series-1)"
          radius={[0, 4, 4, 0]}
          maxBarSize={18}
          isAnimationActive={false}
        >
          <LabelList
            dataKey="count"
            position="right"
            fill="var(--text-secondary)"
            fontSize={12}
            formatter={(v: unknown) => nf.format(Number(v))}
          />
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}
