import { useEffect, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "../../api/client";
import { useDemoStatus } from "../../hooks/useDemoStatus";
import { fmtBytes } from "../../lib/bytes";

// Shared by the SharePoint overview, storage, hub, team storage and Site 360 pages (issues #47, #165).
// APIs: /inventory/sharepoint/{overview,storage,hubs,team-storage,site-360/:id}.

export const API = "/inventory/sharepoint";

export interface SiteRowLite {
  id: string;
  name: string;
  url: string | null;
  group_id: string | null;
  hub_name: string | null;
  hub_site_id: string | null;
  template: string | null;
  state: string;
  last_activity_date: string | null;
  page_views: number | null;
  files: number | null;
  storage_used_bytes: number | null;
  storage_quota_bytes: number | null;
  pct_used: number | null;
}

export interface Histogram {
  bins: { label: string; count: number }[];
  not_reported: number;
}

/** Fetch a path once per demo-data change; renders nothing itself. */
export function useGet<T>(path: string): { data: T | null; error: string | null } {
  const { demoLoaded } = useDemoStatus();
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    setError(null);
    api<T>(path)
      .then((d) => live && setData(d))
      .catch(
        (e) =>
          live &&
          setError(
            e instanceof ApiError && e.status === 403
              ? "Your access doesn't include the SharePoint inventory."
              : e instanceof ApiError && e.status === 404
                ? "That site isn't in the collected inventory."
                : e instanceof Error
                  ? e.message
                  : "Couldn't load this page",
          ),
      );
    return () => {
      live = false;
    };
  }, [path, demoLoaded]);
  return { data, error };
}

export function Loading({ error, ready }: { error: string | null; ready: boolean }): ReactNode {
  if (error) return <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{error}</div>;
  if (!ready) return <div className="text-sm text-slate-500 dark:text-slate-400">Loading…</div>;
  return null;
}

export const NotCollected = ({ title = "Not available from Microsoft Graph" }: { title?: string }) => (
  <span className="text-slate-400 dark:text-slate-500" title={title}>
    Not collected
  </span>
);

export const siteLink = (id: string) => `/sharepoint-sites/${encodeURIComponent(id)}`;

export function SiteLink({ id, name }: { id: string; name: string }) {
  return (
    <Link to={siteLink(id)} className="font-medium text-brand-700 hover:underline dark:text-brand-400">
      {name}
    </Link>
  );
}

/** A state shown as shape plus word, so colour is never the only signal. */
export function StateMark({ state }: { state: string }) {
  const shape = state === "Active" ? "●" : state === "Stale" ? "▲" : state === "Never active" ? "■" : "◇";
  const colour =
    state === "Active"
      ? "text-emerald-700 dark:text-emerald-400"
      : state === "Stale"
        ? "text-amber-700 dark:text-amber-400"
        : "text-slate-500 dark:text-slate-400";
  return (
    <span className={`whitespace-nowrap ${colour}`}>
      <span aria-hidden>{shape}</span> {state}
    </span>
  );
}

/**
 * A bar chart that is also its own table: label, count and a bar, so the numbers are always
 * readable without the bar. `format` shows bytes or other units.
 */
export function BarTable({
  rows,
  valueLabel,
  format = (n) => n.toLocaleString(),
  empty = "Nothing to show yet.",
  footnote,
}: {
  rows: { label: string; value: number; to?: string }[];
  valueLabel: string;
  format?: (n: number) => string;
  empty?: string;
  footnote?: string;
}) {
  const max = Math.max(1, ...rows.map((r) => r.value));
  if (rows.length === 0) return <p className="text-sm text-slate-500 dark:text-slate-400">{empty}</p>;
  return (
    <>
      <table className="w-full text-sm">
        <thead>
          <tr className="text-left text-xs uppercase tracking-wide text-slate-400 dark:text-slate-500">
            <th className="py-1 pr-3 font-medium">Name</th>
            <th className="w-1/2 py-1 pr-3 font-medium">
              <span className="sr-only">{valueLabel} as a bar</span>
            </th>
            <th className="py-1 text-right font-medium">{valueLabel}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.label} className="border-t border-slate-100 dark:border-slate-700">
              <td className="py-1.5 pr-3 text-slate-700 dark:text-slate-200">
                {r.to ? (
                  <Link to={r.to} className="text-brand-700 hover:underline dark:text-brand-400">
                    {r.label}
                  </Link>
                ) : (
                  r.label
                )}
              </td>
              <td className="py-1.5 pr-3" aria-hidden>
                <div className="h-2 rounded bg-slate-100 dark:bg-slate-700">
                  <div className="h-2 rounded bg-brand-500" style={{ width: `${Math.round((100 * r.value) / max)}%` }} />
                </div>
              </td>
              <td className="py-1.5 text-right tabular-nums text-slate-600 dark:text-slate-300">{format(r.value)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {footnote && <p className="mt-2 text-xs text-slate-400 dark:text-slate-500">{footnote}</p>}
    </>
  );
}

/** A chart's numbers as a table, one click away (issue #47: every chart has a table view). */
export function TableView({ rows, valueLabel }: { rows: { label: string; value: number; to?: string }[]; valueLabel: string }) {
  if (rows.length === 0) return null;
  return (
    <details className="mt-3 text-sm">
      <summary className="cursor-pointer text-xs font-medium text-brand-700 hover:underline dark:text-brand-400">Show as a table</summary>
      <div className="mt-2">
        <BarTable rows={rows} valueLabel={valueLabel} />
      </div>
    </details>
  );
}

export const bytesFormat = (n: number) => fmtBytes(n);
