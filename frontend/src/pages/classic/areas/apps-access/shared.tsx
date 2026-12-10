// Shared by the apps and access classic pages: types, loading helpers, the
// expiry and sign-in buckets the slicers use, and the permission and owner
// tables shown beside a selected app.
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { api } from "../../../../api/client";
import type { Column } from "../../../../components/DataTable";
import ClassicTable from "../../components/ClassicTable";
import { useSlicer } from "../../components/useSlicer";

// ---------------------------------------------------------------- types
export interface Owner {
  id: string;
  type: string;
  display_name: string | null;
  user_principal_name: string | null;
}

export interface Registration {
  id: string;
  app_id: string;
  display_name: string | null;
  created_date_time: string | null;
  credentials_latest_expiry: string | null;
  credentials_next_expiry: string | null;
  owner_count: number | null;
  owners: Owner[];
  last_sign_in_date_time: string | null;
}

export interface ServicePrincipalRow {
  id: string;
  app_id: string;
  display_name: string | null;
  publisher: string | null;
  publisher_kind: string;
  created_date_time: string | null;
  last_sign_in_date_time: string | null;
  has_all_scope: boolean;
  has_write_scope: boolean;
  has_registration: boolean;
  owner_count: number | null;
  owners: Owner[];
}

export interface AppPermission {
  resource: string | null;
  name: string | null;
  permission_id: string | null;
  kind: string;
  requested: boolean;
  granted: boolean;
  is_all: boolean;
  is_write: boolean;
}

export interface AppDetail {
  app_id: string;
  display_name: string | null;
  permissions: AppPermission[];
  owners: { registration: Owner[]; service_principal: Owner[] };
  service_principal: {
    publisher: string | null;
    created_date_time: string | null;
    has_all_scope: boolean;
    has_write_scope: boolean;
    last_sign_in_date_time: string | null;
  } | null;
}

// ------------------------------------------------------------- loading
export interface Loaded<T> {
  data: T | null;
  error: string | null;
}

