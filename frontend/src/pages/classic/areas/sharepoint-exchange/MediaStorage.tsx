import { useMemo } from "react";
import type { Column } from "../../../../components/DataTable";
import ClassicBar from "../../components/ClassicBar";
import ClassicDonut from "../../components/ClassicDonut";
import ClassicPage from "../../components/ClassicPage";
import ClassicTable from "../../components/ClassicTable";
import KpiCard from "../../components/KpiCard";
import Slicer from "../../components/Slicer";
import { applySlicers, useSlicers } from "../../components/useSlicer";
import { BASE, GB, Status, fmtGb, fmtTb, gbOf, useFetch, type SitesResponse } from "./common";

interface MediaItem {
  drive_item_id: string;
  name: string | null;
  extension: string | null;
  size_bytes: number | null;
  location_kind: string;
  site_id: string | null;
  owner_name: string | null;
  owner_upn: string | null;
  created_by_display_name: string | null;
  web_url: string | null;
}

interface MediaResponse {
  items: MediaItem[];
  summary: {
    by_extension: { extension: string; count: number }[];
    by_size_band: { band: string; count: number }[];
    all_files: number | null;
    total_bytes: number | null;
    totals_complete: boolean;
    truncated: boolean;
  };
  creators: { creator_name: string | null; creator_email: string | null; file_count: number; total_bytes: number }[];
}

/** Size bands in GB: video files are large, so the steps start at 1 GB. */
const SIZE_BANDS: [string, number][] = [
  ["Under 1 GB", 1],
  ["1 to 5 GB", 5],
  ["5 to 10 GB", 10],
  ["10 to 50 GB", 50],
];
const sizeBand = (m: MediaItem): string => {
  const g = (m.size_bytes ?? 0) / GB;
  for (const [label, max] of SIZE_BANDS) if (g < max) return label;
  return "50 GB or more";
};
const SIZE_ORDER = [...SIZE_BANDS.map(([l]) => l), "50 GB or more"];
const owner = (m: MediaItem) => m.owner_name ?? m.created_by_display_name ?? "Unknown";
const ext = (m: MediaItem) => (m.extension ?? "unknown").toLowerCase();

export default function MediaStorage() {
  const media = useFetch<MediaResponse>("/inventory/media-files");
  const sites = useFetch<SitesResponse>(`${BASE}/sites?kind=all`);
  const slicers = useSlicers();
  const siteById = useMemo(
    () => new Map((sites.data?.items ?? []).filter((s) => s.site_collection_id).map((s) => [s.site_collection_id as string, s])),
    [sites.data],
  );
  const siteName = (m: MediaItem) => (m.location_kind === "onedrive" ? "OneDrive" : (m.site_id && siteById.get(m.site_id)?.name) || "Unknown site");
  const hubName = (m: MediaItem) => (m.site_id && siteById.get(m.site_id)?.hub_name) || "(No hub)";

  const all = media.data?.items ?? [];
  const rows = useMemo(
    () => applySlicers(all, slicers, { type: ext, size: sizeBand, site: siteName, hub: hubName, user: owner }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [all, slicers, siteById],
  );
  const error = media.error ?? sites.error;
  if (error || !media.data) return <Status error={error} ready={!!media.data} />;

  const s = media.data.summary;
  const hasHubs = [...siteById.values()].some((x) => x.hub_name);
  const sampleBytes = rows.reduce((sum, m) => sum + (m.size_bytes ?? 0), 0);
  const total = s.total_bytes !== null && Object.keys(slicers).length === 0 ? s.total_bytes : sampleBytes;
  const creators = media.data.creators;
  const name = (c: (typeof creators)[number]) => c.creator_name ?? c.creator_email ?? "Unknown";

  return (
    <ClassicPage
      title="Media storage"
      subtitle="Video files in the Microsoft Search index. The table lists the largest files; the counts cover everything the index holds."
      slicers={
        <>
          {hasHubs && <Slicer param="hub" label="Hub" options={[...new Set(all.map(hubName))]} />}
          <Slicer param="site" label="Site" options={[...new Set(all.map(siteName))]} />
          <Slicer param="user" label="User" options={[...new Set(all.map(owner))]} />
          <Slicer param="type" label="File type" options={[...new Set(all.map(ext))]} />
          <Slicer param="size" label="Size" options={SIZE_ORDER} />
        </>
      }
    >
      <KpiCard
        label="Total storage used (TB)"
        value={fmtTb(total)}
        hint={Object.keys(slicers).length === 0 && s.total_bytes !== null ? "All video files in the index" : "The largest files shown below"}
        className="col-span-12 sm:col-span-6 xl:col-span-3"
      />
      <KpiCard label="Files listed" value={rows.length.toLocaleString()} hint={s.all_files !== null ? `${s.all_files.toLocaleString()} in the index` : undefined} className="col-span-12 sm:col-span-6 xl:col-span-3" />
      <ClassicDonut
        title="File types"
        subtitle="All video files in the index"
        data={s.by_extension.map((e) => ({ name: e.extension, value: e.count })).sort((a, b) => b.value - a.value)}
        valueLabel="Files"
        className="col-span-12 xl:col-span-6"
      />
      <ClassicTable
        title="Media files"
        subtitle={s.truncated ? "The index holds more files than are listed here" : undefined}
        columns={COLUMNS(siteName, owner)}
        rows={rows}
        getRowKey={(m) => m.drive_item_id}
        className="col-span-12 xl:col-span-8"
      />
      <div className="col-span-12 space-y-4 xl:col-span-4">
        <div className="grid grid-cols-1 gap-4">
          <ClassicBar
            title="Top video creators by quantity"
            subtitle="Everything in the index"
            data={[...creators].sort((a, b) => b.file_count - a.file_count).slice(0, 10).map((c) => ({ name: name(c), value: c.file_count }))}
            valueLabel="Files"
            className=""
          />
          <ClassicBar
            title="Top video creators by size (GB)"
            subtitle="Everything in the index"
            data={[...creators].sort((a, b) => b.total_bytes - a.total_bytes).slice(0, 10).map((c) => ({ name: name(c), value: Number((c.total_bytes / GB).toFixed(1)) }))}
            valueLabel="GB"
            className=""
          />
        </div>
      </div>
    </ClassicPage>
  );
}

const COLUMNS = (siteName: (m: MediaItem) => string, ownerOf: (m: MediaItem) => string): Column<MediaItem>[] => [
  { key: "name", header: "File", accessor: (m) => m.name },
  { key: "owner", header: "Owner", filter: "select", accessor: ownerOf },
  { key: "type", header: "Type", filter: "select", accessor: ext },
  { key: "site", header: "Site", filter: "select", accessor: siteName },
  { key: "gb", header: "Size (GB)", type: "number", align: "right", accessor: (m) => gbOf(m.size_bytes), render: (m) => fmtGb(m.size_bytes) },
  {
    key: "url",
    header: "Link",
    accessor: (m) => m.web_url,
    render: (m) =>
      m.web_url ? (
        <a href={m.web_url} target="_blank" rel="noreferrer" className="text-brand-600 hover:underline dark:text-brand-400">
          Open
        </a>
      ) : (
        "—"
      ),
  },
];
