import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import DataTable, { type Column } from "../components/DataTable";
import { LoadDemoDataButton } from "../components/DemoDataCard";
import CollectorNoData from "../components/CollectorNoData";
import KpiCard from "../components/KpiCard";
import PersonFilterChip, { usePersonParam } from "../components/PersonFilterChip";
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

interface PersonRow {
  user_id: string;
  name: string;
  upn: string | null;
  loop_files: number;
  whiteboard_files: number;
  lists: number;
}

const PEOPLE_COLUMNS: Column<PersonRow>[] = [
  {
    key: "name",
    header: "Person",
    accessor: (p) => p.name,
    fill: true,
    render: (p) => (
      <Link to={`/users/${encodeURIComponent(p.user_id)}`} className="font-medium text-brand-700 hover:underline dark:text-brand-400">
        {p.name}
      </Link>
    ),
  },
  { key: "loop", header: "Loop files", type: "number", align: "right", accessor: (p) => p.loop_files, filterable: false },
  { key: "wb", header: "Whiteboard files", type: "number", align: "right", accessor: (p) => p.whiteboard_files, filterable: false },
  { key: "lists", header: "Lists in OneDrive", type: "number", align: "right", accessor: (p) => p.lists, filterable: false },
];

interface FilesView {
  people: PersonRow[];
  items: FileItem[];
  total: number;
  counts: { kind: string; label: string; hit_count: number; truncated: boolean }[];
  collected_at: string | null;
  private_index_ready: boolean | null;
  lists: string | null;
  freshness: { last_run_reason: string | null; last_run_status: string | null };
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
  // `?owner=` (and `?kind=`) list one person's files (drill-through from the footprint, issue #58).
  const owner = usePersonParam("owner");
  const [params] = useSearchParams();
  const kindParam = params.get("kind");
  const kind = kindParam && ["loop", "fluid", "whiteboard", "list"].includes(kindParam) ? kindParam : null;

  useEffect(() => {
    let live = true;
    const qs = new URLSearchParams();
    if (owner) qs.set("owner", owner);
    if (kind) qs.set("kind", kind);
    api<FilesView>(`/inventory/onedrive/files${qs.toString() ? `?${qs}` : ""}`)
      .then((d) => live && setData(d))
      .catch((e) => live && setError(e instanceof Error ? e.message : "Couldn't load files"));
    return () => {
      live = false;
    };
  }, [demoLoaded, owner, kind]);

  const empty = data && data.total === 0 && data.counts.length === 0;
  const truncated = data?.counts.some((c) => c.truncated);

  return (
    <div className="mx-auto max-w-[1600px] space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Loop and Whiteboard files, and OneDrive lists</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Loop, Fluid and Whiteboard files, and the lists people keep in OneDrive, found in the
          Microsoft Search index. The figures are approximate, and Loop workspaces are not covered.
        </p>
        {data?.collected_at && (
          <p className="mt-1 text-xs text-slate-400 dark:text-slate-500">Collected {fmtDateTime(data.collected_at)}</p>
        )}
      </div>

      <PersonFilterChip param="owner" what={kind ? `${kind} files they own` : "their files and lists"} />

      {error && (
        <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{error}</div>
      )}

      {empty && (
        <>
          <CollectorNoData
            collectorId="onedrive.files"
            collectorTitle="Loop and Whiteboard files, and OneDrive lists"
            freshness={data.freshness}
            empty
            what="Loop or Whiteboard files, or OneDrive lists"
          />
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
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-lg font-semibold">Per person</h2>
              <a href="#onedrive-files" className="text-sm text-brand-700 hover:underline dark:text-brand-300">Skip to files</a>
            </div>
            <DataTable
              columns={PEOPLE_COLUMNS}
              rows={data.people}
              getRowKey={(p) => p.user_id}
              initialSort={{ key: "name", dir: "asc" }}
              filterable
              searchPlaceholder="Search people"
              emptyMessage="No Loop, Whiteboard or list owners matched to people yet."
            />
            <p className="mt-3 text-xs text-slate-500 dark:text-slate-400">
              File counts are from the files listed below (a sample for a large tenant); list counts are complete and leave out
              lists Microsoft creates itself.
            </p>
          </div>

          <div className="card p-4">
            <h2 id="onedrive-files" tabIndex={-1} className="mb-3 scroll-mt-20 text-lg font-semibold">Files</h2>
            <DataTable
              columns={COLUMNS}
              rows={data.items}
              getRowKey={(r) => r.drive_item_id}
              initialSort={{ key: "name", dir: "asc" }}
              filterable
              searchPlaceholder="Search files"
              emptyMessage="No files."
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
