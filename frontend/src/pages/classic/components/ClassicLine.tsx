import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import ChartCard from "../../../components/ChartCard";
import ChartTooltip from "../../../components/ChartTooltip";
import { CHART_COLORS } from "../../../components/chartTheme";
import EmptyState from "../../../components/EmptyState";

/**
 * Line chart over time (or any ordered x). `data` rows carry the x value under
 * `xKey` and one numeric field per series. Two or more points are needed to
 * draw a line; fewer shows a short "not enough history" note.
 */
export default function ClassicLine({
  title,
  subtitle,
  info,
  data,
  xKey,
  series,
  height = 240,
  className = "col-span-12 md:col-span-6",
}: {
  title: string;
  subtitle?: string;
  info?: string;
  data: Record<string, string | number | null>[];
  xKey: string;
  series: { key: string; name: string }[];
  height?: number;
  className?: string;
}) {
  return (
    <ChartCard title={title} subtitle={subtitle} info={info} className={className}>
      {data.length < 2 ? (
        <EmptyState title="Not enough history yet">A trend needs two or more collection runs.</EmptyState>
      ) : (
        <div style={{ height }}>
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={data} margin={{ top: 8, right: 16, bottom: 0, left: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="currentColor" className="text-slate-200 dark:text-slate-700" />
              <XAxis dataKey={xKey} tick={{ fontSize: 11, fill: "currentColor" }} className="text-slate-500 dark:text-slate-400" />
              <YAxis allowDecimals={false} width={48} tick={{ fontSize: 11, fill: "currentColor" }} className="text-slate-500 dark:text-slate-400" />
              <Tooltip content={<ChartTooltip />} />
              {series.length > 1 && <Legend wrapperStyle={{ fontSize: 12 }} />}
              {series.map((s, i) => (
                <Line
                  key={s.key}
                  type="monotone"
                  dataKey={s.key}
                  name={s.name}
                  stroke={CHART_COLORS[i % CHART_COLORS.length]}
                  strokeWidth={2}
                  strokeDasharray={i > 0 ? "5 3" : undefined}
                  dot={{ r: 2 }}
                  isAnimationActive={false}
                />
              ))}
            </LineChart>
          </ResponsiveContainer>
        </div>
      )}
    </ChartCard>
  );
}
