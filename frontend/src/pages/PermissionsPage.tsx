import { useEffect, useState } from "react";
import { api, ApiError } from "../api/client";
import EmptyState from "../components/EmptyState";
import KpiCard from "../components/KpiCard";
import { LoadDemoDataButton } from "../components/DemoDataCard";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { fmtDateTime } from "../lib/format";

// Permission catalogue (issue #23): admin only. The server refuses everyone else.
// Sorting, filtering and paging are all done by the API (/inventory/permissions).

interface PermissionRow {
  resource_app_id: string;
  resource_name: string | null;
  permission_id: string;
  type: "Role" | "Scope";
  type_label: string;
  value: string | null;
  display_name: string | null;
  description: string | null;
  admin_consent_required: boolean | null;
  is_enabled: boolean | null;
  is_broad_scope: boolean;
  is_write: boolean;
}

interface PermissionPage {
  permissions: PermissionRow[];
  total: number;
  page: number;
  page_size: number;
  resources: { app_id: string; name: string; count: number }[];
  summary: {
    permissions: number;
    application: number;
    delegated: number;
    broad_scope: number;
    write: number;
    resources: number;
  };
  freshness: { collected_at: string | null; last_run_status: string | null; last_run_reason: string | null };
}

type SortKey = "value" | "resource" | "type" | "display_name" | "admin_consent";
const PAGE_SIZE = 50;

const COLUMNS: { key: SortKey; label: string }[] = [
  { key: "value", label: "Permission" },
  { key: "resource", label: "Resource" },
  { key: "type", label: "Type" },
  { key: "display_name", label: "Display name" },
  { key: "admin_consent", label: "Admin consent" },
];

const SELECT =
  "rounded border border-slate-200 bg-white px-2 py-1.5 text-sm dark:border-slate-600 dark:bg-slate-800";

