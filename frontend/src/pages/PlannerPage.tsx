import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { PlannerListResponse, PlannerPlanItem, PlannerSortKey } from "../api/planner";
import BarList from "../components/BarList";
import ChartCard from "../components/ChartCard";
import EmptyState from "../components/EmptyState";
import KpiCard from "../components/KpiCard";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { fmtDate } from "../lib/format";
import { stateLook } from "../lib/runStatus";
import { FreshnessLine, LastRunWarning } from "./GroupsPage";

const PAGE_SIZE = 50;
const FILTER_KEYS = ["q", "activity", "empty", "sort", "dir", "page"] as const;

/** New sorts start in the most useful direction: names A→Z, numbers/dates high→low. */
const DEFAULT_DIR: Record<PlannerSortKey, "asc" | "desc"> = {
  title: "asc",
  group: "asc",
  buckets: "desc",
  tasks: "desc",
  open_tasks: "desc",
  last_task_created: "desc",
  created: "desc",
};

function count(n: number | null | undefined): string {
  return n === null || n === undefined ? "—" : n.toLocaleString();
}

/** Plan title with its task total, used here and on the Group page. */
export function TasksCell({ plan }: { plan: PlannerPlanItem }) {
  if (plan.task_count === null) return <>—</>;
  return (
    <span className="whitespace-nowrap">
      {plan.task_count.toLocaleString()}
      {plan.tasks_truncated ? "+" : ""}
    </span>
  );
}

export function LastTaskCell({ plan, recentDays }: { plan: PlannerPlanItem; recentDays: number }) {
  if (plan.task_count === null) return <>—</>;
  if (!plan.last_task_created) {
    return (
      <span className="inline-flex items-center gap-1 whitespace-nowrap text-slate-500 dark:text-slate-400">
        <span aria-hidden>○</span>No tasks
      </span>
    );
  }
  const age = (Date.now() - Date.parse(plan.last_task_created)) / 86_400_000;
  const quiet = age > recentDays;
  return (
    <span
      className={`inline-flex items-center gap-1 whitespace-nowrap ${
        quiet ? "text-amber-700 dark:text-amber-400" : ""
      }`}
    >
      <span aria-hidden>{quiet ? "▲" : "●"}</span>
      {fmtDate(plan.last_task_created)}
      {quiet && <span className="text-xs">· quiet</span>}
    </span>
  );
}

function SortIcon({ state }: { state: "asc" | "desc" | "none" }) {
  const activeCls = "text-brand-600 dark:text-brand-400";
  const idleCls = "text-slate-300 dark:text-slate-600";
  return (
    <span className="inline-flex flex-col text-[8px] leading-[8px]" aria-hidden>
      <span className={state === "asc" ? activeCls : idleCls}>▲</span>
      <span className={state === "desc" ? activeCls : idleCls}>▼</span>
    </span>
  );
}

interface Col {
  key: string;
  header: string;
  sort?: PlannerSortKey;
  align?: "right";
  render: (p: PlannerPlanItem) => React.ReactNode;
}

