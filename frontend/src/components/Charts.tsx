import { Link, useNavigate } from "react-router-dom";
import { Cell, Pie, PieChart, PolarAngleAxis, PolarGrid, PolarRadiusAxis, Radar, RadarChart, RadialBar, RadialBarChart, ResponsiveContainer, Tooltip } from "recharts";
import ChartTooltip from "./ChartTooltip";
import { CHART_COLORS } from "./chartTheme";

export interface Slice {
  name: string;
  value: number;
  /** Where the slice (and its legend entry) drills to, e.g. a filtered list. */
  to?: string;
}

/** Keep the largest slices and fold the rest into "Other", so a donut stays readable. */
export function topSlices(slices: Slice[], keep = 6): Slice[] {
  const sorted = [...slices].filter((s) => s.value > 0).sort((a, b) => b.value - a.value);
  if (sorted.length <= keep) return sorted;
  const rest = sorted.slice(keep - 1).reduce((sum, s) => sum + s.value, 0);
  return [...sorted.slice(0, keep - 1), { name: "Other", value: rest }];
}

/**
 * A donut with its legend beside it. The legend carries each slice's share as a
 * number, so the chart never relies on colour alone.
 */
export function Donut({
  slices,
  height = 170,
  centre,
  centreLabel,
  colors = CHART_COLORS,
}: {
  slices: Slice[];
  height?: number;
  /** Big figure in the hole, e.g. the total. */
  centre?: string;
  centreLabel?: string;
  colors?: string[];
}) {
  const navigate = useNavigate();
  const total = slices.reduce((sum, s) => sum + s.value, 0);
  if (total === 0) {
    return <p className="text-sm text-slate-500 dark:text-slate-400">Nothing in this period yet.</p>;
  }
  return (
    <div className="flex flex-col items-center gap-4 py-2 sm:flex-row">
      <div className="relative shrink-0" style={{ height, width: height }}>
        <ResponsiveContainer width="100%" height="100%">
          <PieChart>
            <Pie
              data={slices}
              dataKey="value"
              nameKey="name"
              innerRadius="62%"
              outerRadius="95%"
              paddingAngle={slices.length > 1 ? 2 : 0}
              stroke="none"
              isAnimationActive={false}
              onClick={(_, i) => {
                const to = slices[i]?.to;
                if (to) navigate(to);
              }}
            >
              {slices.map((s, i) => (
                <Cell key={s.name} fill={colors[i % colors.length]} style={s.to ? { cursor: "pointer" } : undefined} />
              ))}
            </Pie>
            <Tooltip content={<ChartTooltip />} />
          </PieChart>
        </ResponsiveContainer>
        {centre && (
          <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center">
            <div className="text-xl font-bold tabular-nums text-slate-800 dark:text-slate-100">{centre}</div>
            {centreLabel && <div className="text-[11px] text-slate-400 dark:text-slate-500">{centreLabel}</div>}
          </div>
        )}
      </div>
      <ul className="w-full min-w-0 space-y-1.5 text-sm">
        {slices.map((s, i) => (
          <li key={s.name} className="flex items-start gap-2">
            <span className="mt-1 h-2.5 w-2.5 shrink-0 rounded-sm" style={{ backgroundColor: colors[i % colors.length] }} aria-hidden />
            <span className="min-w-0 flex-1 break-words leading-snug text-slate-700 dark:text-slate-200">
              {s.to ? (
                <Link to={s.to} className="text-brand-700 hover:underline dark:text-brand-400">
                  {s.name}
                </Link>
              ) : (
                s.name
              )}
            </span>
            <span className="shrink-0 tabular-nums text-slate-500 dark:text-slate-400">
              {Math.round((100 * s.value) / total)}%
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** A spider chart on a 0–10 scale, e.g. the seven levers of a good brief. */
export function ScoreRadar({
  points,
  height = 260,
  name = "Average",
}: {
  points: { axis: string; value: number | null }[];
  height?: number;
  name?: string;
}) {
  if (points.every((p) => p.value == null)) {
    return <p className="text-sm text-slate-500 dark:text-slate-400">No scored briefs in this period yet.</p>;
  }
  const data = points.map((p) => ({ axis: p.axis, value: p.value == null ? 0 : Math.round(p.value * 10) / 10 }));
  return (
    <ResponsiveContainer width="100%" height={height}>
      <RadarChart data={data} outerRadius="72%">
        <PolarGrid stroke="#e2e8f0" />
        <PolarAngleAxis dataKey="axis" tick={{ fontSize: 11, fill: "#64748b" }} />
        <PolarRadiusAxis domain={[0, 10]} tickCount={6} tick={{ fontSize: 9, fill: "#94a3b8" }} axisLine={false} />
        <Radar name={name} dataKey="value" stroke={CHART_COLORS[0]} fill={CHART_COLORS[0]} fillOpacity={0.25} strokeWidth={2} isAnimationActive={false} />
        <Tooltip content={<ChartTooltip />} />
      </RadarChart>
    </ResponsiveContainer>
  );
}

/** A spider chart of percentages, e.g. adoption by department. */
export function PercentRadar({
  points,
  height = 260,
  name,
}: {
  points: { axis: string; value: number | null }[];
  height?: number;
  name: string;
}) {
  const data = points.map((p) => ({ axis: p.axis, value: p.value == null ? 0 : Math.round(p.value) }));
  return (
    <ResponsiveContainer width="100%" height={height}>
      <RadarChart data={data} outerRadius="70%">
        <PolarGrid stroke="#e2e8f0" />
        <PolarAngleAxis dataKey="axis" tick={{ fontSize: 11, fill: "#64748b" }} />
        <PolarRadiusAxis domain={[0, 100]} tickCount={5} tick={{ fontSize: 9, fill: "#94a3b8" }} axisLine={false} tickFormatter={(v: number) => `${v}%`} />
        <Radar name={name} dataKey="value" stroke={CHART_COLORS[1]} fill={CHART_COLORS[1]} fillOpacity={0.25} strokeWidth={2} isAnimationActive={false} />
        <Tooltip content={<ChartTooltip />} />
      </RadarChart>
    </ResponsiveContainer>
  );
}

/** A single-value gauge: a share of 100, e.g. adoption. */
export function Gauge({
  value,
  label,
  detail,
  height = 220,
}: {
  value: number | null;
  label: string;
  detail?: string;
  height?: number;
}) {
  const v = value == null ? 0 : Math.max(0, Math.min(100, value));
  return (
    <div className="relative" style={{ height }}>
      <ResponsiveContainer width="100%" height="100%">
        <RadialBarChart
          innerRadius="72%"
          outerRadius="100%"
          startAngle={210}
          endAngle={-30}
          data={[{ name: label, value: v, fill: CHART_COLORS[0] }]}
        >
          <PolarAngleAxis type="number" domain={[0, 100]} tick={false} />
          <RadialBar dataKey="value" background={{ fill: "#e2e8f0" }} cornerRadius={8} isAnimationActive={false} />
        </RadialBarChart>
      </ResponsiveContainer>
      <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center">
        <div className="text-3xl font-bold tabular-nums text-slate-800 dark:text-slate-100">
          {value == null ? "—" : `${Math.round(value)}%`}
        </div>
        <div className="text-xs text-slate-500 dark:text-slate-400">{label}</div>
        {detail && <div className="mt-0.5 text-[11px] text-slate-400 dark:text-slate-500">{detail}</div>}
      </div>
    </div>
  );
}

/** A small segmented control for switching what a chart shows. */
export function Segmented<T extends string>({
  value,
  options,
  onChange,
  label,
}: {
  value: T;
  options: { value: T; label: string }[];
  onChange: (v: T) => void;
  label: string;
}) {
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex rounded-lg border border-slate-200 p-0.5 dark:border-slate-600">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          role="radio"
          aria-checked={value === o.value}
          onClick={() => onChange(o.value)}
          className={`rounded-md px-2.5 py-1 text-xs font-medium transition-colors ${
            value === o.value
              ? "bg-brand-600 text-white"
              : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-700"
          }`}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}
