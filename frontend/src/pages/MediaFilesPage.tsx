import { useEffect, useState } from "react";
import { api } from "../api/client";
import DataTable, { type Column } from "../components/DataTable";
import { LoadDemoDataButton } from "../components/DemoDataCard";
import EmptyState from "../components/EmptyState";
import KpiCard from "../components/KpiCard";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { fmtBytes } from "../lib/bytes";
import { fmtDate, fmtDateTime } from "../lib/format";

// Types for /inventory/media-files (api/routers/files.py).
interface MediaItem {
  drive_item_id: string;
  name: string | null;
  extension: string | null;
  size_bytes: number | null;
  location_kind: "site" | "onedrive";
  owner_user_id: string | null;
  owner_name: string | null;
  owner_upn: string | null;
  created_by_display_name: string | null;
  created_at: string | null;
  modified_at: string | null;
  web_url: string | null;
}

interface MediaView {
  items: MediaItem[];
  total: number;
  summary: {
    region: string | null;
    collected_at: string | null;
    by_extension: { extension: string; count: number }[];
    by_size_band: { band: string; count: number }[];
    total_hits: number | null;
    large_files: number | null;
    truncated: boolean;
    private_index_ready: boolean | null;
  };
  freshness: { last_run_reason: string | null; last_run_status: string | null };
}

const COLUMNS: Column<MediaItem>[] = [
  {
    key: "name",
    header: "File",
    accessor: (r) => r.name,
    fill: true,
    render: (r) => (
      <span className="block min-w-0 truncate font-medium text-slate-900 dark:text-slate-100">
        {r.web_url ? (
          <a href={r.web_url} target="_blank" rel="noreferrer" className="text-brand-600 hover:underline dark:text-brand-300">
            {r.name ?? "Unnamed file"}
          </a>
        ) : (
          (r.name ?? "Unnamed file")
        )}
      </span>
    ),
  },
  { key: "ext", header: "Type", accessor: (r) => r.extension?.toUpperCase(), filter: "select" },
  {
    key: "size",
    header: "Size",
    type: "number",
    align: "right",
    accessor: (r) => r.size_bytes,
    render: (r) => fmtBytes(r.size_bytes),
    filterable: false,
  },
  {
    key: "where",
    header: "Location",
    accessor: (r) => (r.location_kind === "onedrive" ? "OneDrive" : "SharePoint site"),
    filter: "select",
  },
  {
    key: "owner",
    header: "Owner",
    accessor: (r) => r.owner_name ?? r.owner_upn ?? r.created_by_display_name,
    render: (r) =>
      r.owner_name ?? r.owner_upn ?? (r.created_by_display_name ? `${r.created_by_display_name} (creator)` : "—"),
  },
  {
    key: "modified",
    header: "Modified",
    type: "date",
    accessor: (r) => r.modified_at,
    render: (r) => fmtDate(r.modified_at),
    filterable: false,
  },
];

export default function MediaFilesPage() {
  const { demoLoaded } = useDemoStatus();
  const [data, setData] = useState<MediaView | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    api<MediaView>("/inventory/media-files")
      .then((d) => live && setData(d))
      .catch((e) => live && setError(e instanceof Error ? e.message : "Couldn't load media files"));
    return () => {
      live = false;
    };
  }, [demoLoaded]);

  const s = data?.summary;
  const empty = data && data.total === 0 && s && s.by_extension.length === 0;

  return (
    <div className="mx-auto max-w-[1600px] space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Media files</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Video files in SharePoint and OneDrive, and the largest ones. Figures come from the Microsoft
          Search index, so they are approximate.
        </p>
        {s?.collected_at && (
          <p className="mt-1 text-xs text-slate-400 dark:text-slate-500">Collected {fmtDateTime(s.collected_at)}</p>
        )}
      </div>

      {error && (
        <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{error}</div>
      )}

      {empty && (
        <>
          <EmptyState title="No media file data yet">
            This page fills in once the Media files (<code className="font-mono text-xs">sharepoint.media_files</code>)
            collector has run. It needs the <code className="font-mono text-xs">Files.Read.All</code> permission and a
            Microsoft Search region in Settings.
            {data.freshness.last_run_reason && (
              <span className="mt-2 block">Last run: {data.freshness.last_run_reason}</span>
            )}
          </EmptyState>
          {demoLoaded === false && (
            <div className="flex flex-wrap gap-3">
              <LoadDemoDataButton />
            </div>
          )}
        </>
      )}

      {data && s && !empty && (
        <>
          <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
            <KpiCard label="Video files" value={s.total_hits ?? "—"} hint="In the search index" />
            <KpiCard label="Over 100 MB" value={s.large_files ?? "—"} hint="Largest are listed below" />
            {s.by_size_band.slice(2).map((b) => (
              <KpiCard key={b.band} label={b.band} value={b.count} hint="Video files" />
            ))}
          </div>

          {s.private_index_ready === false && (
            <p className="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-800 dark:bg-amber-950 dark:text-amber-200">
              <span aria-hidden>◆</span> Files in people&apos;s own OneDrive that nobody has shared may be missing.
              Microsoft builds the index for private content the first time it is asked, which can take a week
              or more. Weekly runs keep asking.
            </p>
          )}

          <div className="grid gap-6 lg:grid-cols-2">
            <div className="card p-4">
              <h2 className="mb-3 text-lg font-semibold">By type</h2>
              <DataTable
                columns={[
                  { key: "type", header: "Type", accessor: (r: { extension: string }) => r.extension.toUpperCase() },
                  { key: "n", header: "Files", type: "number", align: "right", accessor: (r: { count: number }) => r.count, filterable: false },
                ]}
                rows={s.by_extension}
                getRowKey={(r) => r.extension}
                initialSort={{ key: "type", dir: "asc" }}
                emptyMessage="No types."
              />
            </div>
            <div className="card p-4">
              <h2 className="mb-3 text-lg font-semibold">By size</h2>
              <DataTable
                columns={[
                  { key: "band", header: "Size", accessor: (r: { band: string }) => r.band },
                  { key: "n", header: "Files", type: "number", align: "right", accessor: (r: { count: number }) => r.count, filterable: false },
                ]}
                rows={s.by_size_band}
                getRowKey={(r) => r.band}
                initialSort={{ key: "band", dir: "asc" }}
                emptyMessage="No sizes."
              />
            </div>
          </div>

          <div className="card p-4">
            <h2 className="mb-3 text-lg font-semibold">Largest video files</h2>
            <DataTable
              columns={COLUMNS}
              rows={data.items}
              getRowKey={(r) => r.drive_item_id}
              initialSort={{ key: "name", dir: "asc" }}
              filterable
              emptyMessage="No files over 100 MB."
              maxBodyHeight="max(20rem, calc(100vh - 26rem))"
            />
            <p className="mt-3 text-xs text-slate-500 dark:text-slate-400">
              {s.truncated
                ? `Showing the largest ${data.total.toLocaleString()} of ${(s.large_files ?? 0).toLocaleString()} files over 100 MB. `
                : ""}
              Owner is matched from the OneDrive address; files in team sites show their creator&apos;s name.
            </p>
          </div>
        </>
      )}
    </div>
  );
}
