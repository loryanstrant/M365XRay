import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, Cell, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, ApiError } from "../api/client";
import type {
  GroupActivityItem,
  GroupActivityKind,
  GroupActivityListResponse,
  GroupActivitySortKey,
  GroupActivityState,
} from "../api/groupActivity";
import ChartCard from "../components/ChartCard";
import ChartTooltip from "../components/ChartTooltip";
import { barGradId } from "../components/chartTheme";
import ConcernFilterBanner, { useConcernParam } from "../components/ConcernFilterBanner";
import EmptyState from "../components/EmptyState";
import GroupActivityStateMark, { ACTIVITY_SOURCE_LABEL, ACTIVITY_STATE_LOOK } from "../components/GroupActivityState";
import KpiCard from "../components/KpiCard";
import { DirectorySummary, DirectoryTools, useDirectoryColumns, useResultStart } from "./DirectoryTools";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { fmtDate } from "../lib/format";
import { FreshnessLine, LastRunWarning } from "./GroupsPage";

const PAGE_SIZE = 50;
const FILTER_KEYS = ["q", "state", "kind", "sort", "dir", "page"] as const;
const STATES = Object.keys(ACTIVITY_STATE_LOOK) as GroupActivityState[];
const KIND_LABEL: Record<GroupActivityKind, string> = {
  team: "Team",
  engage: "Viva Engage community",
  group: "Microsoft 365 group",
};

/** New sorts start in the most useful direction: names and states A→Z, numbers/dates high→low. */
const DEFAULT_DIR: Record<GroupActivitySortKey, "asc" | "desc"> = {
  display_name: "asc",
  state: "desc",
  last_activity: "desc",
  mailbox: "desc",
  files: "desc",
  engage: "desc",
  planner: "desc",
  teams: "desc",
  created: "desc",
  last_mail: "desc",
  last_teams: "desc",
  messages: "desc",
};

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

function Count({ active, n, suffix }: { active: boolean | null; n: number | null; suffix: string }) {
  if (active === null || n === null) return <span className="text-slate-400 dark:text-slate-500">—</span>;
  return (
    <span className={`whitespace-nowrap ${active ? "" : "text-slate-400 dark:text-slate-500"}`}>
      <span aria-hidden>{active ? "●" : "○"}</span> {n.toLocaleString()} {suffix}
    </span>
  );
}

function DateCell({ value }: { value: string | null }) {
  return value ? <span className="whitespace-nowrap">{fmtDate(value)}</span> : <span className="text-slate-400 dark:text-slate-500">—</span>;
}

interface Col {
  key: string;
  header: string;
  sort?: GroupActivitySortKey;
  align?: "right";
  render: (g: GroupActivityItem) => React.ReactNode;
}

