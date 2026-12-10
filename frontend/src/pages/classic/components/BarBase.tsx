import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import ChartCard from "../../../components/ChartCard";
import ChartTooltip from "../../../components/ChartTooltip";
import { CHART_COLORS } from "../../../components/chartTheme";
import EmptyState from "../../../components/EmptyState";
import { toggleOnly, useSlicer } from "./useSlicer";

export interface ClassicDatum {
  name: string;
  value: number;
}

export interface ClassicChartProps {
  title: string;
  subtitle?: string;
  info?: string;
  data: ClassicDatum[];
  /**
   * Query parameter of the slicer a click on a bar or slice sets (click again
   * to clear). Use the same key as a <Slicer param=...> so the whole page
   * cross-filters. Omit for a chart that is not clickable.
   */
  slicer?: string;
  /** Name for the value in the tooltip, e.g. "Users". */
  valueLabel?: string;
  /** Pixel height of the plot. */
  height?: number;
  className?: string;
}

const AXIS = { fontSize: 11, fill: "currentColor" } as const;
const AXIS_CLASS = "text-slate-500 dark:text-slate-400";

/** Shared by ClassicBar (horizontal) and ClassicColumn (vertical). */
export default function BarBase({
  title,
  subtitle,
  info,
  data,
  slicer,
  valueLabel = "Count",
  height,
  className = "col-span-12 md:col-span-6",
  horizontal,
}: ClassicChartProps & { horizontal: boolean }) {
  const [selected, setSelected] = useSlicer(slicer ?? "__none__");
  // Bar charts read best largest first; the caller decides the order otherwise.
  const rows = data;
  const plotHeight = height ?? (horizontal ? Math.max(180, rows.length * 28 + 30) : 260);
  const dim = (name: string) => slicer && selected.length > 0 && !selected.includes(name);

  return (
    <ChartCard title={title} subtitle={subtitle} info={info} className={className}>
      {rows.length === 0 ? (
        <EmptyState title="Nothing to show">No rows match the current slicers.</EmptyState>
      ) : (
        <div style={{ height: plotHeight }}>
          <ResponsiveContainer width="100%" height="100%">
            <BarChart
              data={rows}
              layout={horizontal ? "vertical" : "horizontal"}
              margin={{ top: 8, right: 16, bottom: 0, left: 0 }}
            >
              <CartesianGrid strokeDasharray="3 3" stroke="currentColor" className="text-slate-200 dark:text-slate-700" />
              {horizontal ? (
                <>
                  <XAxis type="number" allowDecimals={false} tick={AXIS} className={AXIS_CLASS} />
                  <YAxis type="category" dataKey="name" width={130} interval={0} tick={AXIS} className={AXIS_CLASS} />
                </>
              ) : (
                <>
                  <XAxis dataKey="name" interval={0} tick={AXIS} className={AXIS_CLASS} />
                  <YAxis allowDecimals={false} width={48} tick={AXIS} className={AXIS_CLASS} />
                </>
              )}
              <Tooltip content={<ChartTooltip />} cursor={{ fill: "rgba(148,163,184,0.12)" }} />
              <Bar
                dataKey="value"
                name={valueLabel}
                radius={horizontal ? [0, 4, 4, 0] : [4, 4, 0, 0]}
                isAnimationActive={false}
                cursor={slicer ? "pointer" : undefined}
                onClick={slicer ? (d: ClassicDatum) => setSelected(toggleOnly(selected, d.name)) : undefined}
              >
                {rows.map((r) => (
                  <Cell key={r.name} fill={CHART_COLORS[0]} fillOpacity={dim(r.name) ? 0.3 : 1} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
    </ChartCard>
  );
}
