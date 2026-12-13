import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, ApiError, getToken } from "../api/client";
import {
  SIGN_IN_BANDS,
  type FacetValue,
  type UserFacets,
  type UserFreshness,
  type UserListResponse,
  type UserSortKey,
  type UserSummary,
} from "../api/users";
import AskAboutButton from "../components/AskAboutButton";
import EmptyState from "../components/EmptyState";
import InventoryColumns from "../components/InventoryColumns";
import InventoryPreview, { PreviewLayout } from "../components/InventoryPreview";
import KpiCard from "../components/KpiCard";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { fmtDate, fmtDateTime } from "../lib/format";
import { stateLook } from "../lib/runStatus";
import CollectionStatus from "../components/CollectionStatus";

const PAGE_SIZE = 50;
const userName = (u: UserSummary) => u.display_name || u.user_principal_name || u.mail || u.id;
const userPath = (u: UserSummary) => `/users/${encodeURIComponent(u.id)}`;

// Filters live in the query string, named as the API names them, so a filtered
// view is a shareable link and the export uses exactly the same filters.
const FILTER_KEYS = [
  "q",
  "user_type",
  "department",
  "company_name",
  "country",
  "office_location",
  "licensed",
  "sku_id",
  "account_enabled",
  "sign_in_band",
] as const;

const DEFAULT_DIR: Partial<Record<UserSortKey, "asc" | "desc">> = {
  created_date_time: "desc",
  last_sign_in: "desc",
};

/** Enabled / disabled as shape + word. */
export function AccountBadge({ enabled }: { enabled: boolean | null | undefined }) {
  if (enabled === null || enabled === undefined) {
    return <span className="text-slate-400 dark:text-slate-500">—</span>;
  }
  return enabled ? (
    <span className="inline-flex items-center gap-1 whitespace-nowrap text-emerald-700 dark:text-emerald-400">
      <span aria-hidden>●</span>Enabled
    </span>
  ) : (
    <span className="inline-flex items-center gap-1 whitespace-nowrap text-red-700 dark:text-red-400">
      <span aria-hidden>✕</span>Disabled
    </span>
  );
}

/** Member / Guest chip. */
export function UserTypeBadge({ type }: { type: string | null | undefined }) {
  if (!type) return <span className="text-slate-400 dark:text-slate-500">—</span>;
  const guest = type.toLowerCase() === "guest";
  return (
    <span
      className={`inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ${
        guest
          ? "bg-amber-50 text-amber-800 dark:bg-amber-900/30 dark:text-amber-300"
          : "bg-slate-100 text-slate-700 dark:bg-slate-700 dark:text-slate-200"
      }`}
    >
      <span aria-hidden>{guest ? "◇" : "◆"}</span>
      {guest ? "Guest" : "Member"}
    </span>
  );
}

/** "Last collected …" plus the last run's outcome as shape + word. */
export function UsersFreshnessLine({ freshness }: { freshness: UserFreshness | undefined }) {
  return <CollectionStatus freshness={freshness} what="Users" />;
}

function FacetSelect({
  label,
  value,
  values,
  onChange,
}: {
  label: string;
  value: string;
  values: FacetValue[] | undefined;
  onChange: (v: string) => void;
}) {
  const named = (values ?? []).filter((f) => f.value);
  return (
    <label className="block text-xs font-medium text-slate-500 dark:text-slate-400">
      {label}
      <select className="input mt-1" value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">Any</option>
        {named.map((f) => (
          <option key={f.value!} value={f.value!}>
            {f.value} ({f.count.toLocaleString()})
          </option>
        ))}
        {/* Keep a value from a shared link selectable even if it has gone. */}
        {value && !named.some((f) => f.value === value) && <option value={value}>{value}</option>}
      </select>
    </label>
  );
}

interface Col {
  key: string;
  header: string;
  sort?: UserSortKey;
  align?: "right";
  render: (u: UserSummary) => ReactNode;
}

