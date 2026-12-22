import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, ApiError } from "../api/client";
import ChartCard from "../components/ChartCard";
import DataTable, { type Column } from "../components/DataTable";
import { LoadDemoDataButton } from "../components/DemoDataCard";
import ConcernFilterBanner, { useConcernParam } from "../components/ConcernFilterBanner";
import EmptyState from "../components/EmptyState";
import KpiCard from "../components/KpiCard";
import { TabBar } from "../components/InventoryBits";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { fmtDate, fmtDateTime } from "../lib/format";

// Admin roles (issue #24): admin only. The server refuses everyone else
// (/admin/roles/*, api/routers/admin_roles.py); the route guard only hides the page.

type PrincipalType = "user" | "group" | "servicePrincipal" | "unknown";
type Activity = "active" | "inactive" | "never_signed_in" | "unknown";

interface RoleRow {
  role_id: string;
  role_name: string | null;
  privileged: boolean | null;
  assignments: number;
  active: number;
  eligible: number;
  permanent: number;
  time_bound: number;
  users: number;
  groups: number;
  service_principals: number;
}

interface Status {
  sign_in_activity: { available: boolean; reason: string | null };
  inactive_days: number;
  pim: boolean | null;
  is_privileged_available: boolean | null;
  notes: string[];
  eligible_skipped_reason: string | null;
  freshness: {
    last_success_at: string | null;
    last_run_at: string | null;
    last_run_status: "succeeded" | "partial" | "failed" | "skipped" | "running" | null;
    last_run_reason: string | null;
  };
}

interface Summary extends Status {
  totals: {
    assignments: number;
    active: number;
    eligible: number;
    permanent: number;
    time_bound: number;
    privileged_permanent: number;
    roles_in_use: number;
    principals: number;
    inactive_admins: number;
  };
  by_principal_type: { type: PrincipalType; count: number }[];
  roles: RoleRow[];
}

interface AssignmentRow {
  id: string;
  kind: "active" | "eligible";
  source: string;
  role_id: string;
  role_name: string | null;
  role_privileged: boolean | null;
  principal_id: string;
  principal_type: PrincipalType;
  principal_name: string | null;
  principal_upn: string | null;
  account_enabled: boolean | null;
  scope: string;
  assignment_type: string | null;
  member_type: string | null;
  permanent: boolean;
  start_at: string | null;
  end_at: string | null;
  activity_state: Activity | null;
  last_sign_in: string | null;
  demo: boolean;
}

interface InactiveAdmin {
  id: string;
  display_name: string | null;
  user_principal_name: string | null;
  account_enabled: boolean | null;
  activity_state: Activity;
  last_sign_in: string | null;
  roles: { role_name: string | null; kind: string; permanent: boolean; privileged: boolean | null }[];
  privileged: boolean;
  demo: boolean;
}

const RUN_STATE: Record<string, { mark: string; word: string }> = {
  succeeded: { mark: "●", word: "Succeeded" },
  partial: { mark: "◐", word: "Partly succeeded" },
  running: { mark: "◐", word: "In progress" },
  failed: { mark: "○", word: "Failed" },
  skipped: { mark: "○", word: "Skipped" },
};
const TYPE_LABEL: Record<PrincipalType, string> = {
  user: "User",
  group: "Group",
  servicePrincipal: "Service principal",
  unknown: "Unknown",
};
const ACTIVITY: Record<Activity, { mark: string; word: string; tone: string }> = {
  active: { mark: "●", word: "Active", tone: "text-emerald-700 dark:text-emerald-400" },
  inactive: { mark: "!", word: "Inactive", tone: "text-amber-700 dark:text-amber-400" },
  never_signed_in: { mark: "○", word: "Never signed in", tone: "text-red-700 dark:text-red-400" },
  unknown: { mark: "–", word: "Not available", tone: "text-slate-400 dark:text-slate-500" },
};

function Mark({ mark, word, tone }: { mark: string; word: string; tone: string }) {
  return (
    <span className={`inline-flex items-center gap-1 whitespace-nowrap text-sm ${tone}`}>
      <span aria-hidden>{mark}</span> {word}
    </span>
  );
}