export default function PermissionsPage() {
  const [data, setData] = useState<PermissionPage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [search, setSearch] = useState("");
  const [resource, setResource] = useState("");
  const [type, setType] = useState("");
  const [consent, setConsent] = useState("");
  const [risk, setRisk] = useState("");
  const [sort, setSort] = useState<SortKey>("value");
  const [order, setOrder] = useState<"asc" | "desc">("asc");
  const [page, setPage] = useState(1);
  const { demoLoaded } = useDemoStatus();

  useEffect(() => {
    const t = setTimeout(() => {
      setSearch(q);
      setPage(1);
    }, 250);
    return () => clearTimeout(t);
  }, [q]);

  useEffect(() => {
    const p = new URLSearchParams({ sort, order, page: String(page), page_size: String(PAGE_SIZE) });
    if (search) p.set("q", search);
    if (resource) p.set("resource", resource);
    if (type) p.set("type", type);
    if (consent) p.set("consent", consent);
    if (risk) p.set("risk", risk);
    api<PermissionPage>(`/inventory/permissions?${p}`)
      .then((d) => {
        setData(d);
        setError(null);
      })
      .catch((e) =>
        setError(e instanceof ApiError && e.status === 403
          ? "The permission catalogue is for administrators."
          : "Couldn't load the permission catalogue."),
      );
  }, [search, resource, type, consent, risk, sort, order, page]);

  const reset = <T,>(set: (v: T) => void) => (v: T) => {
    set(v);
    setPage(1);
  };
  const toggleSort = (key: SortKey) => {
    if (key === sort) setOrder(order === "asc" ? "desc" : "asc");
    else {
      setSort(key);
      setOrder("asc");
    }
    setPage(1);
  };

  const s = data?.summary;
  const pages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1;
  const empty = s && s.permissions === 0;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Permission catalogue</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          What every permission ID means: the application permissions (app roles) and delegated
          permissions of Microsoft Graph and the other resources your apps use, with whether they
          need admin consent and which are broad (<code className="font-mono text-xs">.All</code>)
          or can write.
        </p>
      </div>

      {error && (
        <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">
          {error}
        </div>
      )}

      {empty && (
        <>
          <EmptyState title="No permissions collected yet">
            This page fills in once Permission names (
            <code className="font-mono text-xs">reference.permissions</code>) has run. It needs{" "}
            <code className="font-mono text-xs">Application.Read.All</code>; run it from Run history
            {demoLoaded === false ? ", or load fictional demo data to look around." : "."}
          </EmptyState>
          {demoLoaded === false && <LoadDemoDataButton />}
        </>
      )}

      {s && !empty && data && (
        <>
          {data.freshness.last_run_status &&
            !["succeeded"].includes(data.freshness.last_run_status) && (
              <EmptyState title={`The last Permission names run: ${data.freshness.last_run_status}`}>
                {data.freshness.last_run_reason ?? "See Run history for details."} The catalogue is
                from the last successful collection.
              </EmptyState>
            )}
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <KpiCard label="Permissions" value={s.permissions.toLocaleString()} hint={`${s.resources} resources`} />
            <KpiCard
              label="Application / delegated"
              value={`${s.application.toLocaleString()} / ${s.delegated.toLocaleString()}`}
              hint="App roles and scopes"
            />
            <KpiCard label="Broad (.All)" value={s.broad_scope.toLocaleString()} hint="Reach every object of their kind" />
            <KpiCard label="Can write" value={s.write.toLocaleString()} hint="Write, ReadWrite or FullControl" />
          </div>

          <div className="card space-y-4 p-4">
            <div className="flex flex-wrap items-end gap-3">
              <label className="text-sm">
                <span className="block text-xs text-slate-500 dark:text-slate-400">Search</span>
                <input
                  className="input w-64"
                  value={q}
                  onChange={(e) => setQ(e.target.value)}
                  placeholder="Name, description or ID"
                  aria-label="Search permissions"
                />
              </label>
              <label className="text-sm">
                <span className="block text-xs text-slate-500 dark:text-slate-400">Resource</span>
                <select className={SELECT} value={resource} onChange={(e) => reset(setResource)(e.target.value)}>
                  <option value="">All resources</option>
                  {data.resources.map((r) => (
                    <option key={r.app_id} value={r.app_id}>
                      {r.name} ({r.count})
                    </option>
                  ))}
                </select>
              </label>
              <label className="text-sm">
                <span className="block text-xs text-slate-500 dark:text-slate-400">Type</span>
                <select className={SELECT} value={type} onChange={(e) => reset(setType)(e.target.value)}>
                  <option value="">All types</option>
                  <option value="Role">Application</option>
                  <option value="Scope">Delegated</option>
                </select>
              </label>
              <label className="text-sm">
                <span className="block text-xs text-slate-500 dark:text-slate-400">Admin consent</span>
                <select className={SELECT} value={consent} onChange={(e) => reset(setConsent)(e.target.value)}>
                  <option value="">Any</option>
                  <option value="admin">Required</option>
                  <option value="user">Not required</option>
                </select>
              </label>
              <label className="text-sm">
                <span className="block text-xs text-slate-500 dark:text-slate-400">Risk</span>
                <select className={SELECT} value={risk} onChange={(e) => reset(setRisk)(e.target.value)}>
                  <option value="">Any</option>
                  <option value="any">Broad or write</option>
                  <option value="broad">Broad (.All)</option>
                  <option value="write">Can write</option>
                </select>
              </label>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead>
                  <tr className="border-b border-slate-200 text-xs uppercase text-slate-500 dark:border-slate-700 dark:text-slate-400">
                    {COLUMNS.map((c) => (
                      <th key={c.key} className="px-2 py-2 font-semibold" aria-sort={sort === c.key ? (order === "asc" ? "ascending" : "descending") : "none"}>
                        <button type="button" onClick={() => toggleSort(c.key)} className="uppercase hover:underline">
                          {c.label}
                          {sort === c.key && <span aria-hidden> {order === "asc" ? "▲" : "▼"}</span>}
                        </button>
                      </th>
                    ))}
                    <th className="px-2 py-2 font-semibold">Risk</th>
                    <th className="px-2 py-2 font-semibold">Description</th>
                  </tr>
                </thead>
                <tbody>
                  {data.permissions.map((p) => (
                    <tr key={`${p.resource_app_id}-${p.type}-${p.permission_id}`} className="border-b border-slate-100 align-top dark:border-slate-800">
                      <td className="px-2 py-2 font-mono text-xs" title={p.permission_id}>
                        {p.value ?? p.permission_id}
                        {p.is_enabled === false && (
                          <span className="ml-1 text-slate-400">(disabled)</span>
                        )}
                      </td>
                      <td className="px-2 py-2">{p.resource_name ?? p.resource_app_id}</td>
                      <td className="px-2 py-2 whitespace-nowrap">{p.type_label}</td>
                      <td className="px-2 py-2">{p.display_name ?? "—"}</td>
                      <td className="px-2 py-2 whitespace-nowrap">
                        {p.admin_consent_required === null ? (
                          "—"
                        ) : p.admin_consent_required ? (
                          <span className="text-amber-700 dark:text-amber-400"><span aria-hidden>◐</span> Required</span>
                        ) : (
                          <span><span aria-hidden>○</span> Not required</span>
                        )}
                      </td>
                      <td className="px-2 py-2 whitespace-nowrap">
                        {p.is_broad_scope && <span className="mr-2 text-amber-700 dark:text-amber-400"><span aria-hidden>▲</span> Broad</span>}
                        {p.is_write && <span className="text-red-700 dark:text-red-400"><span aria-hidden>✎</span> Write</span>}
                        {!p.is_broad_scope && !p.is_write && <span className="text-slate-400">—</span>}
                      </td>
                      <td className="max-w-md px-2 py-2 text-slate-600 dark:text-slate-300">{p.description ?? "—"}</td>
                    </tr>
                  ))}
                  {data.permissions.length === 0 && (
                    <tr>
                      <td colSpan={7} className="px-2 py-6 text-center text-slate-500 dark:text-slate-400">
                        No permissions match these filters.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>

            <div className="flex items-center justify-between text-sm text-slate-500 dark:text-slate-400">
              <span>
                {data.total.toLocaleString()} permissions
                {data.freshness.collected_at && <> · collected {fmtDateTime(data.freshness.collected_at)}</>}
              </span>
              <span className="flex items-center gap-2">
                <button className="btn-secondary" disabled={page <= 1} onClick={() => setPage(page - 1)}>
                  Previous
                </button>
                Page {page} of {pages}
                <button className="btn-secondary" disabled={page >= pages} onClick={() => setPage(page + 1)}>
                  Next
                </button>
              </span>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
