import { useMemo } from "react";
import type { Column } from "../../../../components/DataTable";
import ClassicPage from "../../components/ClassicPage";
import ClassicTable from "../../components/ClassicTable";
import KpiCard from "../../components/KpiCard";
import { useSlicers } from "../../components/useSlicer";
import { SITE_COLUMNS } from "./Sites";
import { SiteSlicerBar, type SiteRow, Status, useSiteSlicers, useSites } from "./common";

const key = (s: SiteRow) => s.name.trim().toLowerCase();

interface TitleCount {
  title: string;
  count: number;
}

const TITLE_COLUMNS: Column<TitleCount>[] = [
  { key: "title", header: "Title", accessor: (t) => t.title },
  { key: "count", header: "Sites", type: "number", align: "right", accessor: (t) => t.count },
];

export default function DuplicateSites() {
  const { data, error } = useSites();
  const slicers = useSlicers();
  const all = data?.items ?? [];
  const rows = useSiteSlicers(all, slicers);

  // A title is a duplicate when another site has the same name, ignoring case and spacing.
  const { counts, dupes } = useMemo(() => {
    const m = new Map<string, number>();
    all.forEach((s) => m.set(key(s), (m.get(key(s)) ?? 0) + 1));
    return { counts: m, dupes: new Set([...m].filter(([, n]) => n > 1).map(([k]) => k)) };
  }, [all]);

  const titles = useMemo(() => {
    const seen = new Map<string, TitleCount>();
    rows.filter((s) => dupes.has(key(s))).forEach((s) => seen.set(key(s), { title: s.name, count: counts.get(key(s)) ?? 0 }));
    return [...seen.values()];
  }, [rows, dupes, counts]);

  if (error || !data) return <Status error={error} ready={!!data} />;
  const adminData = data.admin_list.has_data;
  const dupRows = rows.filter((s) => dupes.has(key(s)));
  const columns: Column<SiteRow>[] = [
    ...SITE_COLUMNS.filter((c) => adminData || !["hub", "guests", "sharing"].includes(c.key)),
    ...(adminData ? [{ key: "created_by", header: "Created by", accessor: (s: SiteRow) => s.created_by } as Column<SiteRow>] : []),
  ];

  return (
    <ClassicPage
      title="Duplicate site check"
      subtitle="Sites that share a title with another site (case and spacing ignored)."
      slicers={<SiteSlicerBar rows={all} adminData={adminData} />}
    >
      <KpiCard label="Titles used more than once" value={titles.length.toLocaleString()} className="col-span-12 sm:col-span-6 xl:col-span-3" />
      <KpiCard label="Sites with a duplicated title" value={dupRows.length.toLocaleString()} className="col-span-12 sm:col-span-6 xl:col-span-3" />
      <ClassicTable
        title="Duplicated titles"
        columns={TITLE_COLUMNS}
        rows={titles}
        getRowKey={(t) => t.title.toLowerCase()}
        emptyMessage="No two sites share a title."
        className="col-span-12 lg:col-span-4"
      />
      <ClassicTable
        title="Sites with a duplicated title"
        subtitle={adminData ? undefined : "The creator is only collected with the optional SharePoint admin-list source, which is off or empty."}
        columns={columns}
        rows={dupRows}
        getRowKey={(s) => s.id}
        emptyMessage="No two sites share a title."
        className="col-span-12 lg:col-span-8"
      />
    </ClassicPage>
  );
}
