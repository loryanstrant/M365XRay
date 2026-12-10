import { useEffect, useMemo, useState } from "react";
import { api, ApiError } from "../api/client";
import type { TrendPoint } from "../api/types";
import ChartCard from "../components/ChartCard";
import DataTable, { type Column } from "../components/DataTable";
import EmptyState from "../components/EmptyState";
import ClassicLine from "./classic/components/ClassicLine";

interface TrendType {
  key: string;
  label: string;
  group: string;
  unit: "count" | "bytes";
  note: string;
}

interface TypesView {
  types: TrendType[];
  ranges: number[];
  retention_weeks: number;
  runs_with_history: number;
}

interface Series extends TrendType {
  points: TrendPoint[];
}

interface TrendsView {
  weeks: number | null;
  retention_weeks: number;
  series: Series[];
}

const GB = 1024 ** 3;
const DEFAULT_SELECTION = ["members", "groups", "sites", "devices"];
const ALL = "all";

function rangeLabel(weeks: number): string {
  if (weeks === 13) return "3 months";
  if (weeks === 26) return "6 months";
  if (weeks === 52) return "1 year";
  if (weeks === 104) return "2 years";
  return `${weeks} weeks`;
}

const n = (v: number) => v.toLocaleString("en-GB");
const gb = (bytes: number) => Math.round((bytes / GB) * 100) / 100;
const shown = (v: number, unit: "count" | "bytes") => (unit === "bytes" ? `${gb(v).toLocaleString("en-GB")} GB` : n(v));
const day = (at: string | null, runId: number) => (at ?? "").slice(0, 10) || `Run ${runId}`;

/** One chart row per run, one field per series (a run with no value for a series leaves it out). */
function chartRows(series: Series[]) {
  const byRun = new Map<number, Record<string, string | number | null>>();
  series.forEach((s) =>
    s.points.forEach((p) => {
      const row = byRun.get(p.run_id) ?? { when: day(p.at, p.run_id), at: p.at ?? "", run: p.run_id };
      row[s.key] = s.unit === "bytes" ? gb(p.value) : p.value;
      byRun.set(p.run_id, row);
    }),
  );
  return [...byRun.values()].sort((a, b) => String(a.at).localeCompare(String(b.at)) || Number(a.run) - Number(b.run));
}

interface SummaryRow {
  key: string;
  label: string;
  group: string;
  unit: "count" | "bytes";
  points: number;
  first: number | null;
  latest: number | null;
  change: number | null;
  percent: number | null;
  since: string | null;
}

function summarise(series: Series[]): SummaryRow[] {
  return series.map((s) => {
    const first = s.points[0];
    const last = s.points[s.points.length - 1];
    const change = first && last ? last.value - first.value : null;
    return {
      key: s.key,
      label: s.label,
      group: s.group,
      unit: s.unit,
      points: s.points.length,
      first: first ? first.value : null,
      latest: last ? last.value : null,
      change,
      percent: change !== null && first && first.value !== 0 ? (100 * change) / first.value : null,
      since: first ? day(first.at, first.run_id) : null,
    };
  });
}

const SUMMARY_COLUMNS: Column<SummaryRow>[] = [
  { key: "label", header: "Series", accessor: (r) => r.label },
  { key: "group", header: "Group", filter: "select", accessor: (r) => r.group },
  {
    key: "latest", header: "Latest", type: "number", align: "right", accessor: (r) => r.latest,
    render: (r) => (r.latest === null ? "No history yet" : shown(r.latest, r.unit)),
  },
  {
    key: "first", header: "At start of range", type: "number", align: "right", accessor: (r) => r.first,
    render: (r) => (r.first === null ? "—" : shown(r.first, r.unit)),
  },
  {
    key: "change", header: "Change", type: "number", align: "right", accessor: (r) => r.change,
    render: (r) =>
      r.change === null ? "—" : (
        <span>
          <span aria-hidden>{r.change > 0 ? "▲" : r.change < 0 ? "▼" : "■"}</span>{" "}
          {r.change > 0 ? "Up " : r.change < 0 ? "Down " : "No change"}
          {r.change !== 0 && shown(Math.abs(r.change), r.unit)}
          {r.percent !== null && r.change !== 0 && ` (${Math.abs(Math.round(r.percent * 10) / 10)}%)`}
        </span>
      ),
  },
  { key: "points", header: "Runs", type: "number", align: "right", accessor: (r) => r.points },
  { key: "since", header: "First figure", type: "date", accessor: (r) => r.since },
];

