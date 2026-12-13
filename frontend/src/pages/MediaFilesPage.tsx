import { useEffect, useState } from "react";
import { api } from "../api/client";
import DataTable, { type Column } from "../components/DataTable";
import { LoadDemoDataButton } from "../components/DemoDataCard";
import CollectorNoData from "../components/CollectorNoData";
import KpiCard from "../components/KpiCard";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { fmtBytes } from "../lib/bytes";
import { fmtDate, fmtDateTime } from "../lib/format";
import ChartCard from "../components/ChartCard";
import { BarTable, SiteLink } from "./sharepoint/parts";

// Types for /inventory/media-files (api/routers/files.py).
interface MediaItem {
  drive_item_id: string;
  name: string | null;
  extension: string | null;
  size_bytes: number | null;
  size_band: string | null;
  location_kind: "site" | "onedrive";
  site_360_id: string | null;
  site_name: string | null;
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
    all_files: number | null;
    total_bytes: number | null;
    totals_complete: boolean;
  };
  creators: { creator_email: string | null; creator_user_id: string | null; creator_name: string | null; file_count: number; total_bytes: number }[];
  freshness: { last_run_reason: string | null; last_run_status: string | null };
}

const creatorLabel = (c: MediaView["creators"][number]) => c.creator_name ?? c.creator_email ?? "Unknown creator";
const topCreators = (rows: MediaView["creators"], by: "file_count" | "total_bytes") =>
  [...rows].sort((a, b) => b[by] - a[by] || creatorLabel(a).localeCompare(creatorLabel(b))).slice(0, 10)
    .map((c) => ({ label: creatorLabel(c), value: c[by], to: c.creator_user_id ? `/users/${encodeURIComponent(c.creator_user_id)}` : undefined }));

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
  { key: "band", header: "Size band", accessor: (r) => r.size_band, filter: "select" },
  {
    key: "where",
    header: "Location",
    accessor: (r) => (r.location_kind === "onedrive" ? "OneDrive" : "SharePoint site"),
    filter: "select",
  },
  {
    key: "site",
    header: "Site",
    accessor: (r) => r.site_name,
    filter: "select",
    render: (r) => (r.site_360_id ? <SiteLink id={r.site_360_id} name={r.site_name ?? "Site"} /> : <span className="text-slate-400 dark:text-slate-500">—</span>),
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
          <CollectorNoData
            collectorId="sharepoint.media_files"
            collectorTitle="Media files"
            freshness={data.freshness}
            empty
            what="media files"
          />
          {demoLoaded === false && (
            <div className="flex flex-wrap gap-3">
              <LoadDemoDataButton />
            </div>
          )}
        </>
      )}

      {data && s && !empty && (
        <>
          <div className="grid gap-3 sm:grid-cols-3" data-testid="media-file-stats">
            <KpiCard label="Video files" value={(s.all_files ?? s.total_hits)?.toLocaleString() ?? "—"} hint="In the search index" />
            <KpiCard
              label="Total storage"
              value={s.total_bytes === null ? "—" : fmtBytes(s.total_bytes)}
              hint={s.totals_complete ? "Every video file" : "Not every file was counted"}
              info="From the per-run totals, which cover every video file the index returned, not just the large ones listed below."
            />
            <KpiCard
              label="Over 100 MB"
              value={s.large_files?.toLocaleString() ?? "—"}
              hint={s.by_size_band.slice(2).map((b) => `${b.band}: ${b.count.toLocaleString()}`).join(" · ") || "Largest are listed below"}
            />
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

          <div className="grid gap-6 lg:grid-cols-2">
            <ChartCard title="Top creators by number of files" subtitle="The ten people who created the most video files" info="From the per-run creator totals, which cover every video file, not only the large ones listed below.">
              <BarTable rows={topCreators(data.creators, "file_count")} valueLabel="Files" empty="No creator totals collected yet. Run Media files again." />
            </ChartCard>
            <ChartCard title="Top creators by storage" subtitle="The ten people whose video files take the most space">
              <BarTable rows={topCreators(data.creators, "total_bytes")} valueLabel="Storage" format={fmtBytes} empty="No creator totals collected yet. Run Media files again." />
            </ChartCard>
          </div>

          <div className="card p-4">
            <h2 className="mb-3 text-lg font-semibold">Largest video files</h2>
            <DataTable
              columns={COLUMNS}
              rows={data.items}
              getRowKey={(r) => r.drive_item_id}
              initialSort={{ key: "name", dir: "asc" }}
              filterable
              searchPlaceholder="Search video files"
              emptyMessage="No files over 100 MB."
            />
            <p className="mt-3 text-xs text-slate-500 dark:text-slate-400">
              {s.truncated
                ? `Showing the largest ${data.total.toLocaleString()} of ${(s.large_files ?? 0).toLocaleString()} files over 100 MB. `
                : ""}
              This table is a sample: only the largest files over 100 MB are kept. The totals, types, size bands and creators above
              are complete. Owner is matched from the OneDrive address; files in team sites show their creator&apos;s name.
            </p>
          </div>
        </>
      )}
    </div>
  );
}
