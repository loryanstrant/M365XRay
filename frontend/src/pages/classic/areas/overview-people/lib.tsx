// Shared helpers for the overview and people pages: data hooks, formatting and the
// two bits of chart the shared classic components do not cover (a stacked bar).
import { useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, ApiError } from "../../../../api/client";
import ChartCard from "../../../../components/ChartCard";
import ChartTooltip from "../../../../components/ChartTooltip";
import { CHART_COLORS } from "../../../../components/chartTheme";
import EmptyState from "../../../../components/EmptyState";

export const BASE = "/api/classic/overview-people";

export interface Fetched<T> {
  data: T | null;
  /** The message, when the call failed. */
  error: string | null;
  /** 403 and 404 mean "not for you" or "not there", which a page may explain rather than fail on. */
  status: number | null;
  loading: boolean;
}

/** GET a path (null skips the call). Re-fetches when the path changes. */
export function useApi<T>(path: string | null): Fetched<T> {
  const [state, setState] = useState<Fetched<T>>({ data: null, error: null, status: null, loading: path !== null });
  useEffect(() => {
    if (path === null) {
      setState({ data: null, error: null, status: null, loading: false });
      return;
    }
    let live = true;
    setState((s) => ({ ...s, loading: true, error: null, status: null }));
    api<T>(path)
      .then((data) => live && setState({ data, error: null, status: 200, loading: false }))
      .catch((e) => {
        if (!live) return;
        const status = e instanceof ApiError ? e.status : null;
        setState({ data: null, error: e instanceof Error ? e.message : "Couldn't load this", status, loading: false });
      });
    return () => {
      live = false;
    };
  }, [path]);
  return state;
}

interface Paged<Row> {
  items: Row[];
  total: number;
}

/** Every page of a paged list, up to `maxPages` (the page says when it is a sample). */
export function useAllPages<Row>(path: string | null, pageSize: number, maxPages = 10) {
  const [state, setState] = useState<{ rows: Row[]; total: number; loading: boolean; error: string | null; status: number | null }>(
    { rows: [], total: 0, loading: path !== null, error: null, status: null },
  );
  useEffect(() => {
    if (path === null) return;
    let live = true;
    setState({ rows: [], total: 0, loading: true, error: null, status: null });
    (async () => {
      const rows: Row[] = [];
      let total = 0;
      for (let page = 1; page <= maxPages; page++) {
        const sep = path.includes("?") ? "&" : "?";
        const res = await api<Paged<Row>>(`${path}${sep}page=${page}&page_size=${pageSize}`);
        rows.push(...res.items);
        total = res.total;
        if (rows.length >= total || res.items.length === 0) break;
      }
      if (live) setState({ rows, total, loading: false, error: null, status: 200 });
    })().catch((e) => {
      if (!live) return;
      setState({
        rows: [], total: 0, loading: false, status: e instanceof ApiError ? e.status : null,
        error: e instanceof Error ? e.message : "Couldn't load this",
      });
    });
    return () => {
      live = false;
    };
  }, [path, pageSize, maxPages]);
  return state;
}

/** Page-level loading and error text; returns null when the data is ready. */
export function PageState({ loading, error }: { loading: boolean; error: string | null }) {
  if (error) return <p className="text-sm text-red-700 dark:text-red-300">{error}</p>;
  if (loading) return <p className="muted text-sm">Loading…</p>;
  return null;
}

export const num = (n: number | null | undefined) => (n == null ? "—" : n.toLocaleString());

export const pct = (part: number, whole: number) => (whole > 0 ? `${Math.round((100 * part) / whole)}%` : "—");

export const dateOnly = (iso: string | null | undefined) => (iso ? iso.slice(0, 10) : null);

/** Whole days from an ISO timestamp to now (null when there is none). */
export function daysSince(iso: string | null | undefined): number | null {
  if (!iso) return null;
  const t = Date.parse(iso);
  return Number.isNaN(t) ? null : Math.max(0, Math.floor((Date.now() - t) / 86_400_000));
}

/** Counts of a label across rows, as chart data, largest first then A-Z. */
export function countBy<Row>(rows: Row[], label: (r: Row) => string | null | undefined, emptyLabel = "Not set") {
  const counts = new Map<string, number>();
  rows.forEach((r) => {
    const k = label(r) || emptyLabel;
    counts.set(k, (counts.get(k) ?? 0) + 1);
  });
  return [...counts]
    .map(([name, value]) => ({ name, value }))
    .sort((a, b) => b.value - a.value || a.name.localeCompare(b.name));
}

export interface StackDatum {
  name: string;
  [series: string]: string | number;
}

/**
 * A 100% stacked horizontal bar: each row is split between the series, so the
 * share is readable on every row. Values show in the tooltip; the legend names
 * the series, so colour is never the only cue.
 */
export function StackedBars({
  title, subtitle, info, data, series, className = "col-span-12", height,
}: {
  title: string;
  subtitle?: string;
  info?: string;
  data: StackDatum[];
  series: { key: string; name: string }[];
  className?: string;
  height?: number;
}) {
  return (
    <ChartCard title={title} subtitle={subtitle} info={info} className={className}>
      {data.length === 0 ? (
        <EmptyState title="Nothing to show">No rows match the current slicers.</EmptyState>
      ) : (
        <div style={{ height: height ?? Math.max(220, data.length * 30 + 60) }}>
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
                type="category" dataKey="name" width={190} interval={0}
                tick={{ fontSize: 11, fill: "currentColor" }}
                className="text-slate-500 dark:text-slate-400"
              />
              <Tooltip content={<ChartTooltip />} />
              <Legend wrapperStyle={{ fontSize: 12 }} />
              {series.map((s, i) => (
                <Bar key={s.key} dataKey={s.key} name={s.name} stackId="a" fill={CHART_COLORS[i % CHART_COLORS.length]} isAnimationActive={false} />
              ))}
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
    </ChartCard>
  );
}

// --- Shapes returned by this area's endpoints --------------------------------
export interface Measure {
  key: string;
  label: string;
  unit: string;
  available: boolean;
  reason: string | null;
}

export interface MeasureTop extends Measure {
  users_with: number;
  total: number;
  top: { id: string; name: string; value: number }[];
}

export interface UnavailableMeasure {
  key: string;
  label: string;
  missing: string;
  why: string;
}
