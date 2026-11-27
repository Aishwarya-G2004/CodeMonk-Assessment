"use client";

import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import type { ChartSpec } from "@/lib/types";

const COLORS = ["var(--chart-1)", "var(--chart-2)", "var(--chart-3)", "var(--chart-4)", "var(--chart-5)"];

const compact = new Intl.NumberFormat("en-IN", { notation: "compact", maximumFractionDigits: 2 });
const full = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2 });

export function ChartView({ spec, onCite }: { spec: ChartSpec; onCite?: (id: string) => void }) {
  const data = spec.data.map((d) => {
    const row: Record<string, string | number> = { ...d };
    for (const s of spec.series) row[s.key] = Number(d[s.key]);
    return row;
  });
  const axisLabel = (value: string, axis: "x" | "y") =>
    axis === "x"
      ? { value, position: "insideBottom" as const, offset: -12, className: "fill-muted-foreground text-xs" }
      : { value, angle: -90, position: "insideLeft" as const, offset: 4, className: "fill-muted-foreground text-xs" };

  return (
    <figure className="my-2 rounded-lg border p-3">
      <figcaption className="mb-2 flex items-center justify-between gap-2 text-sm font-medium">
        <span>{spec.title}</span>
        <button
          type="button"
          onClick={() => onCite?.(spec.citation_id)}
          className="rounded bg-primary/10 px-1 font-mono text-[10px] text-primary hover:bg-primary/20"
          aria-label={`Show the data behind this chart (${spec.citation_id})`}
        >
          {spec.citation_id}
        </button>
      </figcaption>
      <div className="h-72 w-full">
        <ResponsiveContainer width="100%" height="100%">
          {spec.type === "pie" ? (
            <PieChart>
              <Tooltip formatter={(v) => full.format(Number(v))} />
              <Legend />
              <Pie data={data} dataKey={spec.series[0].key} nameKey={spec.x_key} outerRadius="75%" label>
                {data.map((_, i) => (
                  <Cell key={i} fill={COLORS[i % COLORS.length]} />
                ))}
              </Pie>
            </PieChart>
          ) : spec.type === "line" ? (
            <LineChart data={data} margin={{ top: 8, right: 16, bottom: 24, left: 16 }}>
              <CartesianGrid strokeDasharray="3 3" className="stroke-border" />
              <XAxis dataKey={spec.x_key} label={axisLabel(spec.x_label, "x")} tick={{ fontSize: 11 }} />
              <YAxis tickFormatter={(v) => compact.format(v)} label={axisLabel(spec.y_label, "y")} tick={{ fontSize: 11 }} />
              <Tooltip formatter={(v) => full.format(Number(v))} />
              {spec.series.length > 1 && <Legend />}
              {spec.series.map((s, i) => (
                <Line key={s.key} dataKey={s.key} name={s.label} stroke={COLORS[i % COLORS.length]} strokeWidth={2} dot />
              ))}
            </LineChart>
          ) : (
            <BarChart data={data} margin={{ top: 8, right: 16, bottom: 24, left: 16 }}>
              <CartesianGrid strokeDasharray="3 3" className="stroke-border" vertical={false} />
              <XAxis dataKey={spec.x_key} label={axisLabel(spec.x_label, "x")} tick={{ fontSize: 11 }} interval={0} />
              <YAxis tickFormatter={(v) => compact.format(v)} label={axisLabel(spec.y_label, "y")} tick={{ fontSize: 11 }} />
              <Tooltip formatter={(v) => full.format(Number(v))} />
              {spec.series.length > 1 && <Legend />}
              {spec.series.map((s, i) => (
                <Bar key={s.key} dataKey={s.key} name={s.label} fill={COLORS[i % COLORS.length]} radius={[3, 3, 0, 0]} />
              ))}
            </BarChart>
          )}
        </ResponsiveContainer>
      </div>
    </figure>
  );
}
