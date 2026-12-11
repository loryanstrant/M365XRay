import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import ChartCard from "../components/ChartCard";
import { BarTable } from "./sharepoint/parts";
import { api } from "../api/client";
import { LoadDemoDataButton } from "../components/DemoDataCard";
import CollectorNoData from "../components/CollectorNoData";
import KpiCard from "../components/KpiCard";
import PersonFilterChip, { usePersonParam } from "../components/PersonFilterChip";
import ServerList, { type ServerColumn, type ServerFilter } from "../components/ServerList";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { fmtBytes } from "../lib/bytes";
import { fmtDate, fmtDateTime } from "../lib/format";

// Types for /inventory/onedrive/accounts (api/routers/files.py).
interface AccountRow {
  site_url: string | null;
  site_id: string;
  user_id: string | null;
  owner_upn: string | null;
  owner_display_name: string | null;
  is_deleted: boolean;
  last_activity_date: string | null;
  file_count: number | null;
  active_file_count: number | null;
  storage_used_bytes: number | null;
  storage_allocated_bytes: number | null;
  pct_used: number | null;
  pct_active: number | null;
  resolved_by: "upn" | "site_url" | "none";
}

interface Summary {
  totals: { accounts: number; storage_used_bytes: number; files: number; active_files: number; matched: number; deleted: number };
  charts: {
    top_storage: { site_id: string; user_id: string | null; owner: string; storage_used_bytes: number }[];
    pct_used: { bins: { label: string; count: number }[]; not_reported: number };
  };
  names_concealed: boolean;
  freshness: { last_success_at: string | null; last_run_reason: string | null; last_run_status: string | null };
}

const num = (n: number | null) => (n === null ? "—" : n.toLocaleString());
const pct = (n: number | null) => (n === null ? "—" : `${n.toLocaleString(undefined, { maximumFractionDigits: 1 })}%`);

const COLUMNS: ServerColumn<AccountRow>[] = [
  {
    key: "owner",
    header: "Owner",
    sort: "owner",
    render: (r) => (
      <span className="block min-w-0">
        <span className="block truncate font-medium text-slate-900 dark:text-slate-100">
          {r.user_id ? (
            <Link to={`/users/${encodeURIComponent(r.user_id)}`} className="text-brand-700 hover:underline dark:text-brand-400">
              {r.owner_display_name ?? r.owner_upn ?? "Unknown owner"}
            </Link>
          ) : (
            (r.owner_display_name ?? r.owner_upn ?? "Unknown owner")
          )}
        </span>
        {r.owner_display_name && r.owner_upn && (
          <span className="block truncate text-xs text-slate-500 dark:text-slate-400">{r.owner_upn}</span>
        )}
      </span>
    ),
  },
  {
    key: "state",
    header: "State",
    render: (r) =>
      r.is_deleted ? (
        <span className="whitespace-nowrap text-red-700 dark:text-red-400"><span aria-hidden>✕</span> Deleted</span>
      ) : (r.active_file_count ?? 0) > 0 ? (
        <span className="whitespace-nowrap"><span aria-hidden>●</span> Active</span>
      ) : (
        <span className="whitespace-nowrap text-slate-500 dark:text-slate-400"><span aria-hidden>○</span> Inactive</span>
      ),
  },
  { key: "files", header: "Files", sort: "files", firstDir: "desc", render: (r) => num(r.file_count) },
  { key: "active", header: "Active files", sort: "active_files", firstDir: "desc", render: (r) => num(r.active_file_count) },
  { key: "used", header: "Storage used", sort: "storage_used", firstDir: "desc", render: (r) => fmtBytes(r.storage_used_bytes) },
  { key: "allocated", header: "Allocated", sort: "storage_allocated", firstDir: "desc", render: (r) => fmtBytes(r.storage_allocated_bytes) },
  { key: "pct_used", header: "% used", sort: "pct_used", firstDir: "desc", render: (r) => pct(r.pct_used) },
  { key: "pct_active", header: "% active files", sort: "pct_active", firstDir: "desc", render: (r) => pct(r.pct_active) },
  { key: "last", header: "Last activity", sort: "last_activity", firstDir: "desc", render: (r) => fmtDate(r.last_activity_date) },
  {
    key: "site",
    header: "OneDrive",
    sort: "site_url",
    render: (r) =>
      r.site_url ? (
        <a href={r.site_url} target="_blank" rel="noreferrer" className="text-brand-600 hover:underline dark:text-brand-300">
          Open
        </a>
      ) : (
        <span className="text-slate-500 dark:text-slate-400">—</span>
      ),
  },
];

