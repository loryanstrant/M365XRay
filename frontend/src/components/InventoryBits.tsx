import { useState, type ReactNode } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, Legend, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import ChartCard from "./ChartCard";
import ChartTooltip from "./ChartTooltip";
import { Donut, Segmented } from "./Charts";
import { CHART_COLORS } from "./chartTheme";
import DataTable, { type Column } from "./DataTable";

// Small shared pieces for the Power BI and Power Platform pages: tabs, a chart card with a
// "Show as table" view, and links to people. Status is always a shape plus a word.

export function NotCollected() {
  return <span className="text-slate-400 dark:text-slate-500">Not collected</span>;
}

/** A count that may be unknown. Unknown is not zero. */
export function Count({ value }: { value: number | null | undefined }) {
  return value === null || value === undefined ? <NotCollected /> : <span className="tabular-nums">{value.toLocaleString()}</span>;
}

export function Dash() {
  return <span className="text-slate-400 dark:text-slate-500">—</span>;
}

/** A person: linked when matched to an Entra ID user, else shown as given with a note. */
export function PersonLink({ objectId, name, upn }: { objectId?: string | null; name?: string | null; upn?: string | null }) {
  const label = name || upn || objectId || null;
  if (objectId && label) {
    return (
      <Link to={`/users/${objectId}`} className="text-brand-700 hover:underline dark:text-brand-300" title={upn ?? undefined}>
        {label}
      </Link>
    );
  }
  if (!label) return <Dash />;
  return (
    <span className="text-slate-600 dark:text-slate-300">
      {label} <span className="text-xs text-amber-700 dark:text-amber-400">(not matched)</span>
    </span>
  );
}

export function TabBar<T extends string>({
  tabs,
  active,
  onChange,
  label,
}: {
  tabs: { id: T; label: string; count?: number | null }[];
  active: T;
  onChange: (id: T) => void;
  label: string;
}) {
  return (
    <div role="tablist" aria-label={label} className="flex flex-wrap gap-1 border-b border-slate-200 dark:border-slate-700">
      {tabs.map((t) => (
        <button
          key={t.id}
          type="button"
          role="tab"
          aria-selected={active === t.id}
          onClick={() => onChange(t.id)}
          className={`-mb-px border-b-2 px-3 py-2 text-sm font-medium transition-colors ${
            active === t.id
              ? "border-brand-600 text-brand-700 dark:border-brand-400 dark:text-brand-300"
              : "border-transparent text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-100"
          }`}
        >
          {t.label}
          {t.count !== undefined && t.count !== null && (
            <span className="ml-1.5 rounded-full bg-slate-100 px-1.5 py-0.5 text-xs tabular-nums text-slate-600 dark:bg-slate-700 dark:text-slate-300">
              {t.count.toLocaleString()}
            </span>
          )}
        </button>
      ))}
    </div>
  );
}

export interface ChartRow {
  key: string;
  name: string;
  /** One value per series. */
  values: number[];
  /** Where a click goes. */
  href?: string;
  onPick?: () => void;
}

function RowName({ row }: { row: ChartRow }) {
  if (row.onPick) {
    return (
      <button type="button" onClick={row.onPick} className="text-left text-brand-700 hover:underline dark:text-brand-300">
        {row.name}
      </button>
    );
  }
  if (row.href) {
    return (
      <Link to={row.href} className="text-brand-700 hover:underline dark:text-brand-300">
        {row.name}
      </Link>
    );
  }
  return <>{row.name}</>;
}

function ChartTable({ rows, series }: { rows: ChartRow[]; series: string[] }) {
  const columns: Column<ChartRow>[] = [
    { key: "name", header: "Name", accessor: (r) => r.name, render: (r) => <RowName row={r} /> },
    ...series.map(
      (s, i): Column<ChartRow> => ({
        key: `s${i}`,
        header: s,
        type: "number",
        align: "right",
        accessor: (r) => r.values[i] ?? 0,
        render: (r) => (r.values[i] ?? 0).toLocaleString(),
      }),
    ),
  ];
  return (
    <div className="-mx-5">
      <DataTable columns={columns} rows={rows} getRowKey={(r) => r.key} searchPlaceholder="Filter rows" emptyMessage="Nothing to show." />
    </div>
  );
}

function ViewToggle({ view, onChange }: { view: "chart" | "table"; onChange: (v: "chart" | "table") => void }) {
  return (
    <Segmented
      label="Chart or table"
      value={view}
      onChange={onChange}
      options={[
        { value: "chart", label: "Chart" },
        { value: "table", label: "Show as table" },
      ]}
    />
  );
}

