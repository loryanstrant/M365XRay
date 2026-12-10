import { useMemo } from "react";
import type { Column } from "../../../../components/DataTable";
import ClassicDonut from "../../components/ClassicDonut";
import ClassicLine from "../../components/ClassicLine";
import ClassicPage from "../../components/ClassicPage";
import ClassicTable from "../../components/ClassicTable";
import KpiCard from "../../components/KpiCard";
import NotAvailable from "../../components/NotAvailable";
import { useSlicers } from "../../components/useSlicer";
import {
  SiteSlicerBar,
  type SiteRow,
  Status,
  activeState,
  countBy,
  daysSince,
  fmtDate,
  fmtGb,
  gbOf,
  guestLabel,
  isTestSite,
  sharingLabel,
  templateLabel,
  useSiteSlicers,
  useSites,
  yesNo,
} from "./common";

export const SITE_COLUMNS: Column<SiteRow>[] = [
  { key: "name", header: "Site", accessor: (s) => s.name },
  { key: "hub", header: "Hub", filter: "select", accessor: (s) => (s.hub_name ? s.hub_name : null) },
  { key: "active", header: "Activity", filter: "select", accessor: activeState },
  { key: "guests", header: "Guests can sign in", filter: "select", accessor: guestLabel },
  { key: "sharing", header: "External sharing", filter: "select", accessor: sharingLabel },
  { key: "template", header: "Site type", filter: "select", accessor: templateLabel },
  { key: "created", header: "Created", type: "date", accessor: (s) => s.created_at, render: (s) => fmtDate(s.created_at) },
  {
    key: "last",
    header: "Last activity",
    type: "date",
    accessor: (s) => s.last_activity_date,
    render: (s) => fmtDate(s.last_activity_date),
  },
  { key: "days", header: "Days since activity", type: "number", align: "right", accessor: (s) => daysSince(s.last_activity_date) },
  { key: "files", header: "Files", type: "number", align: "right", accessor: (s) => s.file_count },
  { key: "active_files", header: "Files viewed or edited", type: "number", align: "right", accessor: (s) => s.active_file_count },
  { key: "views", header: "Page views", type: "number", align: "right", accessor: (s) => s.page_views },
  {
    key: "gb",
    header: "Storage used (GB)",
    type: "number",
    align: "right",
    accessor: (s) => gbOf(s.storage_used_bytes),
    render: (s) => fmtGb(s.storage_used_bytes),
  },
  { key: "url", header: "URL", accessor: (s) => s.url },
];

export default function Sites() {
  const { data, error } = useSites();
  const slicers = useSlicers();
  const all = data?.items ?? [];
  const rows = useSiteSlicers(all, slicers);
  const adminData = !!data?.admin_list.has_data;

  const viewsByMonth = useMemo(() => {
    const m = new Map<string, number>();
    rows.forEach((r) => {
      if (r.last_activity_date && r.page_views)
        m.set(r.last_activity_date.slice(0, 7), (m.get(r.last_activity_date.slice(0, 7)) ?? 0) + r.page_views);
    });
    return [...m].sort(([a], [b]) => a.localeCompare(b)).map(([month, views]) => ({ month, views }));
  }, [rows]);

  if (error || !data) return <Status error={error} ready={!!data} />;

  return (
    <ClassicPage
      title="Sites"
      subtitle="Every site with its activity, size and (when collected) hub and sharing settings."
      slicers={<SiteSlicerBar rows={all} adminData={adminData} />}
    >
      <KpiCard
        label="Page views"
        value={rows.reduce((s, r) => s + (r.page_views ?? 0), 0).toLocaleString()}
        hint="In the usage report period"
        className="col-span-12 sm:col-span-6 xl:col-span-2"
      />
      <ClassicLine
        title="Page views"
        subtitle="By month of each site's last activity"
        data={viewsByMonth}
        xKey="month"
        series={[{ key: "views", name: "Page views" }]}
        className="col-span-12 md:col-span-6 xl:col-span-4"
      />
      {adminData ? (
        <>
          <ClassicDonut title="Guests allowed" data={countBy(rows, guestLabel)} valueLabel="Sites" className="col-span-12 md:col-span-6 xl:col-span-2" />
          <ClassicDonut title="External sharing" data={countBy(rows, sharingLabel)} valueLabel="Sites" className="col-span-12 md:col-span-6 xl:col-span-2" />
        </>
      ) : (
        <NotAvailable
          title="Guests allowed and external sharing"
          missing="Guest sign-in and external sharing per site"
          why={
            data.admin_list.enabled
              ? "The optional SharePoint admin-list source is on, but its last run returned no values."
              : "Microsoft Graph does not return them. They come only from the optional SharePoint admin-list source, which is off by default."
          }
          className="col-span-12 xl:col-span-4"
        />
      )}
      <ClassicDonut
        title="Title contains “test”"
        data={countBy(rows, (r) => yesNo(isTestSite(r)))}
        valueLabel="Sites"
        className="col-span-12 md:col-span-6 xl:col-span-2"
      />
      <ClassicTable
        title="Sites"
        subtitle={data.truncated ? `Showing the first ${all.length.toLocaleString()} of ${data.total.toLocaleString()} sites` : undefined}
        columns={SITE_COLUMNS.filter((c) => adminData || !["hub", "guests", "sharing"].includes(c.key))}
        rows={rows}
        getRowKey={(s) => s.id}
      />
    </ClassicPage>
  );
}