export default function PlannerPage() {
  const { demoLoaded } = useDemoStatus();
  const [params, setParams] = useSearchParams();
  const [data, setData] = useState<PlannerListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [forbidden, setForbidden] = useState(false);

  const get = (k: string) => params.get(k) ?? "";
  const sort = (get("sort") || "title") as PlannerSortKey;
  const dir = (get("dir") || DEFAULT_DIR[sort] || "asc") as "asc" | "desc";
  const page = Math.max(1, Number(get("page")) || 1);

  const [search, setSearch] = useState(get("q"));
  useEffect(() => {
    setSearch(params.get("q") ?? "");
  }, [params.get("q")]);

  function update(changes: Record<string, string | null>, resetPage = true) {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        for (const [k, v] of Object.entries(changes)) {
          if (v === null || v === "") next.delete(k);
          else next.set(k, v);
        }
        if (resetPage && !("page" in changes)) next.delete("page");
        return next;
      },
      { replace: true },
    );
  }

  useEffect(() => {
    const t = setTimeout(() => {
      if (search !== (params.get("q") ?? "")) update({ q: search.trim() || null });
    }, 350);
    return () => clearTimeout(t);
  }, [search]);

  const query = useMemo(() => {
    const q = new URLSearchParams();
    for (const k of FILTER_KEYS) {
      const v = params.get(k);
      if (v) q.set(k, v);
    }
    q.set("sort", sort);
    q.set("order", dir);
    q.set("page", String(page));
    q.set("page_size", String(PAGE_SIZE));
    q.delete("dir");
    return q.toString();
  }, [params, sort, dir, page]);

  useEffect(() => {
    let live = true;
    setLoading(true);
    api<PlannerListResponse>(`/inventory/planner?${query}`)
      .then((d) => {
        if (!live) return;
        setData(d);
        setError(null);
      })
      .catch((e) => {
        if (!live) return;
        if (e instanceof ApiError && e.status === 403) setForbidden(true);
        else setError(e instanceof Error ? e.message : "Couldn't load Planner plans");
      })
      .finally(() => live && setLoading(false));
    return () => {
      live = false;
    };
  }, [query, demoLoaded]);

  const summary = data?.summary;
  const fresh = data?.freshness;
  const recentDays = data?.recent_days ?? 90;
  const total = data?.total ?? 0;
  const from = total === 0 ? 0 : (page - 1) * PAGE_SIZE + 1;
  const to = Math.min(total, page * PAGE_SIZE);
  const lastPage = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const anyFilter = ["q", "activity", "empty"].some((k) => params.get(k));

  function onSort(key: PlannerSortKey) {
    if (key === sort) update({ sort: key, dir: dir === "asc" ? "desc" : "asc" });
    else update({ sort: key, dir: DEFAULT_DIR[key] });
  }

  const columns: Col[] = [
    {
      key: "title",
      header: "Plan",
      sort: "title",
      render: (p) => (
        <span className="block w-52 truncate font-medium text-slate-900 xl:w-64 dark:text-slate-100" title={p.title ?? undefined}>
          {p.title || "(No title)"}
        </span>
      ),
    },
    {
      key: "group",
      header: "Group",
      sort: "group",
      render: (p) => (
        <Link
          to={`/groups/${encodeURIComponent(p.group_id)}`}
          title={p.group_name ?? undefined}
          className="block w-52 truncate font-medium text-brand-700 hover:underline xl:w-64 dark:text-brand-400"
        >
          {p.group_name || p.group_id}
        </Link>
      ),
    },
    { key: "buckets", header: "Buckets", sort: "buckets", align: "right", render: (p) => count(p.bucket_count) },
    { key: "tasks", header: "Tasks", sort: "tasks", align: "right", render: (p) => <TasksCell plan={p} /> },
    { key: "open", header: "Open tasks", sort: "open_tasks", align: "right", render: (p) => count(p.open_task_count) },
    {
      key: "last",
      header: "Last task created",
      sort: "last_task_created",
      render: (p) => <LastTaskCell plan={p} recentDays={recentDays} />,
    },
    {
      key: "created",
      header: "Plan created",
      sort: "created",
      align: "right",
      render: (p) => <span className="whitespace-nowrap">{fmtDate(p.created_date_time)}</span>,
    },
  ];

  const selectCls =
    "mt-1 w-full rounded-lg border border-slate-200 bg-white px-2 py-2 text-sm text-slate-700 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-200";

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Planner</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Planner plans in Microsoft 365 groups and Teams, with how many buckets and tasks each has and when
          work was last added. Premium plans (Project for the web) aren't available to Microsoft Graph and
          aren't included.
        </p>
        <div className="mt-2">
          <FreshnessLine freshness={fresh} what="Planner" />
        </div>
      </div>

      {error && (
        <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">
          {error}
        </div>
      )}

      {forbidden && (
        <EmptyState title="Organisation-wide views aren't included in your access">
          Ask your administrator if you need the Planner inventory.
        </EmptyState>
      )}

      {data && summary && summary.plans === 0 && !anyFilter && (
        <EmptyState title="No Planner plans collected yet">
          This page fills in once the Planner collector has run, and stays empty if no group has a plan. An
          administrator can run it from{" "}
          <Link to="/run-history" className="font-semibold underline">
            Run history
          </Link>{" "}
          or{" "}
          <Link to="/settings" className="font-semibold underline">
            Settings
          </Link>
          .
          {fresh?.last_run_status && fresh.last_run_reason && (
            <span className="mt-2 block">
              Last run: <span aria-hidden>{stateLook(fresh.last_run_status).mark}</span>{" "}
              {stateLook(fresh.last_run_status).word} — {fresh.last_run_reason}
            </span>
          )}
        </EmptyState>
      )}

      {data && summary && (summary.plans > 0 || anyFilter) && (
        <>
          <LastRunWarning freshness={fresh} what="Planner" />

          <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">
            <KpiCard label="Plans" value={summary.plans.toLocaleString()} info="Basic Planner plans owned by Microsoft 365 groups." />
            <KpiCard label="Groups with plans" value={summary.groups.toLocaleString()} info="Microsoft 365 groups that own at least one plan." />
            <KpiCard label="Buckets" value={summary.buckets.toLocaleString()} info="Columns across all plans." />
            <KpiCard label="Tasks" value={summary.tasks.toLocaleString()} info="Every task in every plan. A plan too large to read in full shows a lower bound (marked +)." />
            <KpiCard label="Open tasks" value={summary.open_tasks.toLocaleString()} info="Tasks that aren't 100% complete." />
            <KpiCard
              label="Empty plans"
              value={summary.empty_plans.toLocaleString()}
              hint={summary.empty_plans > 0 ? "○ No tasks yet" : undefined}
              info="Plans that have no tasks."
            />
          </div>

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
            <KpiCard
              label="Plans per group"
              value={summary.plans_per_group === null ? "—" : summary.plans_per_group.toLocaleString()}
              hint={`${summary.plans.toLocaleString()} plans · ${summary.groups.toLocaleString()} groups`}
              info="Plans divided by the Microsoft 365 groups that own at least one plan. Groups without a plan aren't counted."
            />
            <ChartCard
              className="lg:col-span-2"
              title="Plans by number of tasks"
              subtitle="Every plan, whatever its filters"
              info="How many plans have no tasks, 1 to 10, 11 to 100, 101 to 200 or more than 200. A plan too large to read in full counts at its lower bound. Not read: plans whose tasks weren't counted yet."
            >
              <BarList
                total={summary.plans}
                rows={summary.tasks_per_plan.map((b) => ({ key: b.label, label: b.label, value: b.count }))}
              />
            </ChartCard>
          </div>

          <section className="card">
            <div className="grid grid-cols-1 gap-3 border-b border-slate-100 p-5 sm:grid-cols-2 lg:grid-cols-4 dark:border-slate-700">
              <label className="block text-xs font-medium text-slate-500 sm:col-span-2 dark:text-slate-400">
                Search
                <input
                  type="search"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder="Search plans and groups"
                  className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-700 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-200"
                />
              </label>
              <label className="block text-xs font-medium text-slate-500 dark:text-slate-400">
                Last task created
                <select className={selectCls} value={get("activity")} onChange={(e) => update({ activity: e.target.value })}>
                  <option value="">Any time</option>
                  <option value="recent">Within {recentDays} days</option>
                  <option value="older">Older than {recentDays} days</option>
                  <option value="never">No tasks</option>
                </select>
              </label>
              <label className="block text-xs font-medium text-slate-500 dark:text-slate-400">
                Tasks
                <select className={selectCls} value={get("empty")} onChange={(e) => update({ empty: e.target.value })}>
                  <option value="">Any</option>
                  <option value="false">Has tasks</option>
                  <option value="true">Empty plans</option>
                </select>
              </label>
              {anyFilter && (
                <div className="flex items-end">
                  <button
                    type="button"
                    className="btn-secondary w-full py-2"
                    onClick={() => {
                      setSearch("");
                      setParams(new URLSearchParams(), { replace: true });
                    }}
                  >
                    Clear filters
                  </button>
                </div>
              )}
            </div>

            <div className={`overflow-x-auto ${loading ? "opacity-60" : ""}`} aria-busy={loading}>
              <table className="w-full text-sm">
                <thead>
                  <tr className="bg-white text-xs uppercase tracking-wide text-slate-400 dark:bg-slate-800 dark:text-slate-500">
                    {columns.map((c) => {
                      const active = c.sort === sort;
                      return (
                        <th
                          key={c.key}
                          aria-sort={active ? (dir === "asc" ? "ascending" : "descending") : "none"}
                          className={`px-3 py-3 font-medium first:pl-5 last:pr-5 ${c.align === "right" ? "text-right" : "text-left"}`}
                        >
                          {c.sort ? (
                            <button
                              type="button"
                              onClick={() => onSort(c.sort!)}
                              className={`inline-flex items-center gap-1 uppercase tracking-wide hover:text-slate-600 dark:hover:text-slate-300 ${
                                c.align === "right" ? "flex-row-reverse" : ""
                              } ${active ? "text-slate-600 dark:text-slate-300" : ""}`}
                            >
                              <span>{c.header}</span>
                              <SortIcon state={active ? dir : "none"} />
                            </button>
                          ) : (
                            <span>{c.header}</span>
                          )}
                        </th>
                      );
                    })}
                  </tr>
                </thead>
                <tbody>
                  {data.items.length === 0 ? (
                    <tr>
                      <td colSpan={columns.length} className="px-5 py-6 text-center text-slate-400 dark:text-slate-500">
                        No plans match these filters.
                      </td>
                    </tr>
                  ) : (
                    data.items.map((p) => (
                      <tr key={p.id} className="border-t border-slate-100 dark:border-slate-700">
                        {columns.map((c) => (
                          <td
                            key={c.key}
                            className={`px-3 py-3 align-top text-slate-600 first:pl-5 last:pr-5 dark:text-slate-300 ${
                              c.align === "right" ? "text-right tabular-nums" : ""
                            }`}
                          >
                            {c.render(p)}
                          </td>
                        ))}
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 px-5 py-3 dark:border-slate-700">
              <span className="text-sm tabular-nums text-slate-500 dark:text-slate-400">
                {total === 0 ? "0 plans" : `${from.toLocaleString()}–${to.toLocaleString()} of ${total.toLocaleString()}`}
              </span>
              <div className="flex gap-2">
                <button
                  type="button"
                  className="btn-secondary px-3 py-1.5"
                  disabled={page <= 1 || loading}
                  onClick={() => update({ page: page - 1 > 1 ? String(page - 1) : null }, false)}
                >
                  ‹ Previous
                </button>
                <button
                  type="button"
                  className="btn-secondary px-3 py-1.5"
                  disabled={page >= lastPage || loading}
                  onClick={() => update({ page: String(page + 1) }, false)}
                >
                  Next ›
                </button>
              </div>
            </div>
          </section>

          <p className="text-xs text-slate-500 dark:text-slate-400">
            A plan is "quiet" when its newest task was created more than {recentDays} days ago. A "+" after a task
            count means the plan was too large to count in full.
          </p>
        </>
      )}

      {!data && loading && !error && !forbidden && (
        <div className="text-sm text-slate-500 dark:text-slate-400">Loading…</div>
      )}
    </div>
  );
}
