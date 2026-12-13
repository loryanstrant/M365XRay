// Shared types and helpers for the Groups and Teams classic pages (this area only).
import { useEffect, useState } from "react";
import { api } from "../../../../api/client";
import type { TeamsAppKind } from "../../../../api/teamsApps";

export const BASE = "/api/classic/groups-teams";

export interface GroupRow {
  id: string;
  display_name: string | null;
  description: string | null;
  group_type: string;
  mail_enabled: boolean | null;
  security_enabled: boolean | null;
  is_dynamic: boolean;
  is_team: boolean;
  is_viva_engage: boolean;
  visibility: string | null;
  owners_supported: boolean;
  owner_count: number | null;
  member_count: number | null;
  guest_count: number | null;
  owner_names: string[];
  has_shared_channels: boolean | null;
  hide_from_address_lists: boolean | null;
  hide_from_outlook_clients: boolean | null;
  hub_name: string | null;
}

export interface GroupsView {
  items: GroupRow[];
  total: number;
  truncated: boolean;
}

export interface Surface {
  id: string;
  label: string;
  last_activity_at: string | null;
  status: "dated" | "active" | "none" | "no_data";
  detail: string;
}

export interface GroupSurfaces {
  group: {
    id: string;
    display_name: string | null;
    description: string | null;
    mail: string | null;
    group_type: string;
    visibility: string | null;
    is_team: boolean;
    is_viva_engage: boolean;
    owner_count: number | null;
    member_count: number | null;
    guest_count: number | null;
    created_date_time: string | null;
  };
  owners: { id: string; display_name: string | null }[];
  site: { id?: string; url: string | null; title: string | null; file_count: number | null; storage_gb: number | null; last_activity: string | null } | null;
  lists: { id: string; name: string | null; items: number | null; capped: boolean; last_item_modified: string | null }[];
  mailbox: {
    received: number | null;
    items: number | null;
    storage_gb: number | null;
    active: boolean;
    period_days: number | null;
    last_activity: string | null;
  } | null;
  plans: { id: string; name: string | null; buckets: number | null; tasks: number | null; last_task_created: string | null }[];
  shared_channels: { id: string; name: string | null; type: string; url: string | null; incoming: boolean }[];
  installed_apps: { total: number | null; listed: { name: string | null; publisher: string | null; kind: TeamsAppKind }[] };
  surfaces: Surface[];
  last_activity_at: string | null;
  activity_state: string | null;
}

/** Fetch one endpoint once; `error` is set on failure, `data` is null until loaded. */
export function useLoad<T>(path: string): { data: T | null; error: string | null } {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    setData(null);
    setError(null);
    if (!path) return; // nothing to load yet (for example no group picked)
    api<T>(path)
      .then((d) => live && setData(d))
      .catch((e) => live && setError(e instanceof Error ? e.message : "Couldn't load this page's data"));
    return () => {
      live = false;
    };
  }, [path]);
  return { data, error };
}

/** Every page of a paged list endpoint (200 a page), up to `maxPages`. */
export function useLoadAll<T>(
  path: string,
  maxPages = 10,
): { items: T[] | null; total: number; error: string | null } {
  const [items, setItems] = useState<T[] | null>(null);
  const [total, setTotal] = useState(0);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    (async () => {
      const out: T[] = [];
      let all = 0;
      for (let page = 1; page <= maxPages; page++) {
        const sep = path.includes("?") ? "&" : "?";
        const r = await api<{ items: T[]; total: number }>(`${path}${sep}page=${page}&page_size=200`);
        out.push(...r.items);
        all = r.total;
        if (out.length >= r.total || r.items.length === 0) break;
      }
      if (live) {
        setItems(out);
        setTotal(all);
      }
    })().catch((e) => live && setError(e instanceof Error ? e.message : "Couldn't load this page's data"));
    return () => {
      live = false;
    };
  }, [path, maxPages]);
  return { items, total, error };
}

export const shortDate = (iso: string | null | undefined): string => (iso ? iso.slice(0, 10) : "");
export const num = (n: number | null | undefined): string => (n == null ? "Not collected" : n.toLocaleString());
export const yesNo = (v: boolean | null | undefined): string => (v == null ? "Not collected" : v ? "Yes" : "No");
export const groupName = (g: { display_name: string | null; id: string }): string => g.display_name || g.id;

export function PageState({ error, loading }: { error: string | null; loading: boolean }) {
  if (error) return <p className="text-sm text-red-700 dark:text-red-300">{error}</p>;
  if (loading) return <p className="muted text-sm">Loading…</p>;
  return null;
}

export function TruncatedNote({ shown, total }: { shown: number; total: number }) {
  if (shown >= total) return null;
  return (
    <p className="col-span-12 text-xs text-amber-700 dark:text-amber-300">
      ▲ Showing the first {shown.toLocaleString()} of {total.toLocaleString()} groups. Narrow the slicers or use the
      Groups page for the rest.
    </p>
  );
}

/** Count rows by a label, A-Z, for the chart components. */
export function countBy<R>(rows: R[], label: (r: R) => string): { name: string; value: number }[] {
  const m = new Map<string, number>();
  rows.forEach((r) => m.set(label(r), (m.get(label(r)) ?? 0) + 1));
  return [...m].map(([name, value]) => ({ name, value })).sort((a, b) => a.name.localeCompare(b.name));
}

export const GROUP_TYPE_LABEL: Record<string, string> = {
  m365: "Microsoft 365",
  security: "Security",
  mail_security: "Mail-enabled security",
  distribution: "Distribution",
};

export const kindOf = (g: { is_team: boolean; is_viva_engage: boolean }): string =>
  g.is_team ? "Team" : g.is_viva_engage ? "Viva Engage" : "Group";
