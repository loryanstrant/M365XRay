import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, Cell, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, ApiError } from "../api/client";
import type {
  ActivityColumn,
  ActivityCount,
  ActivityGaps,
  ActivityPerson,
  ActivityReportState,
  ActivitySummary,
  ActivityTab,
  ActivityValue,
} from "../api/activity";
import type { UserFacets } from "../api/users";
import ChartCard from "../components/ChartCard";
import ChartTooltip from "../components/ChartTooltip";
import { barGradId } from "../components/chartTheme";
import DataTable, { type Column } from "../components/DataTable";
import EmptyState from "../components/EmptyState";
import KpiCard from "../components/KpiCard";
import Sparkline from "../components/Sparkline";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { fmtDate } from "../lib/format";

const FILTER_KEYS = ["population", "department", "company", "country", "office", "sku_id"] as const;
const SELECT_CLS =
  "mt-1 w-full rounded-lg border border-slate-200 bg-white px-2 py-1.5 text-sm text-slate-700 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-200";

function useLoad<T>(path: string | null, deps: unknown[]) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [forbidden, setForbidden] = useState(false);
  useEffect(() => {
    if (!path) return;
    let live = true;
    setLoading(true);
    api<T>(path)
      .then((d) => {
        if (!live) return;
        setData(d);
        setError(null);
      })
      .catch((e) => {
        if (!live) return;
        if (e instanceof ApiError && e.status === 403) setForbidden(true);
        else setError(e instanceof Error ? e.message : "Couldn't load this page");
      })
      .finally(() => live && setLoading(false));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, ...deps]);
  return { data, error, loading, forbidden };
}

const label = (rows: { value: string | null; count: number }[] | undefined) =>
  (rows ?? []).filter((r) => r.value).map((r) => r.value as string).sort((a, b) => a.localeCompare(b));

function personName(p: ActivityPerson) {
  return p.display_name || p.user_principal_name || p.id;
}

function PersonLink({ p }: { p: ActivityPerson }) {
  return (
    <Link
      to={`/users/${encodeURIComponent(p.id)}`}
      className="font-medium text-brand-700 hover:underline dark:text-brand-400"
    >
      {personName(p)}
    </Link>
  );
}

/** The columns every per-person table starts with: name (to User 360) and where the person sits. */
function personColumns<R extends ActivityPerson>(): Column<R>[] {
  return [
    {
      key: "name",
      header: "Person",
      accessor: (r) => personName(r),
      render: (r) => <PersonLink p={r} />,
    },
    { key: "department", header: "Department", accessor: (r) => r.department, filter: "select" },
    { key: "company", header: "Company", accessor: (r) => r.company_name, filter: "select" },
    { key: "country", header: "Country", accessor: (r) => r.country, filter: "select" },
    { key: "office", header: "Office", accessor: (r) => r.office_location, filter: "select" },
  ];
}

function valueColumn<R extends { values: Record<string, ActivityValue> }>(c: ActivityColumn): Column<R> {
  if (c.kind === "bool") {
    return {
      key: c.key,
      header: c.header,
      filter: "select",
      accessor: (r) => {
        const v = r.values[c.key];
        return v === null || v === undefined ? "" : v ? "Yes" : "No";
      },
      render: (r) => {
        const v = r.values[c.key];
        if (v === null || v === undefined) return <span className="text-slate-400 dark:text-slate-500">—</span>;
        return v ? <span>● Yes</span> : <span className="text-slate-400 dark:text-slate-500">○ No</span>;
      },
    };
  }
  if (c.kind === "date") {
    return {
      key: c.key,
      header: c.header,
      type: "date",
      accessor: (r) => (r.values[c.key] as string | null) ?? null,
      render: (r) => {
        const v = r.values[c.key] as string | null;
        return v ? <span className="whitespace-nowrap">{fmtDate(v)}</span> : <span className="text-slate-400 dark:text-slate-500">—</span>;
      },
    };
  }
  if (c.kind === "text") {
    return { key: c.key, header: c.header, accessor: (r) => (r.values[c.key] as string | null) ?? null };
  }
  return {
    key: c.key,
    header: c.header,
    type: "number",
    align: "right",
    accessor: (r) => {
      const v = r.values[c.key];
      return typeof v === "number" ? v : null;
    },
    render: (r) => {
      const v = r.values[c.key];
      if (typeof v !== "number") return <span className="text-slate-400 dark:text-slate-500">—</span>;
      return <span>{c.kind === "percent" ? `${v}%` : v.toLocaleString()}</span>;
    },
  };
}

