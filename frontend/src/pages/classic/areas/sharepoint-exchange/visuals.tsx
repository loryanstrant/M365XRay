// Local visuals the shared classic components don't have: treemap, 100% stacked bars, hub tree.
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, Treemap, XAxis, YAxis } from "recharts";
import ChartCard from "../../../../components/ChartCard";
import ChartTooltip from "../../../../components/ChartTooltip";
import { CHART_COLORS } from "../../../../components/chartTheme";
import EmptyState from "../../../../components/EmptyState";
import { toggleOnly, useSlicer } from "../../components/useSlicer";

export interface TreeDatum {
  name: string;
  value: number;
}

interface CellProps {
  x?: number;
  y?: number;
  width?: number;
  height?: number;
  index?: number;
  name?: string;
  value?: number;
}

/** Area proportional to value. A click can set a slicer, like the other classic charts. */
export function ClassicTreemap({
  title,
  subtitle,
  info,
  data,
  slicer,
  unit = "GB",
  height = 320,
  className = "col-span-12 md:col-span-6",
}: {
  title: string;
  subtitle?: string;
  info?: string;
  data: TreeDatum[];
  slicer?: string;
  unit?: string;
  height?: number;
  className?: string;
}) {
  const [selected, setSelected] = useSlicer(slicer ?? "__none__");
  const rows = data.filter((d) => d.value > 0);
  const Cell = ({ x = 0, y = 0, width = 0, height: h = 0, index = 0, name = "", value = 0 }: CellProps) => {
    const dim = !!slicer && selected.length > 0 && !selected.includes(name);
    return (
      <g onClick={() => slicer && setSelected(toggleOnly(selected, name))} style={{ cursor: slicer ? "pointer" : undefined }}>
        <rect
          x={x}
          y={y}
          width={width}
          height={h}
          fill={CHART_COLORS[index % CHART_COLORS.length]}
          fillOpacity={dim ? 0.3 : 1}
          stroke="#fff"
          strokeWidth={1}
        />
        {width > 70 && h > 30 && (
          <text x={x + 6} y={y + 18} fontSize={11} fill="#fff" style={{ pointerEvents: "none" }}>
            {name.length > Math.floor(width / 7) ? `${name.slice(0, Math.max(3, Math.floor(width / 7) - 1))}…` : name}
            {` · ${value.toLocaleString(undefined, { maximumFractionDigits: 1 })} ${unit}`}
          </text>
        )}
      </g>
    );
  };
  return (
    <ChartCard title={title} subtitle={subtitle} info={info} className={className}>
      {rows.length === 0 ? (
        <EmptyState title="Nothing to show">No rows with a size match the current slicers.</EmptyState>
      ) : (
        <div style={{ height }}>
          <ResponsiveContainer width="100%" height="100%">
            <Treemap
              data={rows.map((r) => ({ name: r.name, size: r.value }))}
              dataKey="size"
              nameKey="name"
              isAnimationActive={false}
              content={<Cell />}
            >
              <Tooltip content={<ChartTooltip />} />
            </Treemap>
          </ResponsiveContainer>
        </div>
      )}
    </ChartCard>
  );
}

export interface StackDatum {
  name: string;
  used: number;
  unused: number;
}

/** Each bar is 100%: used against unused (or any two shares). */
export function PercentStackedBars({
  title,
  subtitle,
  info,
  data,
  usedLabel = "Used (GB)",
  unusedLabel = "Unused (GB)",
  className = "col-span-12 md:col-span-6",
}: {
  title: string;
  subtitle?: string;
  info?: string;
  data: StackDatum[];
  usedLabel?: string;
  unusedLabel?: string;
  className?: string;
}) {
  return (
    <ChartCard title={title} subtitle={subtitle} info={info} className={className}>
      {data.length === 0 ? (
        <EmptyState title="Nothing to show">No sites with a quota match the current slicers.</EmptyState>
      ) : (
        <div style={{ height: Math.max(200, data.length * 28 + 50) }}>
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data} layout="vertical" stackOffset="expand" margin={{ top: 8, right: 16, bottom: 0, left: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="currentColor" className="text-slate-200 dark:text-slate-700" />
              <XAxis
                type="number"
                tickFormatter={(v: number) => `${Math.round(v * 100)}%`}
                tick={{ fontSize: 11, fill: "currentColor" }}
                className="text-slate-500 dark:text-slate-400"
              />
              <YAxis
                type="category"
                dataKey="name"
                width={130}
                interval={0}
                tick={{ fontSize: 11, fill: "currentColor" }}
                className="text-slate-500 dark:text-slate-400"
              />
              <Tooltip content={<ChartTooltip />} />
              <Legend wrapperStyle={{ fontSize: 12 }} />
              <Bar dataKey="used" name={usedLabel} stackId="s" fill={CHART_COLORS[0]} isAnimationActive={false} />
              <Bar dataKey="unused" name={unusedLabel} stackId="s" fill={CHART_COLORS[3 % CHART_COLORS.length]} fillOpacity={0.6} isAnimationActive={false} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
    </ChartCard>
  );
}

export interface TreeNode {
  name: string;
  detail?: string;
  children: { name: string; detail?: string }[];
}

/** A two-level expandable tree (hub, then its sites): the decomposition tree's intent. */
export function HubTree({
  title,
  subtitle,
  nodes,
  className = "col-span-12 lg:col-span-8",
}: {
  title: string;
  subtitle?: string;
  nodes: TreeNode[];
  className?: string;
}) {
  return (
    <ChartCard title={title} subtitle={subtitle} className={className}>
      {nodes.length === 0 ? (
        <EmptyState title="Nothing to show">No sites match the current slicers.</EmptyState>
      ) : (
        <ul className="max-h-[32rem] space-y-1 overflow-auto text-sm">
          {nodes.map((n) => (
            <li key={n.name}>
              <details>
                <summary className="cursor-pointer rounded px-2 py-1 font-medium text-slate-800 hover:bg-slate-50 dark:text-slate-100 dark:hover:bg-slate-800">
                  {n.name}
                  <span className="ml-2 text-xs font-normal text-slate-500 dark:text-slate-400">
                    {n.children.length.toLocaleString()} {n.children.length === 1 ? "site" : "sites"}
                    {n.detail ? ` · ${n.detail}` : ""}
                  </span>
                </summary>
                <ul className="ml-6 border-l border-slate-200 py-1 pl-3 dark:border-slate-700">
                  {n.children.map((c) => (
                    <li key={c.name} className="py-0.5 text-slate-700 dark:text-slate-200">
                      {c.name}
                      {c.detail && <span className="ml-2 text-xs text-slate-500 dark:text-slate-400">{c.detail}</span>}
                    </li>
                  ))}
                </ul>
              </details>
            </li>
          ))}
        </ul>
      )}
    </ChartCard>
  );
}