export default function TrendsPage() {
  const [types, setTypes] = useState<TypesView | null>(null);
  const [selected, setSelected] = useState<string[]>(DEFAULT_SELECTION);
  const [range, setRange] = useState<string>("26");
  const [view, setView] = useState<TrendsView | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    api<TypesView>("/metrics/trends/types")
      .then((d) => live && setTypes(d))
      .catch((e) => live && setError(e instanceof Error ? e.message : "Couldn't load the trend types"));
    return () => {
      live = false;
    };
  }, []);

  const query = useMemo(() => {
    const q = new URLSearchParams();
    selected.forEach((k) => q.append("type", k));
    if (range !== ALL) q.set("weeks", range);
    return q.toString();
  }, [selected, range]);

  useEffect(() => {
    if (selected.length === 0) {
      setView({ weeks: null, retention_weeks: 0, series: [] });
      setLoading(false);
      return;
    }
    let live = true;
    setLoading(true);
    api<TrendsView>(`/metrics/trends?${query}`)
      .then((d) => {
        if (!live) return;
        setView(d);
        setError(null);
      })
      .catch((e) => live && setError(e instanceof ApiError ? e.message : "Couldn't load the trends"))
      .finally(() => live && setLoading(false));
    return () => {
      live = false;
    };
  }, [query, selected.length]);

  const groups = useMemo(() => {
    const map = new Map<string, TrendType[]>();
    (types?.types ?? []).forEach((t) => map.set(t.group, [...(map.get(t.group) ?? []), t]));
    return [...map.entries()].sort((a, b) => a[0].localeCompare(b[0]));
  }, [types]);

  const toggle = (key: string) =>
    setSelected((cur) => (cur.includes(key) ? cur.filter((k) => k !== key) : [...cur, key]));

  const series = view?.series ?? [];
  const counts = series.filter((s) => s.unit === "count" && s.points.length > 0);
  const bytes = series.filter((s) => s.unit === "bytes" && s.points.length > 0);
  const empty = series.filter((s) => s.points.length === 0);
  const rows = useMemo(() => chartRows(series.filter((s) => s.points.length > 0)), [series]);
  const summary = useMemo(() => summarise(series), [series]);

  const runColumns: Column<Record<string, string | number | null>>[] = [
    { key: "when", header: "Run date", type: "date", accessor: (r) => String(r.at ?? "") },
    ...series
      .filter((s) => s.points.length > 0)
      .map((s) => ({
        key: s.key,
        header: s.unit === "bytes" ? `${s.label} (GB)` : s.label,
        type: "number" as const,
        align: "right" as const,
        accessor: (r: Record<string, string | number | null>) => (r[s.key] as number | undefined) ?? null,
        render: (r: Record<string, string | number | null>) =>
          r[s.key] == null ? "—" : n(Number(r[s.key])),
      })),
  ];

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Trends</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          How the number of each kind of object has changed from one collection run to the next.
          Choose what to plot and how far back to look.
          {types && ` History is kept for ${rangeLabel(types.retention_weeks)} (change this under History retention in Settings).`}
        </p>
      </div>

      {error && (
        <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{error}</div>
      )}

      <section className="card space-y-4 p-5" aria-label="Choose what to show">
        <div className="flex flex-wrap items-end gap-4">
          <div>
            <label htmlFor="trend-range" className="mb-1 block text-sm font-medium text-slate-700 dark:text-slate-300">
              Range
            </label>
            <select id="trend-range" className="input" value={range} onChange={(e) => setRange(e.target.value)}>
              {(types?.ranges ?? [13, 26, 52, 104]).map((w) => (
                <option key={w} value={String(w)}>
                  Last {rangeLabel(w)}
                </option>
              ))}
              <option value={ALL}>Everything kept</option>
            </select>
          </div>
          <div className="flex gap-2">
            <button type="button" className="btn-secondary" onClick={() => setSelected((types?.types ?? []).map((t) => t.key))}>
              Select all
            </button>
            <button type="button" className="btn-secondary" onClick={() => setSelected([])}>
              Clear
            </button>
          </div>
        </div>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {groups.map(([group, items]) => (
            <fieldset key={group}>
              <legend className="text-xs font-medium uppercase tracking-wide text-slate-500 dark:text-slate-400">
                {group}
              </legend>
              <div className="mt-1 space-y-1">
                {items.map((t) => (
                  <label key={t.key} className="flex items-center gap-2 text-sm text-slate-700 dark:text-slate-200">
                    <input type="checkbox" checked={selected.includes(t.key)} onChange={() => toggle(t.key)} />
                    {t.label}
                  </label>
                ))}
              </div>
            </fieldset>
          ))}
        </div>
      </section>

      {selected.length === 0 && (
        <EmptyState title="Nothing selected">Tick one or more series above to draw them.</EmptyState>
      )}

      {loading && selected.length > 0 && <p className="muted text-sm">Loading…</p>}

      {view && selected.length > 0 && (
        <>
          <div className="grid grid-cols-12 gap-4">
            {counts.length > 0 && (
              <ClassicLine
                title="Counts over time"
                subtitle="One point per collection run"
                info="Each point is the number of current objects when a collection run finished. A run that recorded nothing for a series leaves a gap, not a zero."
                className="col-span-12" height={340} xKey="when"
                data={chartRows(counts)} series={counts.map((s) => ({ key: s.key, name: s.label }))}
              />
            )}
            {bytes.length > 0 && (
              <ClassicLine
                title="Storage used over time (GB)"
                info="Storage used from the SharePoint site usage report and the OneDrive usage report, summed over every site or account."
                className="col-span-12" height={300} xKey="when"
                data={chartRows(bytes)} series={bytes.map((s) => ({ key: s.key, name: s.label }))}
              />
            )}
          </div>

          {empty.length > 0 && (
            <EmptyState title="No history yet for some series">
              {empty.map((s) => s.label).join(", ")}. Each line starts with the first collection run that
              records it, so a source that has not been collected yet has nothing to plot. Check Run history
              for the collector&rsquo;s status.
            </EmptyState>
          )}

          <ChartCard
            title="Summary" size="section" flush
            subtitle="First and latest figure in the range, sorted A to Z. Click a heading to sort."
          >
            <DataTable
              columns={SUMMARY_COLUMNS} rows={summary} getRowKey={(r) => r.key}
              searchPlaceholder="Search series" emptyMessage="No series selected."
            />
          </ChartCard>

          {rows.length > 0 && (
            <ChartCard
              title="Every run" size="section" flush
              subtitle="The same figures as the chart, one row per collection run, newest first."
            >
              <DataTable
                columns={runColumns} rows={rows} getRowKey={(r) => String(r.run)}
                initialSort={{ key: "when", dir: "desc" }}
                searchPlaceholder="Search runs" emptyMessage="No runs in this range."
              />
            </ChartCard>
          )}
        </>
      )}
    </div>
  );
}