function pctOf(value: number | null, base: number) {
  return value === null || base === 0 ? "" : `${Math.round((100 * value) / base)}% of ${base.toLocaleString()}`;
}

function CountCard({ c }: { c: ActivityCount }) {
  return (
    <KpiCard
      label={c.label}
      value={c.available && c.value !== null ? c.value.toLocaleString() : "Not collected"}
      hint={c.available ? pctOf(c.value, c.base) : (c.reason ?? undefined)}
      info={
        c.available
          ? `People in the population (${c.base.toLocaleString()}) with a figure above zero in the report period. Anyone missing from the report counts as zero.`
          : (c.reason ?? "This report hasn't been collected.")
      }
    />
  );
}

function CountBars({ title, counts, subtitle }: { title: string; counts: ActivityCount[]; subtitle?: string }) {
  const data = counts.filter((c) => c.available && c.value !== null).map((c) => ({ name: c.label, value: c.value as number }));
  return (
    <ChartCard title={title} subtitle={subtitle}>
      {data.length === 0 ? (
        <p className="text-sm text-slate-500 dark:text-slate-400">Not collected yet.</p>
      ) : (
        <div style={{ height: Math.max(160, data.length * 32 + 30) }}>
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data} layout="vertical" margin={{ top: 0, right: 48, bottom: 0, left: 8 }}>
              <CartesianGrid horizontal={false} strokeOpacity={0.15} />
              <XAxis type="number" allowDecimals={false} tick={{ fontSize: 11, fill: "currentColor" }} className="text-slate-400" />
              <YAxis type="category" dataKey="name" width={150} tick={{ fontSize: 12, fill: "currentColor" }} className="text-slate-600 dark:text-slate-300" />
              <Tooltip content={<ChartTooltip />} cursor={{ fillOpacity: 0.06 }} />
              <Bar dataKey="value" name="People" radius={[0, 4, 4, 0]} isAnimationActive={false}>
                {data.map((d) => (
                  <Cell key={d.name} fill={`url(#${barGradId(0)})`} />
                ))}
                <LabelList dataKey="value" position="right" className="fill-slate-600 text-xs dark:fill-slate-300" />
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
    </ChartCard>
  );
}

function ReportNotices({ reports }: { reports: ActivityReportState[] }) {
  const missing = reports.filter((r) => !r.collected);
  if (missing.length === 0) return null;
  return (
    <EmptyState title={missing.length === reports.length ? "These reports haven't been collected" : "Some reports haven't been collected"}>
      <ul className="list-disc pl-5">
        {missing.map((r) => (
          <li key={r.report_id}>
            <span className="font-semibold">{r.report_id.replace(/_/g, " ")}</span>: {r.reason}
          </li>
        ))}
      </ul>
      <p className="mt-2">
        An administrator can run the usage collectors from{" "}
        <Link to="/run-history" className="font-semibold underline">
          Run history
        </Link>
        . Figures from a report that wasn't collected show as Not collected, never as zero.
      </p>
    </EmptyState>
  );
}

function groupCounts(counts: ActivityCount[]): [string, ActivityCount[]][] {
  const m = new Map<string, ActivityCount[]>();
  for (const c of counts) m.set(c.group, [...(m.get(c.group) ?? []), c]);
  return [...m.entries()];
}

function TabView({ tab, summary }: { tab: ActivityTab; summary: ActivitySummary | null }) {
  const columns = useMemo<Column<ActivityTab["rows"][number]>[]>(
    () => [...personColumns<ActivityTab["rows"][number]>(), ...tab.columns.map((c) => valueColumn<ActivityTab["rows"][number]>(c))],
    [tab],
  );
  const groups = groupCounts(tab.counts);
  // Few cards (up to six) read well as tiles; larger groups are bars only.
  return (
    <div className="space-y-6">
      <p className="text-sm text-slate-500 dark:text-slate-400">{tab.description}</p>
      <ReportNotices reports={tab.reports} />
      {tab.concealed_note && (
        <EmptyState title="Names are concealed">{tab.concealed_note}</EmptyState>
      )}

      {tab.tab === "workload" && summary && summary.trend.some((t) => t.points.length > 0) && (
        <ChartCard
          title="People with activity, by report date"
          subtitle="Tenant-wide, from each report's own last activity date; it grows a point each time the report date moves"
          info="Counts every person in the report with a last activity date (not narrowed by the filters above), recorded each time the report date changes."
        >
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {summary.trend.map((t) => (
              <div key={t.report_id}>
                <div className="mb-1 text-xs font-medium text-slate-500 dark:text-slate-400">{t.label}</div>
                <Sparkline points={t.points.map((p, i) => ({ run_id: i, at: p.date, value: p.value }))} label={t.label} />
              </div>
            ))}
          </div>
        </ChartCard>
      )}

      {groups.map(([group, list]) => (
        <div key={group} className="space-y-4">
          {list.length <= 6 && (
            <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-5">
              {list.map((c) => (
                <CountCard key={c.key} c={c} />
              ))}
            </div>
          )}
          <CountBars
            title={group}
            counts={list}
            subtitle={`People out of ${tab.population.count.toLocaleString()} in ${tab.population.label.toLowerCase()}`}
          />
          {list.some((c) => !c.available) && list.length > 6 && (
            <p className="text-xs text-slate-500 dark:text-slate-400">Not collected: {list[0].reason}</p>
          )}
        </div>
      ))}

      {tab.tops.length > 0 && (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
          {tab.tops.map((t) => (
            <ChartCard key={t.key} title={t.title} subtitle="Most in the report period">
              {!t.available ? (
                <p className="text-sm text-slate-500 dark:text-slate-400">Not collected yet.</p>
              ) : t.items.length === 0 ? (
                <p className="text-sm text-slate-500 dark:text-slate-400">Nobody in this population yet.</p>
              ) : (
                <ol className="space-y-1 text-sm">
                  {t.items.map((i) => (
                    <li key={i.id} className="flex items-center justify-between gap-3">
                      <Link to={`/users/${encodeURIComponent(i.id)}`} className="truncate text-brand-700 hover:underline dark:text-brand-400">
                        {i.name}
                      </Link>
                      <span className="tabular-nums text-slate-600 dark:text-slate-300">{i.value.toLocaleString()}</span>
                    </li>
                  ))}
                </ol>
              )}
            </ChartCard>
          ))}
        </div>
      )}

      <ChartCard title="People" subtitle={`${tab.total.toLocaleString()} in ${tab.population.label.toLowerCase()}. Choose a name to open the person.`} flush>
        {tab.truncated && (
          <p className="px-5 pb-3 text-xs text-slate-500 dark:text-slate-400">
            Showing the first {tab.rows.length.toLocaleString()} people A to Z. Narrow the filters to see the rest. The figures above count everyone.
          </p>
        )}
        <DataTable
          columns={columns}
          rows={tab.rows}
          getRowKey={(r) => r.id}
          filterable
          searchPlaceholder="Search people"
          emptyMessage="Nobody matches these filters."
        />
      </ChartCard>
    </div>
  );
}

function GapsView({
  query,
  n,
  setN,
  gap,
  setGap,
}: {
  query: string;
  n: string;
  setN: (v: string | null) => void;
  gap: string;
  setGap: (v: string | null) => void;
}) {
  const path = `/inventory/activity/gaps?${query}${n ? `&n=${encodeURIComponent(n)}` : ""}${gap ? `&gap=${encodeURIComponent(gap)}` : ""}`;
  const { data, error, loading } = useLoad<ActivityGaps>(path, []);
  const [draft, setDraft] = useState(n);
  useEffect(() => setDraft(n), [n]);
  const effectiveN = data?.threshold ?? 30;

  const columns = useMemo<Column<ActivityGaps["rows"][number]>[]>(() => {
    if (!data) return [];
    const gapCols: Column<ActivityGaps["rows"][number]>[] = data.columns.map((c) => ({
      key: c.key,
      header: c.header,
      filter: "select",
      accessor: (r) => {
        const v = r.gaps[c.key];
        return v === null || v === undefined ? "Unknown" : v ? "Gap" : "No gap";
      },
      render: (r) => {
        const v = r.gaps[c.key];
        if (v === null || v === undefined) return <span className="text-slate-400 dark:text-slate-500">? Unknown</span>;
        return v ? <span className="font-medium text-amber-700 dark:text-amber-400">▲ Gap</span> : <span className="text-slate-400 dark:text-slate-500">○ No gap</span>;
      },
    }));
    return [
      ...personColumns<ActivityGaps["rows"][number]>(),
      { key: "gap_count", header: "Gaps", type: "number", align: "right", accessor: (r) => r.gap_count },
      ...gapCols,
    ];
  }, [data]);

  if (error) return <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{error}</div>;
  if (!data) return <div className="text-sm text-slate-500 dark:text-slate-400">{loading ? "Loading…" : ""}</div>;

  return (
    <div className="space-y-6">
      <p className="text-sm text-slate-500 dark:text-slate-400">
        Where adoption is thin, among {data.population.count.toLocaleString()} {data.population.label.toLowerCase()}. Every
        card's total is that headcount. Anyone missing from a collected report counts as zero; a report that wasn't
        collected is Not collected. Choose a card to list the people in it.
      </p>

      <details className="card px-4 py-2">
        <summary className="cursor-pointer text-sm font-medium">
          Gap threshold: fewer than {effectiveN.toLocaleString()} files or posts
        </summary>
        <div className="mt-2 flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-2 text-xs font-medium text-slate-500 dark:text-slate-400">
            Fewer than (files or posts)
            <input
              type="number"
              min={1}
              max={100000}
              value={draft}
              placeholder={String(data.default_threshold)}
              onChange={(e) => setDraft(e.target.value)}
              onBlur={() => setN(draft.trim() && Number(draft) >= 1 ? String(Math.floor(Number(draft))) : null)}
              onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
              className="input w-28"
            />
          </label>
          <p className="max-w-xl text-xs text-slate-500 dark:text-slate-400">
            Applies to SharePoint files viewed or edited, files synced and Viva Engage posts read.
            An administrator sets the default ({data.default_threshold.toLocaleString()}) in Settings under Concern thresholds.
          </p>
          {n && (
            <button type="button" className="btn-secondary" onClick={() => setN(null)}>
              Use the default
            </button>
          )}
        </div>
      </details>

      <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-4">
        {data.cards.map((c) => (
          <button
            key={c.key}
            type="button"
            disabled={!c.available}
            onClick={() => setGap(gap === c.key ? null : c.key)}
            aria-pressed={gap === c.key}
            className={`rounded-xl text-left ${gap === c.key ? "ring-2 ring-brand-500" : ""} ${c.available ? "" : "cursor-default"}`}
          >
            <KpiCard
              label={c.label}
              value={c.available && c.count !== null ? c.count.toLocaleString() : "Not collected"}
              hint={
                c.available
                  ? `${pctOf(c.count, c.base)}${c.unknown ? ` · ${c.unknown.toLocaleString()} unknown` : ""}`
                  : (c.reason ?? undefined)
              }
              info={[c.note, c.available ? `Out of ${c.base.toLocaleString()} people in the population.` : c.reason].filter(Boolean).join(" ")}
            />
          </button>
        ))}
      </div>

      <ChartCard
        title="People"
        subtitle={
          gap
            ? `${data.total.toLocaleString()} people in "${data.cards.find((c) => c.key === gap)?.label ?? gap}"`
            : `${data.total.toLocaleString()} in ${data.population.label.toLowerCase()}`
        }
        action={
          gap ? (
            <button type="button" className="btn-secondary" onClick={() => setGap(null)}>
              Show everyone
            </button>
          ) : undefined
        }
        flush
      >
        {data.truncated && (
          <p className="px-5 pb-3 text-xs text-slate-500 dark:text-slate-400">
            Showing the first {data.rows.length.toLocaleString()} people A to Z. The cards count everyone.
          </p>
        )}
        <DataTable
          columns={columns}
          rows={data.rows}
          getRowKey={(r) => r.id}
          filterable
          searchPlaceholder="Search people"
          emptyMessage="Nobody matches these filters."
        />
      </ChartCard>
    </div>
  );
}

export default function ActivityPage() {
  const { demoLoaded } = useDemoStatus();
  const [params, setParams] = useSearchParams();
  const get = (k: string) => params.get(k) ?? "";
  const tab = get("tab") || "workload";

  function update(changes: Record<string, string | null>) {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        for (const [k, v] of Object.entries(changes)) {
          if (v === null || v === "") next.delete(k);
          else next.set(k, v);
        }
        return next;
      },
      { replace: true },
    );
  }

  const query = useMemo(() => {
    const q = new URLSearchParams();
    for (const k of FILTER_KEYS) {
      const v = params.get(k);
      if (v) q.set(k, v);
    }
    return q.toString();
  }, [params]);

  const facets = useLoad<UserFacets>("/inventory/users/facets", [demoLoaded]);
  const summary = useLoad<ActivitySummary>(`/inventory/activity/summary?${query}`, [demoLoaded]);
  const tabData = useLoad<ActivityTab>(tab === "gaps" ? null : `/inventory/activity/tab/${tab}?${query}`, [demoLoaded]);

  const tabs = summary.data?.tabs ?? [
    { id: "workload", label: "By workload" },
    { id: "gaps", label: "Adoption gaps" },
  ];
  const pop = summary.data?.population;
  const filterCount = FILTER_KEYS.filter((k) => params.get(k)).length;
  const [filtersOpen, setFiltersOpen] = useState(false);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Activity</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Adoption across Microsoft 365 workloads, the most and least active people, and where adoption is thin. Built from
          the Microsoft 365 usage reports (the last 30 days).
        </p>
      </div>

      {summary.forbidden && (
        <EmptyState title="Organisation-wide views aren't included in your access">
          Ask your administrator if you need the Activity view.
        </EmptyState>
      )}
      {summary.error && (
        <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{summary.error}</div>
      )}

      {pop && (
        <>
          <section className="card">
            <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-2">
              <div className="text-sm text-slate-600 dark:text-slate-300">
                <span className="text-lg font-bold tabular-nums text-slate-900 dark:text-slate-100">{pop.count.toLocaleString()}</span>{" "}
                <span>{pop.label.toLowerCase()}</span>
                {pop.kind === "licensed_enabled" && (
                  <span className="ml-2 text-xs text-slate-500 dark:text-slate-400">
                    of {pop.all_users.toLocaleString()} users: members whose account is enabled and who hold a licence
                  </span>
                )}
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  className="btn-secondary"
                  aria-controls="activity-filters"
                  aria-expanded={filtersOpen}
                  onClick={() => setFiltersOpen((open) => !open)}
                >
                  Population filters{filterCount > 0 ? ` (${filterCount})` : ""}
                  <span aria-hidden>{filtersOpen ? "▴" : "▾"}</span>
                </button>
                {filterCount > 0 && (
                  <button
                    type="button"
                    className="text-sm text-brand-700 hover:underline dark:text-brand-300"
                    onClick={() => update(Object.fromEntries(FILTER_KEYS.map((k) => [k, null])))}
                  >
                    Clear filters
                  </button>
                )}
              </div>
            </div>
            <div
              id="activity-filters"
              className={filtersOpen ? "grid grid-cols-1 gap-3 border-t border-slate-100 px-4 py-3 sm:grid-cols-2 lg:grid-cols-5 dark:border-slate-700" : "hidden"}
            >
              <label className="col-span-full flex items-center gap-2 text-sm text-slate-600 dark:text-slate-300">
                <input
                  type="checkbox"
                  checked={get("population") === "all"}
                  onChange={(e) => update({ population: e.target.checked ? "all" : null })}
                />
                Show all users (guests, disabled and unlicensed too)
              </label>
              {(
                [
                  ["department", "Department", label(facets.data?.departments)],
                  ["company", "Company", label(facets.data?.companies)],
                  ["country", "Country", label(facets.data?.countries)],
                  ["office", "Office", label(facets.data?.offices)],
                ] as const
              ).map(([key, text, options]) => (
                <label key={key} className="block text-xs font-medium text-slate-500 dark:text-slate-400">
                  {text}
                  <select className={SELECT_CLS} value={get(key)} onChange={(e) => update({ [key]: e.target.value })}>
                    <option value="">Any</option>
                    {options.map((o) => (
                      <option key={o} value={o}>
                        {o}
                      </option>
                    ))}
                  </select>
                </label>
              ))}
              <label className="block text-xs font-medium text-slate-500 dark:text-slate-400">
                Licence
                <select className={SELECT_CLS} value={get("sku_id")} onChange={(e) => update({ sku_id: e.target.value })}>
                  <option value="">Any</option>
                  {[...(facets.data?.skus ?? [])]
                    .sort((a, b) => (a.name ?? a.sku_id).localeCompare(b.name ?? b.sku_id))
                    .map((s) => (
                      <option key={s.sku_id} value={s.sku_id}>
                        {s.name ?? s.sku_id}
                      </option>
                    ))}
                </select>
              </label>
            </div>
          </section>

          {pop.all_users === 0 && (
            <EmptyState title="No users collected yet">
              This page fills in once the Users collector and the usage collectors have run. An administrator can run them from{" "}
              <Link to="/run-history" className="font-semibold underline">
                Run history
              </Link>
              .
            </EmptyState>
          )}
          {pop.all_users > 0 && pop.count === 0 && (
            <EmptyState title="Nobody matches this population">
              Try Show all users under Population filters, or clear the filters.
            </EmptyState>
          )}

          <div role="tablist" aria-label="Activity" className="flex flex-wrap gap-2">
            {tabs.map((t) => (
              <button
                key={t.id}
                role="tab"
                type="button"
                aria-selected={tab === t.id}
                onClick={() => update({ tab: t.id === "workload" ? null : t.id, gap: null })}
                className={`rounded-full px-4 py-1.5 text-sm font-medium transition-colors ${
                  tab === t.id
                    ? "bg-brand-600 text-white"
                    : "bg-slate-100 text-slate-600 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700"
                }`}
              >
                {t.label}
              </button>
            ))}
          </div>

          {tab === "gaps" ? (
            <GapsView query={query} n={get("n")} setN={(v) => update({ n: v })} gap={get("gap")} setGap={(v) => update({ gap: v })} />
          ) : (
            <>
              {tabData.error && (
                <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{tabData.error}</div>
              )}
              {tabData.data && tabData.data.tab === tab && <TabView tab={tabData.data} summary={summary.data} />}
              {!tabData.data && tabData.loading && <div className="text-sm text-slate-500 dark:text-slate-400">Loading…</div>}
            </>
          )}

          <p className="text-xs text-slate-500 dark:text-slate-400">
            Reports are refreshed by Microsoft about daily, so figures lag by a day or two
            {summary.data?.reports.find((r) => r.refresh_date)
              ? ` (latest report date ${fmtDate(summary.data.reports.find((r) => r.refresh_date)?.refresh_date)})`
              : ""}
            . Mailbox percentages use each mailbox's own quota.
          </p>
        </>
      )}
      {!pop && summary.loading && <div className="text-sm text-slate-500 dark:text-slate-400">Loading…</div>}
    </div>
  );
}