export default function GroupActivityPage() {
  const { demoLoaded } = useDemoStatus();
  const concern = useConcernParam();
  const [params, setParams] = useSearchParams();
  const [data, setData] = useState<GroupActivityListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [forbidden, setForbidden] = useState(false);

  const get = (k: string) => params.get(k) ?? "";
  const sort = (get("sort") || "display_name") as GroupActivitySortKey;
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
    if (concern) q.set("concern", concern);
    q.set("sort", sort);
    q.set("order", dir);
    q.set("page", String(page));
    q.set("page_size", String(PAGE_SIZE));
    q.delete("dir");
    return q.toString();
  }, [params, sort, dir, page, concern]);

  useEffect(() => {
    let live = true;
    setLoading(true);
    api<GroupActivityListResponse>(`/inventory/group-activity?${query}`)
      .then((d) => {
        if (!live) return;
        setData(d);
        setError(null);
      })
      .catch((e) => {
        if (!live) return;
        if (e instanceof ApiError && e.status === 403) setForbidden(true);
        else setError(e instanceof Error ? e.message : "Couldn't load group activity");
      })
      .finally(() => live && setLoading(false));
    return () => {
      live = false;
    };
  }, [query, demoLoaded]);

  const summary = data?.summary;
  const fresh = data?.freshness;
  const th = data?.thresholds;
  const total = data?.total ?? 0;
  const from = total === 0 ? 0 : (page - 1) * PAGE_SIZE + 1;
  const to = Math.min(total, page * PAGE_SIZE);
  const lastPage = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const anyFilter = ["q", "state", "kind"].some((k) => params.get(k));
  const reportMissing = data ? !data.sources.find((s) => s.id === "report")?.collected : false;

  function onSort(key: GroupActivitySortKey) {
    if (key === sort) update({ sort: key, dir: dir === "asc" ? "desc" : "asc" });
    else update({ sort: key, dir: DEFAULT_DIR[key] });
  }

  const stateCount = (s: GroupActivityState) => summary?.states.find((x) => x.state === s)?.count ?? 0;
  const stateData = (summary?.states ?? []).map((s) => ({ key: s.state, name: ACTIVITY_STATE_LOOK[s.state].word, value: s.count }));
  const workloadData = (summary?.workloads ?? []).map((w) => ({ key: w.id, name: w.label, value: w.count, window: w.window }));
  const pct = (n: number) => (summary?.total ? `${Math.round((100 * n) / summary.total)}%` : "—");

  const allColumns: Col[] = [
    {
      key: "name",
      header: "Group",
      sort: "display_name",
      render: (g) => (
        <div className="w-52 xl:w-64">
          <Link
            to={`/groups/${encodeURIComponent(g.id)}`}
            title={g.display_name ?? undefined}
            className="block truncate font-medium text-brand-700 hover:underline dark:text-brand-400"
          >
            {g.display_name || g.id}
          </Link>
          <span className="text-xs text-slate-500 dark:text-slate-400">{KIND_LABEL[g.kind]}</span>
        </div>
      ),
    },
    {
      key: "state",
      header: "State",
      sort: "state",
      render: (g) => <GroupActivityStateMark state={g.activity_state} reason={g.activity_reason} />,
    },
    {
      key: "last",
      header: "Last activity",
      sort: "last_activity",
      render: (g) => (
        <div>
          <DateCell value={g.last_activity_at} />
          {g.last_activity_source && (
            <div className="text-xs text-slate-500 dark:text-slate-400">{ACTIVITY_SOURCE_LABEL[g.last_activity_source]}</div>
          )}
        </div>
      ),
    },
    {
      key: "mailbox",
      header: "Mail received",
      sort: "mailbox",
      render: (g) => <Count active={g.mailbox_active} n={g.mailbox_received_count} suffix="" />,
    },
    { key: "last_mail", header: "Last mail", sort: "last_mail", render: (g) => <DateCell value={g.mailbox_activity_at} /> },
    {
      key: "files",
      header: "Files active",
      sort: "files",
      render: (g) => <Count active={g.sharepoint_active} n={g.sharepoint_active_file_count} suffix="" />,
    },
    {
      key: "engage",
      header: "Engage posts",
      sort: "engage",
      render: (g) => <Count active={g.engage_active} n={g.engage_posted_count} suffix="" />,
    },
    { key: "planner", header: "Last Planner task", sort: "planner", render: (g) => <DateCell value={g.planner_activity_at} /> },
    { key: "last_teams", header: "Last Teams activity", sort: "last_teams", render: (g) => <DateCell value={g.teams_usage_at} /> },
    {
      key: "messages",
      header: "Channel messages",
      sort: "messages",
      render: (g) => <Count active={g.teams_message_count === null ? null : g.teams_message_count > 0} n={g.teams_message_count} suffix="" />,
    },
    { key: "teams", header: "Last channel created", sort: "teams", render: (g) => <DateCell value={g.teams_activity_at} /> },
    { key: "created", header: "Created", sort: "created", align: "right", render: (g) => <DateCell value={g.created_at} /> },
  ];

  const { columns, chooser, hiddenSort } = useDirectoryColumns(allColumns, sort);
  const results = useResultStart(page);
  const selectCls = "input mt-1";

  return (
    <div className="min-w-0 space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Group activity</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          How recently each Microsoft 365 group, Team and Viva Engage community was used, judged on the newest of
          its mail, SharePoint files, Viva Engage, Planner and channel activity, so you can find the ones nobody
          uses any more.
        </p>
        <div className="mt-2">
          <FreshnessLine freshness={fresh} what="Group activity" />
        </div>
      </div>

      <ConcernFilterBanner />

      {error && (
        <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{error}</div>
      )}

      {forbidden && (
        <EmptyState title="Organisation-wide views aren't included in your access">
          Ask your administrator if you need the group activity view.
        </EmptyState>
      )}

      {data && summary && summary.total === 0 && !anyFilter && !concern && (
        <EmptyState title="No group activity yet">
          This page fills in after the Groups collector has run and a collection run has finished. Add the Group
          mailbox activity collector for mail, files and Viva Engage. An administrator can run them from{" "}
          <Link to="/run-history" className="font-semibold underline">
            Run history
          </Link>{" "}
          or{" "}
          <Link to="/settings" className="font-semibold underline">
            Settings
          </Link>
          .
        </EmptyState>
      )}

      {data && summary && (summary.total > 0 || anyFilter || concern) && (
        <>
          <LastRunWarning freshness={fresh} what="Group mailbox activity" />

          {reportMissing && (
            <EmptyState title="The groups activity report hasn't been collected">
              Without it a group with no other recent activity shows as Unknown, because newer mail or file use
              can't be ruled out. Run the Group mailbox activity collector from{" "}
              <Link to="/run-history" className="font-semibold underline">
                Run history
              </Link>
              .
            </EmptyState>
          )}

          <DirectorySummary title="Group totals, activity states and workloads">
          <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-5">
            <KpiCard label="Groups" value={summary.total.toLocaleString()} info="Microsoft 365 groups (including Teams and Viva Engage communities). Security and distribution groups aren't included: the activity report covers Microsoft 365 groups only." />
            <KpiCard
              label="Active"
              value={stateCount("active").toLocaleString()}
              hint={`● ${pct(stateCount("active"))}`}
              info={`Activity within ${th?.active_days} days.`}
            />
            <KpiCard
              label="Dormant"
              value={stateCount("dormant").toLocaleString()}
              hint={`◐ ${pct(stateCount("dormant"))}`}
              info={`Latest activity ${th?.active_days} to ${th?.dormant_days} days ago.`}
            />
            <KpiCard
              label="Inactive"
              value={stateCount("inactive").toLocaleString()}
              hint={`◔ ${pct(stateCount("inactive"))}`}
              info={`Latest activity ${th?.dormant_days} to ${th?.inactive_days} days ago.`}
            />
            <KpiCard
              label="Stale"
              value={stateCount("stale").toLocaleString()}
              hint={`○ ${pct(stateCount("stale"))}`}
              info={`No activity for ${th?.inactive_days} days or more: candidates to archive or delete. Each is a Stale group concern.`}
            />
          </div>

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <ChartCard
              title="Groups by activity state"
              subtitle="Choose a bar to list its groups"
              info={`Active: latest activity under ${th?.active_days} days ago. Dormant: under ${th?.dormant_days}. Inactive: under ${th?.inactive_days}. Stale: ${th?.inactive_days} days or more. Unknown: not enough evidence (the groups activity report hasn't been collected). The thresholds are in Settings, under Concern thresholds.`}
            >
              <div style={{ height: 240 }}>
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={stateData} layout="vertical" margin={{ top: 0, right: 48, bottom: 0, left: 8 }}>
                    <CartesianGrid horizontal={false} strokeOpacity={0.15} />
                    <XAxis type="number" allowDecimals={false} tick={{ fontSize: 11, fill: "currentColor" }} className="text-slate-400" />
                    <YAxis
                      type="category"
                      dataKey="name"
                      width={80}
                      tick={{ fontSize: 12, fill: "currentColor" }}
                      className="text-slate-600 dark:text-slate-300"
                    />
                    <Tooltip content={<ChartTooltip />} cursor={{ fillOpacity: 0.06 }} />
                    <Bar
                      dataKey="value"
                      name="Groups"
                      radius={[0, 4, 4, 0]}
                      isAnimationActive={false}
                      cursor="pointer"
                      onClick={(d: { key?: string }) => d?.key && update({ state: get("state") === d.key ? null : d.key })}
                    >
                      {stateData.map((d) => (
                        <Cell
                          key={d.key}
                          fill={ACTIVITY_STATE_LOOK[d.key as GroupActivityState].fill}
                          fillOpacity={get("state") && get("state") !== d.key ? 0.35 : 1}
                        />
                      ))}
                      <LabelList dataKey="value" position="right" className="fill-slate-600 text-xs dark:fill-slate-300" />
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </ChartCard>
            <ChartCard
              title="Groups with recent activity, by workload"
              subtitle="Mail, files and Viva Engage cover the report period; Teams, Planner and new channels the Active window"
              info="SharePoint files and Viva Engage come from the groups activity report (180 days). Mail also counts a group whose newest conversation is that recent. Teams activity is the later of the Teams usage report and the newest channel message. Planner counts groups whose newest task was created, and Teams channels groups whose newest channel was created, within the Active window."
            >
              <div style={{ height: 240 }}>
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={workloadData} layout="vertical" margin={{ top: 0, right: 48, bottom: 0, left: 8 }}>
                    <CartesianGrid horizontal={false} strokeOpacity={0.15} />
                    <XAxis type="number" allowDecimals={false} tick={{ fontSize: 11, fill: "currentColor" }} className="text-slate-400" />
                    <YAxis
                      type="category"
                      dataKey="name"
                      width={120}
                      tick={{ fontSize: 12, fill: "currentColor" }}
                      className="text-slate-600 dark:text-slate-300"
                    />
                    <Tooltip content={<ChartTooltip />} cursor={{ fillOpacity: 0.06 }} />
                    <Bar dataKey="value" name="Groups" radius={[0, 4, 4, 0]} isAnimationActive={false}>
                      {workloadData.map((d) => (
                        <Cell key={d.key} fill={`url(#${barGradId(0)})`} />
                      ))}
                      <LabelList dataKey="value" position="right" className="fill-slate-600 text-xs dark:fill-slate-300" />
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </ChartCard>
          </div>

          </DirectorySummary>
          <section className="card min-w-0 pt-4">
            <DirectoryTools
              id="group-activity"
              search={search}
              setSearch={setSearch}
              placeholder="Search groups"
              filterCount={[get("state"), get("kind")].filter(Boolean).length}
              clear={anyFilter ? () => { setSearch(""); update({ q: null, state: null, kind: null }); } : undefined}
              status={<span className="muted tabular-nums" role="status">{total.toLocaleString()} groups</span>}
              chooser={chooser}
              hiddenSort={hiddenSort}
              dir={dir}
            >
              <label className="block text-xs font-medium text-slate-500 dark:text-slate-400">
                State
                <select className={selectCls} value={get("state")} onChange={(e) => update({ state: e.target.value })}>
                  <option value="">Any state</option>
                  {STATES.map((s) => (
                    <option key={s} value={s}>
                      {ACTIVITY_STATE_LOOK[s].word}
                    </option>
                  ))}
                </select>
              </label>
              <label className="block text-xs font-medium text-slate-500 dark:text-slate-400">
                Type
                <select className={selectCls} value={get("kind")} onChange={(e) => update({ kind: e.target.value })}>
                  <option value="">Any type</option>
                  {(Object.keys(KIND_LABEL) as GroupActivityKind[]).map((k) => (
                    <option key={k} value={k}>
                      {KIND_LABEL[k]}
                    </option>
                  ))}
                </select>
              </label>
            </DirectoryTools>

            <div ref={results} role="region" aria-label="Group activity results" tabIndex={0} className={`overflow-x-auto ${loading ? "opacity-60" : ""}`} aria-busy={loading}>
              <table className="w-full text-sm" aria-label="Group activity">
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
                        No groups match these filters.
                      </td>
                    </tr>
                  ) : (
                    data.items.map((g) => (
                      <tr key={g.id} className="border-t border-slate-100 dark:border-slate-700">
                        {columns.map((c) => (
                          <td
                            key={c.key}
                            className={`px-3 py-3 align-top text-slate-600 first:pl-5 last:pr-5 dark:text-slate-300 ${
                              c.align === "right" ? "text-right tabular-nums" : ""
                            }`}
                          >
                            {c.render(g)}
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
                {total === 0 ? "0 groups" : `${from.toLocaleString()}–${to.toLocaleString()} of ${total.toLocaleString()}`}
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
            The state is judged on the newest of: the last conversation in the group mailbox, Teams activity (including
            channel messages), site files, list items, Viva Engage, the groups activity report's date (mail, files or
            Viva Engage; it can't say which), the newest Planner task, the newest channel created, the group's renewal
            and its creation. Mail, files and posts show the counts over the last{" "}
            {data.items[0]?.report_period_days ?? 180} days; channel messages (posts and replies) over the last 30.
          </p>
        </>
      )}

      {!data && loading && !error && !forbidden && (
        <div className="text-sm text-slate-500 dark:text-slate-400">Loading…</div>
      )}
    </div>
  );
}