function Privileged({ value }: { value: boolean | null }) {
  if (value === true) return <Mark mark="◆" word="Privileged" tone="text-red-700 dark:text-red-400" />;
  if (value === false) return <Mark mark="◇" word="Standard" tone="text-slate-600 dark:text-slate-300" />;
  return <Mark mark="–" word="Not flagged" tone="text-slate-400 dark:text-slate-500" />;
}

function PrincipalLink({ a }: { a: AssignmentRow }) {
  const name = a.principal_name || a.principal_upn || a.principal_id;
  const to = a.principal_type === "user" ? `/users/${a.principal_id}` : a.principal_type === "group" ? `/groups/${a.principal_id}` : null;
  return (
    <>
      {to ? (
        <Link to={to} className="font-medium text-brand-700 hover:underline dark:text-brand-300">
          {name}
        </Link>
      ) : (
        <span className="font-medium">{name}</span>
      )}
      <div className="text-xs text-slate-400 dark:text-slate-500">
        {a.principal_upn ?? ""}
        {a.account_enabled === false && " · disabled"}
      </div>
    </>
  );
}

interface Filters {
  q: string;
  role_id: string;
  kind: string;
  permanence: string;
  principal_type: string;
  privileged: string;
  inactive: string;
}
const NO_FILTERS: Filters = { q: "", role_id: "", kind: "", permanence: "", principal_type: "", privileged: "", inactive: "" };
type SortKey = "principal" | "role" | "kind" | "principal_type" | "permanence" | "end_at" | "last_sign_in" | "privileged";
const PAGE_SIZE = 50;
type AdminTab = "assignments" | "roles" | "inactive";

