import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip } from "recharts";
import ChartCard from "../../../components/ChartCard";
import ChartTooltip from "../../../components/ChartTooltip";
import { CHART_COLORS } from "../../../components/chartTheme";
import EmptyState from "../../../components/EmptyState";
import type { ClassicChartProps } from "./BarBase";
import { toggleOnly, useSlicer } from "./useSlicer";

/**
 * Donut with a legend that carries each share as a number (never colour alone).
 * A click on a slice or legend row can set a slicer. Keep to about six slices.
 */
export default function ClassicDonut({
  title,
  subtitle,
  info,
  data,
  slicer,
  valueLabel = "Count",
  height = 180,
  className = "col-span-12 md:col-span-6",
  centre,
  centreLabel,
}: ClassicChartProps & { centre?: string; centreLabel?: string }) {
  const [selected, setSelected] = useSlicer(slicer ?? "__none__");
  const total = data.reduce((sum, d) => sum + d.value, 0);
  const pick = (name: string) => slicer && setSelected(toggleOnly(selected, name));
  const dim = (name: string) => !!slicer && selected.length > 0 && !selected.includes(name);

  return (
    <ChartCard title={title} subtitle={subtitle} info={info} className={className}>
      {total === 0 ? (
        <EmptyState title="Nothing to show">No rows match the current slicers.</EmptyState>
      ) : (
        <div className="flex flex-col items-center gap-4 sm:flex-row">
          <div className="relative shrink-0" style={{ height, width: height }}>
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie
                  data={data}
                  dataKey="value"
                  nameKey="name"
                  name={valueLabel}
                  innerRadius="62%"
                  outerRadius="95%"
                  paddingAngle={data.length > 1 ? 2 : 0}
                  stroke="none"
                  isAnimationActive={false}
                  cursor={slicer ? "pointer" : undefined}
                  onClick={(d: { name: string }) => pick(d.name)}
                >
                  {data.map((d, i) => (
                    <Cell key={d.name} fill={CHART_COLORS[i % CHART_COLORS.length]} fillOpacity={dim(d.name) ? 0.3 : 1} />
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
            {data.map((d, i) => (
              <li key={d.name}>
                <button
                  type="button"
                  disabled={!slicer}
                  onClick={() => pick(d.name)}
                  className={`flex w-full items-start gap-2 text-left ${dim(d.name) ? "opacity-50" : ""}`}
                >
                  <span
                    className="mt-1 h-2.5 w-2.5 shrink-0 rounded-sm"
                    style={{ backgroundColor: CHART_COLORS[i % CHART_COLORS.length] }}
                    aria-hidden
                  />
                  <span className="min-w-0 flex-1 break-words leading-snug text-slate-700 dark:text-slate-200">{d.name}</span>
                  <span className="shrink-0 tabular-nums text-slate-500 dark:text-slate-400">
                    {d.value.toLocaleString()} ({Math.round((100 * d.value) / total)}%)
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </ChartCard>
  );
}
