import { Area, AreaChart, ResponsiveContainer, Tooltip, YAxis } from "recharts";
import type { TrendPoint } from "../api/types";
import { fmtDate } from "../lib/format";
import { CHART_COLORS } from "./chartTheme";

/** A small trend line for a KPI tile (issue #21), from run metrics.
 *
 *  Fewer than two points is not a trend, so it says so in words instead. The
 *  chart is decorative for screen readers; the label carries the change. */
export default function Sparkline({
  points,
  label,
  color = CHART_COLORS[0],
}: {
  points: TrendPoint[];
  label: string;
  color?: string;
}) {
  if (points.length < 2) {
    return (
      <div className="flex h-10 items-end text-xs text-slate-400 dark:text-slate-500">
        Trend appears after two runs
      </div>
    );
  }
  const first = points[0];
  const last = points[points.length - 1];
  const delta = last.value - first.value;
  const word = delta > 0 ? `▲ up ${delta}` : delta < 0 ? `▼ down ${-delta}` : "■ no change";
  const summary = `${label}: ${word} over ${points.length} runs since ${fmtDate(first.at)}`;
  const id = `spark-${label.replace(/[^a-z0-9]/gi, "")}`;
  return (
    <div title={summary}>
      <div className="h-10" aria-hidden>
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={points} margin={{ top: 2, right: 0, bottom: 0, left: 0 }}>
            <defs>
              <linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor={color} stopOpacity={0.35} />
                <stop offset="100%" stopColor={color} stopOpacity={0} />
              </linearGradient>
            </defs>
            <YAxis hide domain={["dataMin", "dataMax"]} />
            <Tooltip
              cursor={false}
              content={({ active, payload }) => {
                if (!active || !payload?.length) return null;
                const p = payload[0].payload as TrendPoint;
                return (
                  <div className="rounded border border-slate-200 bg-white px-2 py-1 text-xs text-slate-700 shadow dark:border-slate-600 dark:bg-slate-800 dark:text-slate-200">
                    {fmtDate(p.at)}: <span className="font-semibold">{p.value.toLocaleString()}</span>
                  </div>
                );
              }}
            />
            <Area
              type="monotone"
              dataKey="value"
              stroke={color}
              strokeWidth={2}
              fill={`url(#${id})`}
              isAnimationActive={false}
              dot={false}
            />
          </AreaChart>
        </ResponsiveContainer>
      </div>
      <div className="mt-1 text-xs text-slate-500 dark:text-slate-400">
        <span className="sr-only">{summary}</span>
        <span aria-hidden>
          {word} · {points.length} runs
        </span>
      </div>
    </div>
  );
}
