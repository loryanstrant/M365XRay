// Shared by the SharePoint, OneDrive and Exchange classic pages: data hooks, row types,
// the derived site states and the slicer bar the site pages have in common.
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { api } from "../../../../api/client";
import NotAvailable from "../../components/NotAvailable";
import Slicer from "../../components/Slicer";
import { applySlicers } from "../../components/useSlicer";

export const BASE = "/api/classic/sharepoint-exchange";
export const GB = 1024 ** 3;
export const TB = 1024 ** 4;
/** Last activity inside this many days is "Active"; older (or never) is "Stale". */
export const ACTIVE_DAYS = 180;

export function useFetch<T>(path: string): { data: T | null; error: string | null } {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    api<T>(path)
      .then((d) => live && setData(d))
      .catch((e) => live && setError(e instanceof Error ? e.message : "Couldn't load this page's data"));
    return () => {
      live = false;
    };
  }, [path]);
  return { data, error };
}

/** Render the loading and error states; returns null when the data is ready. */
export function Status({ error, ready }: { error: string | null; ready: boolean }): ReactNode {
  if (error) return <p className="text-sm text-red-700 dark:text-red-300">{error}</p>;
  if (!ready) return <p className="muted text-sm">Loading…</p>;
  return null;
}

export interface SiteRow {
  id: string;
  site_collection_id: string | null;
  name: string;
  url: string | null;
  is_personal: boolean;
  template: string | null;
  created_at: string | null;
  created_by: string | null;
  owner: string | null;
  group_id: string | null;
  group_name: string | null;
  hub_site_id: string | null;
  hub_name: string | null;
  is_hub: boolean;
  sharing_capability: string | null;
  allow_guest_sign_in: boolean | null;
  has_usage: boolean;
  last_activity_date: string | null;
  page_views: number | null;
  file_count: number | null;
  active_file_count: number | null;
  storage_used_bytes: number | null;
  storage_allocated_bytes: number | null;
  report_date: string | null;
}

export interface SitesResponse {
  items: SiteRow[];
  total: number;
  truncated: boolean;
  admin_list: { enabled: boolean; has_data: boolean };
}

export function useSites(kind: "site" | "personal" | "all" = "site") {
  const { data, error } = useFetch<SitesResponse>(`${BASE}/sites?kind=${kind}`);
  return { data, error };
}

// ---------------------------------------------------------------------------
// Derived site fields
// ---------------------------------------------------------------------------
export function daysSince(iso: string | null): number | null {
  if (!iso) return null;
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return null;
  return Math.max(0, Math.floor((Date.now() - then) / 86_400_000));
}

/** Active within 180 days, otherwise Stale (never active is Stale); Unknown without a usage report. */
export function activeState(s: SiteRow): "Active" | "Stale" | "Unknown" {
  if (!s.has_usage) return "Unknown";
  const d = daysSince(s.last_activity_date);
  return d !== null && d < ACTIVE_DAYS ? "Active" : "Stale";
}

/** A name that starts a word with "test", in any case. */
export function isTestSite(s: SiteRow): boolean {
  return /(^|[^a-z])test/i.test(s.name);
}

export const gbOf = (bytes: number | null | undefined): number | null =>
  bytes === null || bytes === undefined ? null : bytes / GB;

export const fmtGb = (bytes: number | null | undefined): string => {
  const v = gbOf(bytes);
  return v === null ? "—" : v.toLocaleString(undefined, { maximumFractionDigits: 2 });
};

export const fmtTb = (bytes: number): string =>
  (bytes / TB).toLocaleString(undefined, { maximumFractionDigits: 2 });

export const fmtDate = (iso: string | null | undefined): string => (iso ? iso.slice(0, 10) : "—");

export const pct = (part: number, whole: number): number | null => (whole > 0 ? (100 * part) / whole : null);

export const fmtPct = (v: number | null | undefined): string =>
  v === null || v === undefined ? "—" : `${v.toLocaleString(undefined, { maximumFractionDigits: 1 })}%`;

const SHARING_LABELS: Record<string, string> = {
  Disabled: "Blocked",
  ExistingExternalUserSharingOnly: "Existing guests only",
  ExternalUserSharingOnly: "New and existing guests",
  ExternalUserAndGuestSharing: "Anyone",
};
export const sharingLabel = (s: SiteRow): string =>
  s.sharing_capability ? (SHARING_LABELS[s.sharing_capability] ?? s.sharing_capability) : "Not collected";