function UserPreviewDetails({ user, signInAvailable }: { user: UserSummary; signInAvailable: boolean }) {
  const properties = [
    ["Job title", user.job_title],
    ["Department", user.department],
    ["Company", user.company_name],
    ["Office", user.office_location],
    ["Country", user.country],
    ["Created", fmtDate(user.created_date_time)],
    ["Licences", user.licence_count.toLocaleString()],
    ["Last sign-in", !signInAvailable ? "Not available" : user.last_sign_in ? fmtDateTime(user.last_sign_in) : "Never"],
  ] as const;
  return (
    <>
      <div>
        <h3 className="text-xl font-bold">{userName(user)}</h3>
        {user.display_name && user.user_principal_name && <p className="muted mt-1">{user.user_principal_name}</p>}
        {user.mail && user.mail !== user.user_principal_name && user.mail !== userName(user) && <p className="muted">{user.mail}</p>}
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <UserTypeBadge type={user.user_type} />
          <AccountBadge enabled={user.account_enabled} />
          {user.external_user_state && <span>Invitation: {user.external_user_state}</span>}
        </div>
      </div>
      <dl>
        {properties.map(([label, value]) => (
          <div key={label} className="flex justify-between gap-3 border-b border-slate-200 py-2 dark:border-slate-700">
            <dt className="muted shrink-0">{label}</dt>
            <dd className="min-w-0 text-right font-medium">{value || "—"}</dd>
          </div>
        ))}
      </dl>
    </>
  );
}

