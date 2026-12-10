import { Link } from "react-router-dom";
import ChartCard from "../../components/ChartCard";
import DataTable, { type Column } from "../../components/DataTable";
import { fmtBytes } from "../../lib/bytes";
import { fmtDate } from "../../lib/format";
import { API, Loading, SiteLink, useGet } from "./parts";

// Team and channel storage (issue #47). API: /inventory/sharepoint/team-storage.

interface Row {
  team_id: string;
  team: string;
  channel: string | null;
  channel_id: string | null;
  type: string;
  location: string;
  site_id: string | null;
  storage_used_bytes: number | null;
  last_activity_date: string | null;
}

const COLUMNS: Column<Row>[] = [
  {
    key: "team", header: "Team", accessor: (r) => r.team,
    render: (r) => <Link to={`/groups/${encodeURIComponent(r.team_id)}`} className="text-brand-700 hover:underline dark:text-brand-400">{r.team}</Link>,
  },
  { key: "channel", header: "Channel", accessor: (r) => r.channel, render: (r) => r.channel ?? <span className="text-slate-400 dark:text-slate-500">(Team site)</span> },
  { key: "type", header: "Type", accessor: (r) => r.type, filter: "select" },
  { key: "location", header: "Files location", accessor: (r) => r.location, filter: "select" },
  {
    key: "storage", header: "Storage used", type: "number", align: "right", accessor: (r) => r.storage_used_bytes,
    render: (r) => (r.storage_used_bytes === null ? "—" : r.site_id ? <SiteLink id={r.site_id} name={fmtBytes(r.storage_used_bytes)} /> : fmtBytes(r.storage_used_bytes)),
  },
  { key: "last", header: "Last activity", type: "date", accessor: (r) => r.last_activity_date, render: (r) => fmtDate(r.last_activity_date) },
];

export default function TeamsStoragePage() {
  const { data, error } = useGet<{ items: Row[]; note: string }>(`${API}/team-storage`);
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Team and channel storage</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Where each team&apos;s files live. Standard channels keep their files in the team site, whose storage is shown once on the
          team&apos;s own row; private and shared channels have their own sites.
        </p>
      </div>
      <Loading error={error} ready={!!data} />
      {data && (
        <ChartCard title="Channels" size="section" flush subtitle={`${data.items.length.toLocaleString()} rows`}>
          <DataTable columns={COLUMNS} rows={data.items} getRowKey={(r) => `${r.team_id}:${r.channel_id ?? "site"}`}
            searchPlaceholder="Search teams and channels" emptyMessage="No teams collected yet. Run Teams and SharePoint sites on the Collectors page." />
        </ChartCard>
      )}
    </div>
  );
}