export const guestLabel = (s: SiteRow): string =>
  s.allow_guest_sign_in === null ? "Not collected" : s.allow_guest_sign_in ? "Yes" : "No";

const TEMPLATE_LABELS: Record<string, string> = {
  "GROUP#0": "Team site (Microsoft 365 group)",
  "STS#0": "Team site (classic)",
  "STS#3": "Team site",
  "STS#1": "Blank site",
  "SITEPAGEPUBLISHING#0": "Communication site",
  "BLANKINTERNET#0": "Publishing site",
  "APPCATALOG#0": "App catalogue site",
  "TEAMCHANNEL#0": "Private channel",
  "TEAMCHANNEL#1": "Shared channel",
  "PROJECTSITE#0": "Project site",
  "PWA#0": "Project Web App",
  "EDISC#0": "eDiscovery centre",
  "CONTENTCTR#0": "Content centre",
};
export const templateLabel = (s: SiteRow): string =>
  s.template ? (TEMPLATE_LABELS[s.template] ?? s.template) : "Unknown";

export const hubLabel = (s: SiteRow): string => s.hub_name ?? "(No hub)";
export const createdYear = (s: SiteRow): string => (s.created_at ? s.created_at.slice(0, 4) : "Unknown");

/** Numeric ranges (inclusive); "No usage data" is kept apart from zero. */
const BANDS: [string, number][] = [
  ["0", 0],
  ["1 to 10", 10],
  ["11 to 100", 100],
  ["101 to 1,000", 1000],
  ["1,001 to 5,000", 5000],
];
export const BAND_ORDER = ["No usage data", ...BANDS.map(([l]) => l), "More than 5,000"];
export function band(value: number | null): string {
  if (value === null) return "No usage data";
  for (const [label, max] of BANDS) if (value <= max) return label;
  return "More than 5,000";
}

/** Count rows per label, in the given order (labels with no rows are kept as zero when `keepEmpty`). */
export function countBy<T>(rows: T[], get: (r: T) => string, order?: string[], keepEmpty = false) {
  const m = new Map<string, number>();
  rows.forEach((r) => m.set(get(r), (m.get(get(r)) ?? 0) + 1));
  if (order) {
    return order
      .filter((n) => keepEmpty || m.has(n))
      .map((name) => ({ name, value: m.get(name) ?? 0 }));
  }
  return [...m].map(([name, value]) => ({ name, value })).sort((a, b) => b.value - a.value || a.name.localeCompare(b.name));
}

export const yesNo = (b: boolean) => (b ? "Yes" : "No");

// ---------------------------------------------------------------------------
// Slicers shared by the site pages
// ---------------------------------------------------------------------------
export const SITE_SLICERS: Record<string, (s: SiteRow) => string> = {
  hub: hubLabel,
  site: (s) => s.name,
  active: activeState,
  guests: guestLabel,
  sharing: sharingLabel,
  created: createdYear,
};

export function useSiteSlicers(rows: SiteRow[], slicers: Record<string, string[]>): SiteRow[] {
  return useMemo(() => applySlicers(rows, slicers, SITE_SLICERS), [rows, slicers]);
}

export function AdminListNote({ enabled, className }: { enabled: boolean; className?: string }) {
  return (
    <NotAvailable
      title="Hub, external sharing and guest sign-in"
      missing="Each site's hub, external sharing setting and whether guests can sign in"
      why={
        enabled
          ? "The optional SharePoint admin-list source is on, but its last run returned no values."
          : "Microsoft Graph does not return these. They come only from the optional SharePoint admin-list source, which is off by default."
      }
      className={className ?? "col-span-12"}
    />
  );
}

/** The slicer bar of the site pages. Hub, sharing and guest slicers only appear when their data exists. */
export function SiteSlicerBar({ rows, adminData }: { rows: SiteRow[]; adminData: boolean }) {
  const opts = (get: (s: SiteRow) => string) => [...new Set(rows.map(get))];
  return (
    <>
      {adminData && <Slicer param="hub" label="Hub" options={opts(hubLabel)} />}
      <Slicer param="site" label="Site" options={opts((s) => s.name)} />
      <Slicer param="active" label="Activity" options={opts(activeState)} />
      {adminData && <Slicer param="guests" label="Guests can sign in" options={opts(guestLabel)} />}
      {adminData && <Slicer param="sharing" label="External sharing" options={opts(sharingLabel)} />}
      <Slicer param="created" label="Created (year)" options={opts(createdYear)} />
    </>
  );
}