export default function UsersPage() {
  const { demoLoaded } = useDemoStatus();
  const [params, setParams] = useSearchParams();
  const [data, setData] = useState<UserListResponse | null>(null);
  const [facets, setFacets] = useState<UserFacets | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [forbidden, setForbidden] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [selected, setSelected] = useState<UserSummary | null>(null);
  const [showColumns, setShowColumns] = useState(false);
  const [visible, setVisible] = useState<string[] | null>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const results = useRef<HTMLDivElement>(null);

  const get = (k: string) => params.get(k) ?? "";
  const sort = (get("sort") || "display_name") as UserSortKey;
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

  // The filters (and sort) as API query parameters; shared by the list and the export.
  const filterQuery = useMemo(() => {
    const q = new URLSearchParams();
    for (const k of FILTER_KEYS) {
      const v = params.get(k);
      if (v) q.set(k, v);
    }
    q.set("sort", sort);
    q.set("order", dir);
    return q;
  }, [params, sort, dir]);

  const listQuery = useMemo(() => {
    const q = new URLSearchParams(filterQuery);
    q.set("page", String(page));
    q.set("page_size", String(PAGE_SIZE));
    return q.toString();
  }, [filterQuery, page]);

  useEffect(() => {
    if (demoLoaded === null) return;
    let live = true;
    api<UserFacets>("/inventory/users/facets")
      .then((f) => live && setFacets(f))
      .catch((e) => {
        if (live && e instanceof ApiError && e.status === 403) setForbidden(true);
      });
    return () => {
      live = false;
    };
  }, [demoLoaded]);

  useEffect(() => {
    if (demoLoaded === null) return;
    let live = true;
    setSelected(null);
    setLoading(true);
    api<UserListResponse>(`/inventory/users?${listQuery}`)
      .then((d) => {
        if (!live) return;
        setData(d);
        if (results.current) results.current.scrollTop = 0;
        setError(null);
      })
      .catch((e) => {
        if (!live) return;
        if (e instanceof ApiError && e.status === 403) setForbidden(true);
        else setError(e instanceof Error ? e.message : "Couldn't load users");
      })
      .finally(() => live && setLoading(false));
    return () => {
      live = false;
    };
  }, [listQuery, demoLoaded]);

  async function exportCsv() {
    // A fetch, not a plain link: the API wants the bearer token in a header.
    setExporting(true);
    try {
      const headers = new Headers();
      const token = getToken();
      if (token) headers.set("Authorization", `Bearer ${token}`);
      const resp = await fetch(`/inventory/users/export.csv?${filterQuery.toString()}`, { headers });
      if (!resp.ok) throw new Error(`Export failed (${resp.status})`);
      const blob = await resp.blob();
      const name =
        /filename="([^"]+)"/.exec(resp.headers.get("Content-Disposition") ?? "")?.[1] ?? "users.csv";
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = name;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Export failed");
    } finally {
      setExporting(false);
    }
  }

  const totals = facets?.totals;
  const signIn = data?.sign_in_activity ?? facets?.sign_in_activity;
  const total = data?.total ?? 0;
  const from = total === 0 ? 0 : (page - 1) * PAGE_SIZE + 1;
  const to = Math.min(total, page * PAGE_SIZE);
  const lastPage = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const anyFilter = FILTER_KEYS.some((k) => params.get(k));
  const noUsers = totals !== undefined && totals.users === 0;

  // One "Licence" select drives two API filters: licensed and sku_id.
  const licenceValue = get("sku_id") ? `sku:${get("sku_id")}` : get("licensed");

  function onSort(key: UserSortKey) {
    if (key === sort) update({ sort: key, dir: dir === "asc" ? "desc" : "asc" });
    else update({ sort: key, dir: DEFAULT_DIR[key] ?? "asc" });
  }

  function preview(user: UserSummary) {
    if (!loading) setSelected(selected === user ? null : user);
  }

  const allColumns: Col[] = [
    {
      key: "name",
      header: "Name",
      sort: "display_name",
      render: (u) => (
        <div className="flex w-56 items-center gap-1">
          <div className="min-w-0 flex-1">
            <button
              ref={selected === u ? trigger : undefined}
              type="button"
              aria-expanded={selected === u}
              aria-controls={selected === u ? "user-preview" : undefined}
              disabled={loading}
              onClick={() => preview(u)}
              title={userName(u)}
              className="block w-full scroll-mt-12 truncate rounded text-left font-semibold text-brand-700 hover:underline dark:text-brand-300"
            >
              <span className="sr-only">Preview </span>{userName(u)}
            </button>
            {u.display_name && u.user_principal_name && (
              <div className="muted truncate text-xs" title={u.user_principal_name}>{u.user_principal_name}</div>
            )}
          </div>
          <Link
            to={userPath(u)}
            aria-label={`Open full details for ${userName(u)}`}
            title="Open full user details"
            className="muted grid h-9 w-8 shrink-0 place-items-center rounded text-xl hover:bg-brand-50 dark:hover:bg-brand-800"
          >
            <span aria-hidden>›</span>
          </Link>
        </div>
      ),
    },
    { key: "type", header: "Type", sort: "user_type", render: (u) => <UserTypeBadge type={u.user_type} /> },
    {
      key: "job",
      header: "Job title · Department",
      sort: "department",
      render: (u) => (
        <div className="w-44 min-w-0">
          <div className="truncate" title={u.job_title || undefined}>{u.job_title || "—"}</div>
          {u.department && (
            <div className="truncate text-xs text-slate-500 dark:text-slate-400" title={u.department}>
              {u.department}
            </div>
          )}
        </div>
      ),
    },
    { key: "company", header: "Company", sort: "company_name", render: (u) => u.company_name || "—" },
    {
      key: "where",
      header: "Office · Country",
      sort: "country",
      render: (u) => (
        <div className="whitespace-nowrap">
          <div>{u.office_location || "—"}</div>
          {u.country && <div className="text-xs text-slate-500 dark:text-slate-400">{u.country}</div>}
        </div>
      ),
    },
    { key: "account", header: "Account", sort: "account_enabled", render: (u) => <AccountBadge enabled={u.account_enabled} /> },
    {
      key: "licences",
      header: "Licences",
      align: "right",
      render: (u) =>
        u.licence_count > 0 ? u.licence_count.toLocaleString() : <span className="text-slate-400 dark:text-slate-500">0</span>,
    },
    {
      key: "signin",
      header: "Last sign-in",
      sort: "last_sign_in",
      align: "right",
      render: (u) => (
        <span className="whitespace-nowrap">
          {!signIn?.available ? "n/a" : u.last_sign_in ? fmtDate(u.last_sign_in) : "Never"}
        </span>
      ),
    },
    { key: "created", header: "Created", sort: "created_date_time", render: (u) => fmtDate(u.created_date_time) },
  ];
  const columns = allColumns.filter((c) => c.key === "name" || (visible ? visible.includes(c.key) : c.key !== "created"));
  const hiddenSort = !columns.some((c) => c.sort === sort) && allColumns.find((c) => c.sort === sort);
  const userPreview = selected && (
    <InventoryPreview
      key={selected.id}
      id="user-preview"
      title="User preview"
      selection={userName(selected)}
      returnFocus={trigger}
      onClose={() => setSelected(null)}
      detailPath={userPath(selected)}
      detailLabel="Open full user details"
      footer={<AskAboutButton type="user" id={selected.id} />}
    >
      <UserPreviewDetails user={selected} signInAvailable={!!signIn?.available} />
    </InventoryPreview>
  );

  return (
    <div className="min-w-0 space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold">Users</h1>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            Every user and guest in Entra ID, with their role, location, licences and last sign-in.
          </p>
          <div className="mt-2">
            <UsersFreshnessLine freshness={data?.freshness ?? facets?.freshness} />
          </div>
        </div>
        {!forbidden && !noUsers && (
          <button type="button" className="btn-secondary" onClick={exportCsv} disabled={exporting || total === 0}>
            {exporting ? "Exporting…" : "Export CSV"}
          </button>
        )}
      </div>

      {error && (
        <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">
          {error}
        </div>
      )}

      {forbidden && (
        <EmptyState title="Organisation-wide views aren't included in your access">
          Ask your administrator if you need the users inventory.
        </EmptyState>
      )}

      {!forbidden && noUsers && (
        <EmptyState title="No users collected yet">
          This page fills in once the Users collector has run. An administrator can run it from{" "}
          <Link to="/run-history" className="font-semibold underline">
            Run history
          </Link>{" "}
          or{" "}
          <Link to="/settings" className="font-semibold underline">
            Settings
          </Link>
          .
          {facets?.freshness.last_run_status && facets.freshness.last_run_reason && (
            <span className="mt-2 block">
              Last run: <span aria-hidden>{stateLook(facets.freshness.last_run_status).mark}</span>{" "}
              {stateLook(facets.freshness.last_run_status).word} — {facets.freshness.last_run_reason}
            </span>
          )}
        </EmptyState>
      )}

      {!forbidden && data && totals && totals.users > 0 && (
        <>
          <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">
            <KpiCard label="Users" value={totals.users.toLocaleString()} info="Every current user and guest in Entra ID." />
            <KpiCard label="Members" value={totals.members.toLocaleString()} info="Users who belong to your organisation." />
            <KpiCard label="Guests" value={totals.guests.toLocaleString()} info="External users invited into your tenant." />
            <KpiCard
              label="Enabled"
              value={totals.enabled.toLocaleString()}
              info="Accounts that can sign in (accountEnabled is true)."
            />
            <KpiCard
              label="Disabled"
              value={totals.disabled.toLocaleString()}
              hint={totals.disabled > 0 ? "✕ Can't sign in" : undefined}
              info="Accounts that are blocked from signing in."
            />
            <KpiCard
              label="Licensed"
              value={totals.licensed.toLocaleString()}
              hint={`${totals.licensed_enabled_members.toLocaleString()} licensed, enabled members`}
              info="Users with at least one licence assigned, directly or through a group. The line below is the headcount many administrators track: members whose account is enabled and who hold at least one licence (guests, disabled accounts and unlicensed members are left out). The Activity page uses it as its default population."
            />
          </div>

          {signIn && !signIn.available && (
            <EmptyState title="Sign-in activity isn't available">
              {signIn.reason ?? "The last Users run didn't collect sign-in activity."} Last sign-in shows as n/a and
              the sign-in filter is off until it is.
            </EmptyState>
          )}

          <section className="card">
            <div className="grid grid-cols-1 gap-3 p-5 sm:grid-cols-2 lg:grid-cols-4 2xl:grid-cols-6">
              <label className="block text-xs font-medium text-slate-500 sm:col-span-2 dark:text-slate-400">
                Search
                <input
                  type="search"
                  className="input mt-1"
                  placeholder="Name, user principal name or email address"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                />
              </label>
              <label className="block text-xs font-medium text-slate-500 dark:text-slate-400">
                Type
                <select className="input mt-1" value={get("user_type")} onChange={(e) => update({ user_type: e.target.value })}>
                  <option value="">Any</option>
                  <option value="member">Members</option>
                  <option value="guest">Guests</option>
                </select>
              </label>
              <FacetSelect
                label="Department"
                value={get("department")}
                values={facets?.departments}
                onChange={(v) => update({ department: v })}
              />
              <FacetSelect
                label="Company"
                value={get("company_name")}
                values={facets?.companies}
                onChange={(v) => update({ company_name: v })}
              />
              <FacetSelect
                label="Country"
                value={get("country")}
                values={facets?.countries}
                onChange={(v) => update({ country: v })}
              />
              <FacetSelect
                label="Office"
                value={get("office_location")}
                values={facets?.offices}
                onChange={(v) => update({ office_location: v })}
              />
              <label className="block text-xs font-medium text-slate-500 dark:text-slate-400">
                Licence
                <select
                  className="input mt-1"
                  value={licenceValue}
                  onChange={(e) => {
                    const v = e.target.value;
                    if (v.startsWith("sku:")) update({ sku_id: v.slice(4), licensed: null });
                    else update({ licensed: v, sku_id: null });
                  }}
                >
                  <option value="">Any</option>
                  <option value="true">Licensed</option>
                  <option value="false">Unlicensed</option>
                  {(facets?.skus ?? []).map((s) => (
                    <option key={s.sku_id} value={`sku:${s.sku_id}`}>
                      {s.name || s.sku_id} ({s.count.toLocaleString()})
                    </option>
                  ))}
                </select>
              </label>
              <label className="block text-xs font-medium text-slate-500 dark:text-slate-400">
                Account
                <select
                  className="input mt-1"
                  value={get("account_enabled")}
                  onChange={(e) => update({ account_enabled: e.target.value })}
                >
                  <option value="">Any</option>
                  <option value="true">Enabled</option>
                  <option value="false">Disabled</option>
                </select>
              </label>
              <label className="block text-xs font-medium text-slate-500 dark:text-slate-400">
                Last sign-in
                <select
                  className="input mt-1"
                  value={get("sign_in_band")}
                  disabled={!signIn?.available}
                  onChange={(e) => update({ sign_in_band: e.target.value })}
                >
                  <option value="">Any</option>
                  {SIGN_IN_BANDS.map((b) => (
                    <option key={b.value} value={b.value}>
                      {b.label}
                    </option>
                  ))}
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
          </section>

          <PreviewLayout preview={userPreview}>
          <section className="card min-w-0" aria-label="User results">
            <div className="flex flex-wrap items-center justify-between gap-2 p-4 sm:px-5">
              <div>
                <h2 className="text-lg font-semibold">All users</h2>
                {hiddenSort && <p className="muted text-xs">Sorted by {hiddenSort.header} {dir === "asc" ? "↑" : "↓"}</p>}
              </div>
              <button
                type="button"
                className="btn-secondary"
                aria-expanded={showColumns}
                aria-controls="user-columns"
                onClick={() => setShowColumns(!showColumns)}
              >
                Columns
              </button>
            </div>
            <div hidden={!showColumns} id="user-columns">
              <InventoryColumns columns={allColumns} required="name" visible={columns.map((c) => c.key)} onChange={setVisible} />
            </div>
            <div
              ref={results}
              className={`max-h-[clamp(18rem,54dvh,38rem)] overflow-auto ${loading ? "opacity-60" : ""}`}
              aria-busy={loading}
              aria-label="Users"
              role="region"
              tabIndex={0}
            >
              <table className="w-full text-sm" aria-label="Users">
                <thead className="sticky top-0 z-10">
                  <tr className="bg-slate-100 text-xs text-slate-600 dark:bg-slate-700 dark:text-slate-200">
                    {columns.map((c) => {
                      const active = c.sort === sort;
                      return (
                        <th
                          key={c.key}
                          scope="col"
                          aria-sort={active ? (dir === "asc" ? "ascending" : "descending") : "none"}
                          className={`whitespace-nowrap px-3 py-3 font-semibold first:pl-5 last:pr-5 ${c.align === "right" ? "text-right" : "text-left"}`}
                        >
                          {c.sort ? (
                            <button
                              type="button"
                              onClick={() => onSort(c.sort!)}
                              className={`inline-flex items-center gap-1 hover:underline ${
                                c.align === "right" ? "flex-row-reverse" : ""
                              } ${active ? "text-brand-700 dark:text-brand-200" : ""}`}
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
                        No users match these filters.
                      </td>
                    </tr>
                  ) : (
                    data.items.map((u) => (
                      <tr
                        key={u.id}
                        onClick={(event) => {
                          if (!(event.target as Element).closest("a, button")) preview(u);
                        }}
                        className={`cursor-pointer border-t border-slate-100 dark:border-slate-700 ${
                          selected === u
                            ? "bg-brand-100 shadow-[inset_3px_0_0_currentColor] text-brand-600 dark:bg-brand-900/70 dark:text-brand-300"
                            : "hover:bg-slate-50 dark:hover:bg-slate-700/60"
                        }`}
                      >
                        {columns.map((c) => (
                          <td
                            key={c.key}
                            className={`px-3 py-3 align-top text-slate-600 first:pl-5 last:pr-5 dark:text-slate-300 ${
                              c.align === "right" ? "text-right tabular-nums" : ""
                            }`}
                          >
                            {c.render(u)}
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
                {total === 0 ? "0 users" : `${from.toLocaleString()}–${to.toLocaleString()} of ${total.toLocaleString()}`}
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
          </PreviewLayout>
        </>
      )}

      {!data && loading && !error && !forbidden && (
        <div className="text-sm text-slate-500 dark:text-slate-400">Loading…</div>
      )}
    </div>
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
