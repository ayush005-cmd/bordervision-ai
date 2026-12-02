// Theme-aware chart wrappers. Colours are CSS variables, so charts re-colour instantly on theme change.
import { Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, Legend, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { BarChart3 } from "lucide-react";
import { EmptyState } from "./ui";

export const CHART_COLORS = Array.from({ length: 8 }, (_, i) => `var(--chart-${i + 1})`);
export const colorAt = (i) => CHART_COLORS[i % CHART_COLORS.length];

const axisTick = { fill: "var(--muted)", fontSize: 11 };
const tooltipStyle = {
  contentStyle: { background: "var(--elevated)", border: "1px solid var(--line-strong)", borderRadius: "var(--radius-md)", color: "var(--fg)", fontSize: 12, boxShadow: "var(--shadow-md)" },
  labelStyle: { color: "var(--fg2)" }, itemStyle: { color: "var(--fg)" }, cursor: { fill: "color-mix(in oklab, var(--fg) 7%, transparent)" },
};

export function ChartEmpty({ message = "No data yet." }) {
  return <EmptyState icon={BarChart3} title={message} className="py-8" />;
}

/** Legend rendered as real DOM (also readable by screen readers and tests). */
export function ValueLegend({ items }) {
  return (
    <ul className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-xs text-fg2" data-testid="chart-legend">
      {items.map((it, i) => (
        <li key={it.name} className="flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-sm" style={{ background: it.color || colorAt(i) }} aria-hidden="true" />
          <span>{it.name}</span>
          <span className="tabular font-medium text-fg">{it.value}</span>
        </li>
      ))}
    </ul>
  );
}

export function BarsChart({ data, xKey = "name", series, height = 220, stacked = false, horizontal = false, legend = true }) {
  if (!data?.length || data.every((d) => series.every((s) => !d[s.key]))) return <ChartEmpty />;
  return (
    <div>
      <ResponsiveContainer width="100%" height={height} initialDimension={{ width: 480, height }}>
        <BarChart data={data} layout={horizontal ? "vertical" : "horizontal"} margin={{ top: 6, right: 8, left: -12, bottom: 0 }}>
          <CartesianGrid stroke="var(--line)" strokeDasharray="3 3" vertical={horizontal} horizontal={!horizontal} />
          {horizontal ? (<><XAxis type="number" tick={axisTick} stroke="var(--line)" allowDecimals={false} /><YAxis type="category" dataKey={xKey} tick={axisTick} stroke="var(--line)" width={90} /></>)
            : (<><XAxis dataKey={xKey} tick={axisTick} stroke="var(--line)" interval="preserveStartEnd" /><YAxis tick={axisTick} stroke="var(--line)" allowDecimals={false} /></>)}
          <Tooltip {...tooltipStyle} />
          {series.map((s, i) => (
            <Bar key={s.key} dataKey={s.key} name={s.label} stackId={stacked ? "a" : undefined} fill={s.color || colorAt(i)} radius={stacked ? 0 : [3, 3, 0, 0]} maxBarSize={64} isAnimationActive={false} />
          ))}
          {legend && series.length > 1 && <Legend wrapperStyle={{ fontSize: 12, color: "var(--fg2)" }} />}
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

export function DonutChart({ data, height = 200 }) {
  const rows = (data || []).filter((d) => d.value > 0);
  if (!rows.length) return <ChartEmpty />;
  return (
    <div>
      <ResponsiveContainer width="100%" height={height} initialDimension={{ width: 300, height }}>
        <PieChart>
          <Tooltip {...tooltipStyle} />
          <Pie data={rows} dataKey="value" nameKey="name" innerRadius="58%" outerRadius="86%" paddingAngle={2} stroke="var(--surface)" isAnimationActive={false}>
            {rows.map((r, i) => <Cell key={r.name} fill={r.color || colorAt(i)} />)}
          </Pie>
        </PieChart>
      </ResponsiveContainer>
      <ValueLegend items={rows} />
    </div>
  );
}

export function TrendChart({ data, xKey = "x", series, height = 220, unit }) {
  if (!data?.length) return <ChartEmpty />;
  return (
    <ResponsiveContainer width="100%" height={height} initialDimension={{ width: 480, height }}>
      <AreaChart data={data} margin={{ top: 6, right: 8, left: -12, bottom: 0 }}>
        <defs>
          {series.map((s, i) => (
            <linearGradient key={s.key} id={`grad-${s.key}`} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={s.color || colorAt(i)} stopOpacity={0.4} />
              <stop offset="100%" stopColor={s.color || colorAt(i)} stopOpacity={0.02} />
            </linearGradient>
          ))}
        </defs>
        <CartesianGrid stroke="var(--line)" strokeDasharray="3 3" vertical={false} />
        <XAxis dataKey={xKey} tick={axisTick} stroke="var(--line)" interval="preserveStartEnd" />
        <YAxis tick={axisTick} stroke="var(--line)" allowDecimals={false} unit={unit} />
        <Tooltip {...tooltipStyle} />
        {series.map((s, i) => (
          <Area key={s.key} type="monotone" dataKey={s.key} name={s.label} stroke={s.color || colorAt(i)} strokeWidth={2} fill={`url(#grad-${s.key})`} isAnimationActive={false} />
        ))}
        {series.length > 1 && <Legend wrapperStyle={{ fontSize: 12, color: "var(--fg2)" }} />}
      </AreaChart>
    </ResponsiveContainer>
  );
}
