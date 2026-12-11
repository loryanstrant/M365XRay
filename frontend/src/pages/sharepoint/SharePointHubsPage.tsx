import { Link } from "react-router-dom";
import ChartCard from "../../components/ChartCard";
import DataTable, { type Column } from "../../components/DataTable";
import EmptyState from "../../components/EmptyState";
import { fmtBytes } from "../../lib/bytes";
import { API, BarTable, Loading, SiteLink, StateMark, useGet, type SiteRowLite } from "./parts";

// Hub and site explorer (issue #47). API: /inventory/sharepoint/hubs. Needs the optional admin-list source.

interface Hub {
  hub_site_id: string;
  name: string;
  site_count: number;
  storage_used_bytes: number;
  active: number;
  stale: number;
  sites: SiteRowLite[];
}
interface Hubs {
  admin_list: { enabled: boolean; has_data: boolean };
  hubs: Hub[];
}

const HUB_COLUMNS: Column<Hub>[] = [
  {
    key: "name",
    header: "Hub",
    accessor: (h) => h.name,
    render: (h) => (
      <Link to={`/sharepoint-sites?hub=${encodeURIComponent(h.hub_site_id)}`} className="font-medium text-brand-700 hover:underline dark:text-brand-400">
        {h.name}
      </Link>
    ),
  },
  { key: "sites", header: "Sites", type: "number", align: "right", accessor: (h) => h.site_count },
  { key: "storage", header: "Storage used", type: "number", align: "right", accessor: (h) => h.storage_used_bytes, render: (h) => fmtBytes(h.storage_used_bytes) },
  { key: "active", header: "Active", type: "number", align: "right", accessor: (h) => h.active },
  { key: "stale", header: "Stale", type: "number", align: "right", accessor: (h) => h.stale },
];

const SITE_COLUMNS: Column<SiteRowLite & { hub: string }>[] = [
  { key: "hub", header: "Hub", accessor: (s) => s.hub, filter: "select" },
  { key: "name", header: "Site", accessor: (s) => s.name, render: (s) => <SiteLink id={s.id} name={s.name} /> },
  { key: "state", header: "Activity", accessor: (s) => s.state, filter: "select", render: (s) => <StateMark state={s.state} /> },
  { key: "used", header: "Storage used", type: "number", align: "right", accessor: (s) => s.storage_used_bytes, render: (s) => fmtBytes(s.storage_used_bytes) },
];

export default function SharePointHubsPage() {
  const { data, error } = useGet<Hubs>(`${API}/hubs`);
  const small = data?.hubs.filter((h) => h.site_count < 5) ?? [];
  const sites = data?.hubs.flatMap((h) => h.sites.map((s) => ({ ...s, hub: h.name }))) ?? [];
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Hub and site explorer</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">How sites are organised into hub sites.</p>
      </div>
      <Loading error={error} ready={!!data} />
      {data && !data.admin_list.has_data && (
        <EmptyState title="◇ Not collected">
          Hubs come only from the optional SharePoint admin-list source; Microsoft Graph doesn&apos;t return them. The source is{" "}
          {data.admin_list.enabled ? "on, but its last run returned no values" : "off"}.
        </EmptyState>
      )}
      {data && data.admin_list.has_data && (
        <>
          <ChartCard title="Hubs with fewer than 5 sites" subtitle="Candidates to merge or retire">
            <BarTable rows={small.map((h) => ({ label: h.name, value: h.site_count }))} valueLabel="Sites" empty="Every hub has 5 sites or more." />
          </ChartCard>
          <ChartCard title="Hubs" size="section" flush>
            <DataTable columns={HUB_COLUMNS} rows={data.hubs} getRowKey={(h) => h.hub_site_id} searchPlaceholder="Search hubs" />
          </ChartCard>
          <ChartCard title="Sites by hub" size="section" flush>
            <DataTable columns={SITE_COLUMNS} rows={sites} getRowKey={(s) => `${s.hub}:${s.id}`} searchPlaceholder="Search sites" />
          </ChartCard>
        </>
      )}
    </div>
  );
}