const FILTERS: ServerFilter[] = [
  { key: "state", label: "State", options: [["active", "Active"], ["inactive", "Inactive"], ["deleted", "Deleted"]] },
  { key: "matched", label: "Matched to a user", options: [["yes", "Yes"], ["no", "No"]] },
];

export default function OneDriveAccountsPage() {
  const { demoLoaded } = useDemoStatus();
  const [summary, setSummary] = useState<Summary | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    api<Summary>("/inventory/onedrive/accounts/summary")
      .then((d) => live && setSummary(d))
      .catch((e) => live && setError(e instanceof Error ? e.message : "Couldn't load OneDrive accounts"));
    return () => {
      live = false;
    };
  }, [demoLoaded]);

  // `?user_id=` lists one person's OneDrive (drill-through from the footprint, issue #58). Keyed on the person so
  // that removing the chip starts the list again unfiltered.
  const personId = usePersonParam("user_id");
  const external = useMemo(() => (personId ? { user_id: personId } : undefined), [personId]);
  const t = summary?.totals;
  const empty = summary && t && t.accounts === 0;

  return (
    <div className="mx-auto max-w-[1600px] space-y-6">
      <div>
        <h1 className="text-2xl font-bold">OneDrive accounts</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Every OneDrive with its owner, files and storage, from the OneDrive usage report (last 30 days).
        </p>
        {summary?.freshness.last_success_at && (
          <p className="mt-1 text-xs text-slate-400 dark:text-slate-500">
            Collected {fmtDateTime(summary.freshness.last_success_at)}
          </p>
        )}
      </div>

      {error && (
        <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{error}</div>
      )}

      {summary?.names_concealed && (
        <p className="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-800 dark:bg-amber-950 dark:text-amber-200">
          <span aria-hidden>◆</span> Names are concealed in your usage reports, so OneDrives can&apos;t be matched to
          people. Only the tenant totals are shown. Turn off concealment in the Microsoft 365 admin centre
          (Settings, Org settings, Reports) to list accounts.
        </p>
      )}

      {empty && !summary.names_concealed && (
        <>
          <CollectorNoData
            collectorId="onedrive.accounts"
            collectorTitle="OneDrive accounts"
            freshness={summary.freshness}
            empty
            what="OneDrive accounts"
          />
          {demoLoaded === false && (
            <div className="flex flex-wrap gap-3">
              <LoadDemoDataButton />
            </div>
          )}
        </>
      )}

      {summary && t && t.accounts > 0 && (
        <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
          <KpiCard label="OneDrives" value={t.accounts.toLocaleString()} hint={`${t.deleted} deleted`} />
          <KpiCard label="Storage used" value={fmtBytes(t.storage_used_bytes)} hint="Across all OneDrives" />
          <KpiCard label="Files" value={t.files.toLocaleString()} hint={`${t.active_files.toLocaleString()} active`} />
          {!summary.names_concealed && (
            <KpiCard label="Matched to a user" value={t.matched.toLocaleString()} hint="By sign-in name or OneDrive address" />
          )}
        </div>
      )}

      {summary && !summary.names_concealed && !empty && (
        <div className="grid gap-6 lg:grid-cols-2">
          <ChartCard title="Highest storage users" subtitle="The ten OneDrives using the most storage">
            <BarTable
              rows={summary.charts.top_storage.map((t) => ({
                label: t.owner,
                value: t.storage_used_bytes,
                to: t.user_id ? `/users/${encodeURIComponent(t.user_id)}` : undefined,
              }))}
              valueLabel="Used"
              format={fmtBytes}
            />
          </ChartCard>
          <ChartCard title="% of allocation used" subtitle="OneDrives by how much of their allocation they use">
            <BarTable
              rows={[
                ...summary.charts.pct_used.bins.map((b) => ({ label: b.label, value: b.count })),
                ...(summary.charts.pct_used.not_reported > 0 ? [{ label: "No allocation reported", value: summary.charts.pct_used.not_reported }] : []),
              ]}
              valueLabel="OneDrives"
            />
          </ChartCard>
        </div>
      )}

      {summary && !summary.names_concealed && !empty && (
        <div className="card py-4">
          {personId && (
            <div className="px-5 pb-3">
              <PersonFilterChip param="user_id" what="their OneDrive" />
            </div>
          )}
          <ServerList<AccountRow>
            key={personId ?? "all"}
            external={external}
            endpoint="/inventory/onedrive/accounts"
            columns={COLUMNS}
            filters={FILTERS}
            searchPlaceholder="Owner, sign-in name or address"
            rowKey={(r) => r.site_id}
            defaultSort="owner"
            emptyMessage="No OneDrives."
            refreshKey={demoLoaded}
          />
        </div>
      )}
    </div>
  );
}
