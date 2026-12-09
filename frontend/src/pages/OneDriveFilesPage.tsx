import { useEffect, useState } from "react";
import { api } from "../api/client";
import DataTable, { type Column } from "../components/DataTable";
import { LoadDemoDataButton } from "../components/DemoDataCard";
import EmptyState from "../components/EmptyState";
import KpiCard from "../components/KpiCard";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { fmtDate, fmtDateTime } from "../lib/format";

// Types for /inventory/onedrive/files (api/routers/files.py).
interface FileItem {
  drive_item_id: string;
  kind: string;
  kind_label: string;
  name: string | null;
  owner_name: string | null;
  owner_upn: string | null;
  location_kind: "site" | "onedrive";
  site_url: string | null;
  modified_at: string | null;
  web_url: string | null;
}

interface FilesView {
  items: FileItem[];
  total: number;
  counts: { kind: string; label: string; hit_count: number; truncated: boolean }[];
  collected_at: string | null;
  private_index_ready: boolean | null;
  lists: string | null;
  freshness: { last_run_reason: string | null };
}

const COLUMNS: Column<FileItem>[] = [
  {
    key: "name",
    header: "File",
    accessor: (r) => r.name,
    fill: true,
    render: (r) =>
      r.web_url ? (
        <a href={r.web_url} target="_blank" rel="noreferrer" className="block truncate text-brand-600 hover:underline dark:text-brand-300">
          {r.name ?? "Unnamed file"}
        </a>
      ) : (
        (r.name ?? "Unnamed file")
      ),
  },
  { key: "kind", header: "Kind", accessor: (r) => r.kind_label, filter: "select" },
  {
    key: "where",
    header: "Location",
    accessor: (r) => (r.location_kind === "onedrive" ? "OneDrive" : "SharePoint site"),
    filter: "select",
  },
  { key: "owner", header: "Owner", accessor: (r) => r.owner_name ?? r.owner_upn, render: (r) => r.owner_name ?? r.owner_upn ?? "—" },
  {
    key: "modified",
    header: "Modified",
    type: "date",
    accessor: (r) => r.modified_at,
    render: (r) => fmtDate(r.modified_at),
    filterable: false,
  },
];

export default function OneDriveFilesPage() {
  const { demoLoaded } = useDemoStatus();
  const [data, setData] = useState<FilesView | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    api<FilesView>("/inventory/onedrive/files")
      .then((d) => live && setData(d))
      .catch((e) => live && setError(e instanceof Error ? e.message : "Couldn't load files"));
    return () => {
      live = false;
    };
  }, [demoLoaded]);

  const empty = data && data.total === 0 && data.counts.length === 0;
  const truncated = data?.counts.some((c) => c.truncated);

  return (
    <div className="mx-auto max-w-[1600px] space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Loop, Whiteboard and Lists files</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Loop, Fluid and Whiteboard files, and OneDrive Lists, found in the Microsoft Search index. The
          figures are approximate, and Loop workspaces are not covered.
        </p>
        {data?.collected_at && (
          <p className="mt-1 text-xs text-slate-400 dark:text-slate-500">Collected {fmtDateTime(data.collected_at)}</p>
        )}
      </div>

      {error && (
        <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{error}</div>
      )}

      {empty && (
        <>
          <EmptyState title="No Loop or Whiteboard data yet">
            This page fills in once the Loop, Whiteboard and Lists files (<code className="font-mono text-xs">onedrive.files</code>)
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

      {data && !empty && (
        <>
          <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
            {[...data.counts]
              .sort((a, b) => a.label.localeCompare(b.label))
              .map((c) => (
                <KpiCard key={c.kind} label={c.label} value={c.hit_count} hint="In the search index" />
              ))}
          </div>

          {data.private_index_ready === false && (
            <p className="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-800 dark:bg-amber-950 dark:text-amber-200">
              <span aria-hidden>◆</span> Files in people&apos;s own OneDrive that nobody has shared may be missing.
              Microsoft builds the index for private content the first time it is asked, which can take a week
              or more.
            </p>
          )}
          {data.lists && data.lists !== "counted" && (
            <p className="text-xs text-slate-500 dark:text-slate-400">OneDrive Lists {data.lists}.</p>
          )}

          <div className="card p-4">
            <h2 className="mb-3 text-lg font-semibold">Files</h2>
            <DataTable
              columns={COLUMNS}
              rows={data.items}
              getRowKey={(r) => r.drive_item_id}
              initialSort={{ key: "name", dir: "asc" }}
              filterable
              emptyMessage="No files."
              maxBodyHeight="max(20rem, calc(100vh - 26rem))"
            />
            {truncated && (
              <p className="mt-3 text-xs text-slate-500 dark:text-slate-400">
                The counts above include every file the index reports; the table lists the first 1,000 of each kind.
              </p>
            )}
          </div>
        </>
      )}
    </div>
  );
}