/** A horizontal bar chart (stacked when there is more than one series) with a table view of the same numbers. */
export function BarChartCard({
  title,
  subtitle,
  info,
  rows,
  series,
  emptyText = "Nothing to show yet.",
  className,
}: {
  title: string;
  subtitle?: string;
  info?: string;
  rows: ChartRow[];
  series: string[];
  emptyText?: string;
  className?: string;
}) {
  const [view, setView] = useState<"chart" | "table">("chart");
  const navigate = useNavigate();
  const data = rows.map((r) => {
    const d: Record<string, string | number> = { key: r.key, name: r.name };
    series.forEach((_, i) => {
      d[`s${i}`] = r.values[i] ?? 0;
    });
    return d;
  });
  const stacked = series.length > 1;
  const pick = (key?: string) => {
    const r = rows.find((x) => x.key === key);
    if (!r) return;
    if (r.onPick) r.onPick();
    else if (r.href) navigate(r.href);
  };
  return (
    <ChartCard title={title} subtitle={subtitle} info={info} className={className} action={rows.length > 0 ? <ViewToggle view={view} onChange={setView} /> : undefined}>
      {rows.length === 0 ? (
        <p className="text-sm text-slate-500 dark:text-slate-400">{emptyText}</p>
      ) : view === "table" ? (
        <ChartTable rows={rows} series={series} />
      ) : (
        <div style={{ height: Math.max(160, rows.length * 30 + (stacked ? 50 : 20)) }}>
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data} layout="vertical" margin={{ top: 0, right: 40, bottom: 0, left: 8 }}>
              <CartesianGrid horizontal={false} strokeOpacity={0.15} />
              <XAxis type="number" allowDecimals={false} tick={{ fontSize: 11, fill: "currentColor" }} className="text-slate-400" />
              <YAxis
                type="category"
                dataKey="name"
                width={150}
                tick={{ fontSize: 12, fill: "currentColor" }}
                className="text-slate-600 dark:text-slate-300"
                tickFormatter={(v: string) => (v.length > 22 ? `${v.slice(0, 21)}…` : v)}
              />
              <Tooltip content={<ChartTooltip />} cursor={{ fillOpacity: 0.06 }} />
              {stacked && <Legend />}
              {series.map((s, i) => (
                <Bar
                  key={s}
                  dataKey={`s${i}`}
                  name={s}
                  stackId={stacked ? "a" : undefined}
                  fill={CHART_COLORS[i % CHART_COLORS.length]}
                  radius={stacked ? undefined : [0, 4, 4, 0]}
                  isAnimationActive={false}
                  cursor={rows.some((r) => r.onPick || r.href) ? "pointer" : undefined}
                  onClick={(d: { key?: string }) => pick(d?.key)}
                >
                  {!stacked && <LabelList dataKey={`s${i}`} position="right" className="fill-slate-600 text-xs dark:fill-slate-300" />}
                </Bar>
              ))}
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
    </ChartCard>
  );
}

/** A donut with a table view; in the table, each name drills through where a target is set. */
export function DonutChartCard({
  title,
  subtitle,
  info,
  rows,
  valueLabel,
  emptyText = "Nothing to show yet.",
}: {
  title: string;
  subtitle?: string;
  info?: string;
  rows: ChartRow[];
  valueLabel: string;
  emptyText?: string;
}) {
  const [view, setView] = useState<"chart" | "table">("chart");
  const total = rows.reduce((sum, r) => sum + (r.values[0] ?? 0), 0);
  return (
    <ChartCard title={title} subtitle={subtitle} info={info} action={rows.length > 0 ? <ViewToggle view={view} onChange={setView} /> : undefined}>
      {rows.length === 0 || total === 0 ? (
        <p className="text-sm text-slate-500 dark:text-slate-400">{emptyText}</p>
      ) : view === "table" ? (
        <ChartTable rows={rows} series={[valueLabel]} />
      ) : (
        <Donut slices={rows.map((r) => ({ name: r.name, value: r.values[0] ?? 0 }))} centre={total.toLocaleString()} centreLabel={valueLabel} />
      )}
    </ChartCard>
  );
}

/** Title-case a snake_case or camelCase key for display. */
export function humanise(key: string | null | undefined): string {
  if (!key) return "—";
  const s = key
    .replace(/([a-z])([A-Z])/g, "$1 $2")
    .replace(/_/g, " ")
    .toLowerCase();
  return s.charAt(0).toUpperCase() + s.slice(1);
}

export function Section({ children }: { children: ReactNode }) {
  return <div className="space-y-6">{children}</div>;
}