export default function AdminRolesPage() {
  const { demoLoaded } = useDemoStatus();
  const concern = useConcernParam();
  const [, setParams] = useSearchParams();
  const [tab, setTab] = useState<AdminTab>("assignments");
  const [summary, setSummary] = useState<Summary | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [forbidden, setForbidden] = useState(false);
  const [inactive, setInactive] = useState<InactiveAdmin[]>([]);
  const [filters, setFilters] = useState<Filters>(NO_FILTERS);
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<{ key: SortKey; dir: "asc" | "desc" }>({ key: "principal", dir: "asc" });
  const [page, setPage] = useState(1);
  const [list, setList] = useState<{ items: AssignmentRow[]; total: number } | null>(null);
  const [listError, setListError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    api<Summary>("/admin/roles/summary")
      .then((d) => live && setSummary(d))
      .catch((e) => {
        if (!live) return;
        if (e instanceof ApiError && e.status === 403) setForbidden(true);
        else setError(e instanceof Error ? e.message : "Couldn't load admin roles");
      });
    api<{ items: InactiveAdmin[] }>("/admin/roles/inactive-admins")
      .then((d) => live && setInactive(d.items))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [demoLoaded]);

  useEffect(() => {
    const t = setTimeout(() => setFilters((f) => (f.q === query ? f : { ...f, q: query })), 300);
    return () => clearTimeout(t);
  }, [query]);
  useEffect(() => setPage(1), [filters, sort, concern]);

  useEffect(() => {
    if (!summary || summary.totals.assignments === 0) return;
    let live = true;
    const params = new URLSearchParams();
    (Object.keys(filters) as (keyof Filters)[]).forEach((k) => filters[k] && params.set(k, filters[k]));
    if (concern) params.set("concern", concern);
    params.set("sort", sort.key);
    params.set("order", sort.dir);
    params.set("page", String(page));
    params.set("page_size", String(PAGE_SIZE));
    api<{ items: AssignmentRow[]; total: number }>(`/admin/roles/assignments?${params}`)
      .then((d) => {
        if (!live) return;
        setList(d);
        setListError(null);
      })
      .catch((e) => live && setListError(e instanceof Error ? e.message : "Couldn't load the list"));
    return () => {
      live = false;
    };
  }, [summary, filters, sort, page, concern]);

  const total = summary?.totals.assignments ?? 0;
  const fresh = summary?.freshness;
  const lastRun = fresh?.last_run_status ? RUN_STATE[fresh.last_run_status] : null;
  const lastRunNotOk = ["failed", "skipped", "partial"].includes(fresh?.last_run_status ?? "");
  const pages = list ? Math.max(1, Math.ceil(list.total / PAGE_SIZE)) : 1;
  const anyDemo = list?.items.some((g) => g.demo) ?? false;
  const t = summary?.totals;

  const showAssignments = (preset: Partial<Filters>) => {
    if (concern) {
      setParams((params) => {
        params.delete("concern");
        return params;
      });
    }
    setQuery("");
    setFilters({ ...NO_FILTERS, ...preset });
    setPage(1);
    setTab("assignments");
  };

  const header = (key: SortKey, label: string) => (
    <th scope="col" className="px-3 py-2 text-left">
      <button
        type="button"
        className="inline-flex items-center gap-1 font-semibold hover:text-slate-900 dark:hover:text-white"
        onClick={() =>
          setSort((s) =>
            s.key === key ? { key, dir: s.dir === "asc" ? "desc" : "asc" } : { key, dir: "asc" },
          )
        }
      >
        {label}
        <span aria-hidden className="text-slate-400">
          {sort.key === key ? (sort.dir === "asc" ? "▲" : "▼") : "↕"}
        </span>
        <span className="sr-only">
          {sort.key === key ? (sort.dir === "asc" ? "sorted ascending" : "sorted descending") : "sort"}
        </span>
      </button>
    </th>
  );

  const roleColumns: Column<RoleRow>[] = [
    { key: "role", header: "Role", accessor: (r) => r.role_name ?? r.role_id, render: (r) => (
      <button type="button" className="font-medium text-brand-700 hover:underline dark:text-brand-300" onClick={() => {
        showAssignments({ role_id: r.role_id });
        requestAnimationFrame(() => document.getElementById("assignment-list")?.scrollIntoView({ block: "start" }));
      }}>
        {r.role_name ?? r.role_id}
      </button>
    ) },
    { key: "privileged", header: "Privileged", filter: "select", accessor: (r) => (r.privileged === true ? "Privileged" : r.privileged === false ? "Standard" : "Not flagged"), render: (r) => <Privileged value={r.privileged} /> },
    { key: "active", header: "Active", type: "number", align: "right", accessor: (r) => r.active },
    { key: "eligible", header: "Eligible", type: "number", align: "right", accessor: (r) => r.eligible },
    { key: "permanent", header: "Permanent", type: "number", align: "right", accessor: (r) => r.permanent },
    { key: "time_bound", header: "Time-bound", type: "number", align: "right", accessor: (r) => r.time_bound },
    { key: "users", header: "Users", type: "number", align: "right", accessor: (r) => r.users },
    { key: "groups", header: "Groups", type: "number", align: "right", accessor: (r) => r.groups },
    { key: "sps", header: "Service principals", type: "number", align: "right", accessor: (r) => r.service_principals },
  ];

  const inactiveColumns: Column<InactiveAdmin>[] = [
    { key: "name", header: "Admin", className: "[overflow-wrap:anywhere]", accessor: (u) => u.display_name ?? u.user_principal_name, render: (u) => (
      <>
        <Link to={`/users/${u.id}`} className="font-medium text-brand-700 hover:underline dark:text-brand-300">
          {u.display_name || u.user_principal_name || u.id}
        </Link>
        <div className="text-xs text-slate-400 dark:text-slate-500">
          {u.user_principal_name}
          {u.account_enabled === false && " · disabled"}
        </div>
      </>
    ) },
    { key: "roles", header: "Roles", fill: true, fillShare: "w-1/2", accessor: (u) => u.roles.map((r) => r.role_name).join(", "), render: (u) => (
      <span className="flex flex-wrap gap-1.5">
        {u.roles.map((r, i) => (
          <span key={i} className="max-w-full whitespace-normal rounded-md border border-slate-200 bg-slate-50 px-2 py-1 [overflow-wrap:anywhere] dark:border-slate-600 dark:bg-slate-900/60">
            {r.role_name}
            <span className="text-xs text-slate-600 dark:text-slate-300"> ({r.kind}, {r.permanent ? "permanent" : "time-bound"})</span>
          </span>
        ))}
      </span>
    ) },
    { key: "privileged", header: "Privileged role", filter: "select", accessor: (u) => (u.privileged ? "Yes" : "No"), render: (u) => u.privileged ? <Mark mark="◆" word="Yes" tone="text-red-700 dark:text-red-400" /> : <span>No</span> },
    { key: "last", header: "Last sign-in", type: "date", accessor: (u) => u.last_sign_in, render: (u) => (u.last_sign_in ? fmtDate(u.last_sign_in) : "—") },
    { key: "state", header: "Activity", filter: "select", accessor: (u) => ACTIVITY[u.activity_state].word, render: (u) => <Mark {...ACTIVITY[u.activity_state]} /> },
  ];

  return (
    <div className="mx-auto max-w-[1600px] space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Admin roles</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Who holds Microsoft Entra ID admin roles: active and eligible assignments, permanent or time-bound, for
          users, groups and service principals.
        </p>
      </div>

      {tab === "assignments" && <ConcernFilterBanner />}

      {error && (
        <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{error}</div>
      )}
      {forbidden && (
        <EmptyState title="Admin roles are limited to administrators">Ask your administrator if you need this view.</EmptyState>
      )}

      {summary && total === 0 && (
        <>
          <EmptyState title="No role assignments yet">
            This page fills in once Admin roles (<code className="font-mono text-xs">entra.role_assignments</code>) has
            run. It needs <code className="font-mono text-xs">RoleManagement.Read.Directory</code>
            {demoLoaded === false ? ". You can also load fictional demo data to look around." : "."}
            {lastRun && fresh?.last_run_reason && (
              <span className="mt-2 block">
                Last run: <span aria-hidden>{lastRun.mark}</span> {lastRun.word} — {fresh.last_run_reason}
              </span>
            )}
          </EmptyState>
          {demoLoaded === false && <LoadDemoDataButton />}
        </>
      )}

      {summary && t && total > 0 && fresh && (
        <>
          {lastRunNotOk && lastRun && (
            <EmptyState title={`The last Admin roles run: ${lastRun.mark} ${lastRun.word}`}>
              {fresh.last_run_reason ?? "See Run history for details."} What is shown is from the last successful run.
            </EmptyState>
          )}
          {summary.eligible_skipped_reason && (
            <EmptyState title="Eligible assignments aren't included">
              {summary.eligible_skipped_reason} See the <Link className="underline" to="/setup-guide#permissions">Setup guide</Link>.
            </EmptyState>
          )}
          {summary.is_privileged_available === false && (
            <EmptyState title="Privileged roles aren't flagged">
              Microsoft Graph v1.0 doesn't say which roles are privileged; the flag comes from the beta endpoint, which
              was unavailable on the last run.
            </EmptyState>
          )}
          {!summary.sign_in_activity.available && (
            <EmptyState title="Sign-in activity isn't available in this tenant">
              {summary.sign_in_activity.reason ?? "Last sign-in dates need Microsoft Entra ID P1 or P2 and AuditLog.Read.All."}{" "}
              Inactive admins can't be found without it.
            </EmptyState>
          )}

          <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-5">
            <KpiCard
              label="Role assignments"
              onClick={() => showAssignments({})}
              value={t.assignments.toLocaleString()}
              hint={`${t.principals.toLocaleString()} principals in ${t.roles_in_use.toLocaleString()} roles`}
              info="Every active and eligible directory role assignment, for users, groups and service principals."
            />
            <KpiCard
              label="Active"
              onClick={() => showAssignments({ kind: "active" })}
              value={t.active.toLocaleString()}
              hint={`${t.eligible.toLocaleString()} eligible`}
              info="Active: the role is held now. Eligible: the person can activate it through Privileged Identity Management."
            />
            <KpiCard
              label="Permanent"
              onClick={() => showAssignments({ permanence: "permanent" })}
              value={t.permanent.toLocaleString()}
              hint={`${t.time_bound.toLocaleString()} time-bound`}
              info="Permanent assignments have no end date. Time-bound ones expire."
            />
            <KpiCard
              label="Permanent privileged"
              onClick={() => showAssignments({ kind: "active", permanence: "permanent", privileged: "true" })}
              value={t.privileged_permanent.toLocaleString()}
              hint="Active, no end date"
              info="Standing access to a privileged role. Making these eligible (just in time) reduces risk."
            />
            <KpiCard
              label={`Admins inactive > ${summary.inactive_days} days`}
              onClick={() => setTab("inactive")}
              value={t.inactive_admins.toLocaleString()}
              hint="Includes never signed in"
              info={`Users who hold a role (active or eligible) and have not signed in for more than ${summary.inactive_days} days, or never have.`}
            />
          </div>

          <TabBar<AdminTab>
            label="Admin roles"
            active={tab}
            onChange={setTab}
            tabs={[
              { id: "assignments", label: "All assignments", count: total },
              { id: "roles", label: "Roles", count: t.roles_in_use },
              { id: "inactive", label: `Inactive admins > ${summary.inactive_days} days`, count: t.inactive_admins },
            ]}
          />

          {/* Keep each table mounted so switching tabs preserves its search, filters and sort. */}
          <ChartCard className={tab === "roles" ? "" : "hidden"} title="Roles" size="section" flush subtitle="Choose a role to list its assignments">
            <div className="px-5 pb-4">
              <DataTable
                filterable
                columns={roleColumns}
                rows={summary.roles}
                getRowKey={(r) => r.role_id}
                initialSort={{ key: "role", dir: "asc" }}
                emptyMessage="No roles are assigned."
              />
            </div>
          </ChartCard>

          <ChartCard
            title={`Admins inactive for more than ${summary.inactive_days} days`}
            className={tab === "inactive" ? "" : "hidden"}
            size="section"
            flush
            subtitle={`${inactive.length.toLocaleString()} ${inactive.length === 1 ? "admin" : "admins"}`}
          >
            <div className="px-5 pb-4">
              <DataTable
                filterable
                columns={inactiveColumns}
                rows={inactive}
                getRowKey={(u) => u.id}
                initialSort={{ key: "name", dir: "asc" }}
                emptyMessage={summary.sign_in_activity.available ? "No inactive admins." : "Sign-in activity isn't available."}
              />
            </div>
          </ChartCard>

          <ChartCard
            title="All assignments"
            className={tab === "assignments" ? "" : "hidden"}
            size="section"
            flush
            id="assignment-list"
            subtitle={list ? `${list.total.toLocaleString()} of ${total.toLocaleString()} assignments` : undefined}
          >
            <div className="flex flex-wrap items-end gap-3 px-5 pb-4">
              <label className="text-xs text-slate-500 dark:text-slate-400">
                Search
                <input className="input mt-1 block w-56" value={query} placeholder="Name, UPN or role" onChange={(e) => setQuery(e.target.value)} />
              </label>
              {(
                [
                  ["role_id", "Role", summary.roles.map((r) => [r.role_id, r.role_name ?? r.role_id])],
                  ["kind", "Status", [["active", "Active"], ["eligible", "Eligible"]]],
                  ["permanence", "Duration", [["permanent", "Permanent"], ["time_bound", "Time-bound"]]],
                  ["principal_type", "Principal", (Object.keys(TYPE_LABEL) as PrincipalType[]).map((k) => [k, TYPE_LABEL[k]])],
                  ["privileged", "Role type", [["true", "Privileged"], ["false", "Standard"]]],
                  ["inactive", "Admin activity", [["true", `Inactive > ${summary.inactive_days} days`]]],
                ] as [keyof Filters, string, string[][]][]
              ).map(([key, label, options]) => (
                <label key={key} className="text-xs text-slate-500 dark:text-slate-400">
                  {label}
                  <select
                    className="input mt-1 block max-w-[14rem]"
                    value={filters[key]}
                    onChange={(e) => setFilters((f) => ({ ...f, [key]: e.target.value }))}
                  >
                    <option value="">All</option>
                    {options.map(([v, l]) => (
                      <option key={v} value={v}>
                        {l}
                      </option>
                    ))}
                  </select>
                </label>
              ))}
              {JSON.stringify(filters) !== JSON.stringify(NO_FILTERS) && (
                <button type="button" className="btn-secondary" onClick={() => { setQuery(""); setFilters(NO_FILTERS); }}>
                  Clear filters
                </button>
              )}
            </div>
            {listError && <p className="px-5 text-sm text-red-700 dark:text-red-400">{listError}</p>}
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="border-y border-slate-200 bg-slate-50 text-xs uppercase tracking-wide text-slate-500 dark:border-slate-700 dark:bg-slate-800/60 dark:text-slate-400">
                  <tr>
                    {header("principal", "Principal")}
                    {header("principal_type", "Type")}
                    {header("role", "Role")}
                    {header("privileged", "Role type")}
                    {header("kind", "Status")}
                    {header("permanence", "Duration")}
                    {header("end_at", "Ends")}
                    {header("last_sign_in", "Last sign-in")}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-700/60">
                  {list?.items.length === 0 && (
                    <tr>
                      <td colSpan={8} className="px-3 py-6 text-center text-slate-500 dark:text-slate-400">
                        No assignments match these filters.
                      </td>
                    </tr>
                  )}
                  {list?.items.map((a) => (
                    <tr key={a.id} className="align-top hover:bg-slate-50 dark:hover:bg-slate-800/50">
                      <td className="px-3 py-2"><PrincipalLink a={a} /></td>
                      <td className="px-3 py-2">{TYPE_LABEL[a.principal_type]}{a.member_type === "Group" && <div className="text-xs text-slate-400 dark:text-slate-500">via a group</div>}</td>
                      <td className="px-3 py-2">{a.role_name ?? a.role_id}</td>
                      <td className="px-3 py-2"><Privileged value={a.role_privileged} /></td>
                      <td className="px-3 py-2">
                        {a.kind === "active" ? <Mark mark="●" word={a.assignment_type === "Activated" ? "Active (activated)" : "Active"} tone="text-slate-700 dark:text-slate-200" /> : <Mark mark="◐" word="Eligible" tone="text-brand-700 dark:text-brand-300" />}
                      </td>
                      <td className="px-3 py-2">
                        {a.permanent ? <Mark mark="!" word="Permanent" tone={a.role_privileged ? "text-amber-700 dark:text-amber-400" : "text-slate-700 dark:text-slate-200"} /> : <Mark mark="◷" word="Time-bound" tone="text-slate-700 dark:text-slate-200" />}
                      </td>
                      <td className="px-3 py-2"><span title={fmtDateTime(a.end_at)}>{a.end_at ? fmtDate(a.end_at) : "—"}</span></td>
                      <td className="px-3 py-2">
                        {a.principal_type === "user" && a.activity_state ? (
                          <>
                            <span title={fmtDateTime(a.last_sign_in)}>{a.last_sign_in ? fmtDate(a.last_sign_in) : "—"}</span>
                            <div className="text-xs"><Mark {...ACTIVITY[a.activity_state]} /></div>
                          </>
                        ) : (
                          <span className="text-slate-400 dark:text-slate-500">—</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {list && list.total > PAGE_SIZE && (
              <div className="flex items-center justify-between gap-3 px-5 pt-4 text-sm text-slate-500 dark:text-slate-400">
                <span>Page {page} of {pages}</span>
                <div className="flex gap-2">
                  <button type="button" className="btn-secondary" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>Previous</button>
                  <button type="button" className="btn-secondary" disabled={page >= pages} onClick={() => setPage((p) => p + 1)}>Next</button>
                </div>
              </div>
            )}
            <p className="px-5 pt-4 text-xs text-slate-400 dark:text-slate-500">
              {[
                fresh.last_success_at && `Assignments as of ${fmtDateTime(fresh.last_success_at)}`,
                summary.pim === false && "Without PIM schedules (permanent active assignments only)",
                anyDemo && "◐ Demo data",
              ].filter(Boolean).join(" · ")}
              {lastRun ? ` · ${lastRun.mark} Last run ${lastRun.word.toLowerCase()} ${fmtDateTime(fresh.last_run_at)}` : ""}
            </p>
          </ChartCard>
        </>
      )}
    </div>
  );
}