/** Run a loader once (and again when `key` changes); `null` key means "do not load". */
export function useLoad<T>(load: () => Promise<T>, key: string | null): Loaded<T> {
  const [state, setState] = useState<Loaded<T>>({ data: null, error: null });
  useEffect(() => {
    if (key === null) {
      setState({ data: null, error: null });
      return;
    }
    let live = true;
    setState({ data: null, error: null });
    load()
      .then((data) => live && setState({ data, error: null }))
      .catch((e) => live && setState({ data: null, error: e instanceof Error ? e.message : "Couldn't load" }));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return state;
}

const PAGE = 500;

/** Every page of a paged list endpoint, up to `max` rows. `total` is the server's count. */
export async function fetchAll<T>(path: string, max = 2000): Promise<{ items: T[]; total: number }> {
  const items: T[] = [];
  let total = 0;
  for (let page = 1; items.length < max; page++) {
    const sep = path.includes("?") ? "&" : "?";
    const r = await api<{ items: T[]; total: number }>(`${path}${sep}page=${page}&page_size=${PAGE}`);
    total = r.total;
    items.push(...r.items);
    if (r.items.length < PAGE || items.length >= total) break;
  }
  return { items, total };
}

export const ADMIN_ONLY_NOTE = "This page shows security data, so it is for administrators.";

// ---------------------------------------------------- dates and buckets
export const DAY = 86_400_000;
export const WARN_DAYS = 90;

export const fmtDate = (iso: string | null | undefined): string => (iso ? iso.slice(0, 10) : "—");

export function daysBetween(iso: string | null | undefined, now: number): number | null {
  if (!iso) return null;
  const t = Date.parse(iso);
  return Number.isNaN(t) ? null : Math.floor((t - now) / DAY);
}

/**
 * Days until the soonest-expiring credential that is still valid, or negative when every
 * credential has ended (days since the newest one ended). `null` when there are none.
 */
export function soonestExpiry(r: Registration, now: number): { at: string | null; days: number | null } {
  const latest = r.credentials_latest_expiry;
  if (!latest) return { at: null, days: null };
  const l = Date.parse(latest);
  if (Number.isNaN(l)) return { at: null, days: null };
  if (l < now) return { at: latest, days: daysBetween(latest, now) };
  const n = r.credentials_next_expiry ? Date.parse(r.credentials_next_expiry) : NaN;
  const at = !Number.isNaN(n) && n >= now && n <= l ? r.credentials_next_expiry : latest;
  return { at, days: daysBetween(at, now) };
}

export const EXPIRED = "Expired";
export const WITHIN_30 = "Within 30 days";
export const WITHIN_90 = "30 to 90 days";
export const LATER = "More than 90 days";
export const NO_CREDS = "No credentials";
export const EXPIRY_BUCKETS = [EXPIRED, WITHIN_30, WITHIN_90, LATER, NO_CREDS];

export function expiryBucket(days: number | null, hasCredential: boolean): string {
  if (!hasCredential || days === null) return NO_CREDS;
  if (days < 0) return EXPIRED;
  if (days < 30) return WITHIN_30;
  if (days < WARN_DAYS) return WITHIN_90;
  return LATER;
}

export const SIGNED_IN = "Signed in within 90 days";
export const NOT_RECENT = "No sign-in for 90 days or more";
export const NO_SIGN_IN = "No sign-in recorded";
export const SIGN_IN_BUCKETS = [SIGNED_IN, NOT_RECENT, NO_SIGN_IN];

export function signInBucket(iso: string | null | undefined, now: number): string {
  if (!iso) return NO_SIGN_IN;
  const d = daysBetween(iso, now);
  return d !== null && d > -WARN_DAYS ? SIGNED_IN : NOT_RECENT;
}

export const PUBLISHER_KINDS = [
  { value: "microsoft", label: "Microsoft" },
  { value: "this_tenant", label: "This tenant" },
  { value: "other_tenant", label: "Other tenant" },
  { value: "unknown", label: "Unknown" },
];

export const NO_OWNERS = "(No owners)";
export const ownerNames = (owners: Owner[]): string[] =>
  owners.length === 0 ? [NO_OWNERS] : owners.map((o) => o.display_name || o.user_principal_name || o.id);

// ------------------------------------------------- selected-app panels
/** The app the page is showing detail for: `?app=<client id>`. */
export function useSelectedApp(): [string | null, (id: string | null) => void] {
  const [values, set] = useSlicer("app");
  return [values[0] ?? null, (id) => set(id ? [id] : [])];
}

export function SelectButton({ id, name }: { id: string; name: string }) {
  const [selected, select] = useSelectedApp();
  const on = selected === id;
  return (
    <button
      type="button"
      className="font-medium text-brand-600 hover:underline dark:text-brand-400"
      aria-pressed={on}
      aria-label={`${on ? "Hide" : "Show"} details for ${name}`}
      onClick={() => select(on ? null : id)}
    >
      {on ? "● Selected" : "○ Show"}
    </button>
  );
}

const permKind = (p: AppPermission) => (p.kind === "Role" ? "Application" : "Delegated");
const permRisk = (p: AppPermission) =>
  p.is_all && p.is_write ? "Tenant-wide and write" : p.is_all ? "Tenant-wide" : p.is_write ? "Write" : "Standard";

const PERM_COLUMNS: Column<AppPermission>[] = [
  { key: "name", header: "Permission", accessor: (p) => p.name || p.permission_id || "Unnamed" },
  { key: "resource", header: "Resource", filter: "select", accessor: (p) => p.resource },
  { key: "kind", header: "Type", filter: "select", accessor: permKind },
  { key: "risk", header: "Risk", filter: "select", accessor: permRisk },
];

/**
 * The permissions of one app: `mode` "granted" lists what the service principal actually
 * holds (application permissions assigned and delegated grants), "requested" what the
 * registration asks for.
 */
export function AppPermissionsPanel({
  appId,
  mode,
  title = "App permissions",
}: {
  appId: string | null;
  mode: "granted" | "requested";
  title?: string;
}) {
  const { data, error } = useLoad(() => api<AppDetail>(`/admin/apps/${appId}`), appId);
  const rows = useMemo(
    () => (data?.permissions ?? []).filter((p) => (mode === "granted" ? p.granted : p.requested)),
    [data, mode],
  );
  if (!appId)
    return <Hint title={title}>Choose “Show” on an app in the table to see its {mode} permissions.</Hint>;
  if (error) return <Hint title={title}>{error}</Hint>;
  if (!data) return <Hint title={title}>Loading…</Hint>;
  return (
    <ClassicTable
      title={title}
      subtitle={`${data.display_name ?? appId}: ${mode} permissions`}
      columns={PERM_COLUMNS}
      rows={rows}
      getRowKey={(p, i) => `${p.resource}|${p.name}|${p.kind}|${i}`}
      emptyMessage={mode === "granted" ? "Nothing has been granted to this app." : "This app asks for no permissions."}
      className="col-span-12 lg:col-span-6"
    />
  );
}

const OWNER_COLUMNS: Column<Owner>[] = [
  { key: "name", header: "Owner", accessor: (o) => o.display_name || o.user_principal_name || o.id },
  { key: "upn", header: "User principal name", accessor: (o) => o.user_principal_name },
  { key: "type", header: "Type", filter: "select", accessor: (o) => o.type },
];

export function OwnersPanel({ owners, selected }: { owners: Owner[]; selected: string | null }) {
  if (!selected) return <Hint title="Owners">Choose “Show” on an app in the table to see its owners.</Hint>;
  return (
    <ClassicTable
      title="Owners"
      columns={OWNER_COLUMNS}
      rows={owners}
      getRowKey={(o) => o.id}
      emptyMessage="This app has no owners recorded."
      className="col-span-12 lg:col-span-6"
    />
  );
}

export function Hint({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="col-span-12 rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-700 dark:bg-slate-900 lg:col-span-6">
      <h3 className="text-sm font-semibold text-slate-700 dark:text-slate-200">{title}</h3>
      <p className="muted mt-2 text-sm">{children}</p>
    </section>
  );
}

export function PageError({ error }: { error: string }) {
  return (
    <p className="text-sm text-red-700 dark:text-red-300">
      {error}. {ADMIN_ONLY_NOTE}
    </p>
  );
}

export function TruncatedNote({ shown, total }: { shown: number; total: number }) {
  if (shown >= total) return null;
  return (
    <p className="col-span-12 text-xs text-amber-700 dark:text-amber-300">
      ▲ Showing the first {shown.toLocaleString()} of {total.toLocaleString()} rows; narrow the list with a slicer.
    </p>
  );
}
