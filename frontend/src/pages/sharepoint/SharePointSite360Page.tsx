import type { ReactNode } from "react";
import { Link, useParams } from "react-router-dom";
import AskAboutButton from "../../components/AskAboutButton";
import ChartCard from "../../components/ChartCard";
import DataTable, { type Column } from "../../components/DataTable";
import KpiCard from "../../components/KpiCard";
import { fmtBytes } from "../../lib/bytes";
import { fmtDate } from "../../lib/format";
import type { SharingActivity } from "../../api/sharepoint";
import { FreshnessLine } from "../GroupsPage";
import type { GroupFreshness } from "../../api/groups";
import { API, Loading, NotCollected, StateMark, useGet } from "./parts";

// Site 360 (issue #47). API: /inventory/sharepoint/site-360/{id}.

interface ListRow { id: string; name: string | null; template: string | null; item_count: number | null; item_count_capped: boolean; last_item_modified_at: string | null; web_url: string | null }
interface MediaRow { name: string | null; extension: string | null; size_bytes: number | null; web_url: string | null }
interface Site360 {
  site: {
    id: string; name: string | null; web_url: string | null; is_personal_site: boolean; created_at: string | null; created_by: string | null;
    owner_display_name: string | null; archive_status: string | null; admin_archive_status: string | null; lock_state: string | null;
  };
  state: string;
  test_named: boolean;
  template: string | null;
  group: { id: string; name: string | null; is_team: boolean } | null;
  channel: { team_id: string; team: string | null; channel: string | null; type: string } | null;
  hub: { hub_site_id: string; name: string | null; is_hub: boolean } | null;
  storage: { used_bytes: number | null; quota_bytes: number | null; files: number | null; page_views: number | null; last_activity_date: string | null };
  lists: ListRow[];
  media: { count: number; total_bytes: number; items: MediaRow[] };
  onedrive: { user_id: string | null; owner: string | null; files: number | null; storage_used_bytes: number | null; storage_allocated_bytes: number | null } | null;
  sharing: { capability: string | null; allow_guest_sign_in: boolean | null; anonymous_link_count: number | null; company_link_count: number | null; collected: boolean };
  sharing_activity: { title: string; note: string; activity: SharingActivity | null; freshness: GroupFreshness };
  concerns: { check_id: string; title: string; severity: string; evidence: Record<string, unknown> }[];
}

const CONCERN_COLUMNS: Column<Site360["concerns"][number]>[] = [
  { key: "title", header: "Concern", accessor: (c) => c.title },
  {
    key: "severity",
    header: "Severity",
    filter: "select",
    accessor: (c) => c.severity,
    render: (c) => (
      <span className="whitespace-nowrap capitalize">
        <span aria-hidden>{c.severity === "high" ? "▲" : c.severity === "medium" ? "◆" : "●"}</span> {c.severity}
      </span>
    ),
  },
];

const LIST_COLUMNS: Column<ListRow>[] = [
  { key: "name", header: "List", accessor: (l) => l.name ?? l.id, render: (l) => (l.web_url ? <a href={l.web_url} target="_blank" rel="noreferrer" className="text-brand-700 hover:underline dark:text-brand-400">{l.name ?? l.id}</a> : (l.name ?? l.id)) },
  { key: "template", header: "Type", accessor: (l) => l.template, filter: "select" },
  { key: "items", header: "Items", type: "number", align: "right", accessor: (l) => l.item_count, render: (l) => (l.item_count === null ? "—" : `${l.item_count.toLocaleString()}${l.item_count_capped ? "+" : ""}`) },
  { key: "last", header: "Last item modified", type: "date", accessor: (l) => l.last_item_modified_at, render: (l) => fmtDate(l.last_item_modified_at) },
];

const MEDIA_COLUMNS: Column<MediaRow>[] = [
  { key: "name", header: "File", accessor: (m) => m.name },
  { key: "ext", header: "Type", accessor: (m) => m.extension, filter: "select" },
  { key: "size", header: "Size", type: "number", align: "right", accessor: (m) => m.size_bytes, render: (m) => fmtBytes(m.size_bytes) },
];

const Row = ({ label, children }: { label: string; children: ReactNode }) => (
  <div className="flex gap-4 border-t border-slate-100 py-2 text-sm first:border-t-0 dark:border-slate-700">
    <dt className="w-44 shrink-0 text-slate-500 dark:text-slate-400">{label}</dt>
    <dd className="min-w-0 flex-1 break-words text-slate-800 dark:text-slate-100">{children}</dd>
  </div>
);

export default function SharePointSite360Page() {
  const { id = "" } = useParams();
  const { data, error } = useGet<Site360>(`${API}/site-360/${encodeURIComponent(id)}`);
  const s = data?.site;
  const sh = data?.sharing;
  return (
    <div className="space-y-6">
      <div>
        <p className="text-sm"><Link to="/sharepoint-sites" className="text-brand-700 hover:underline dark:text-brand-400">SharePoint sites</Link></p>
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-2xl font-bold">{s?.name ?? "Site 360"}</h1>
          {s && <AskAboutButton type="site" id={id} />}
        </div>
        {data && <p className="mt-1 text-sm"><StateMark state={data.state} />{data.test_named ? " · named “test”" : ""}</p>}
      </div>
      <Loading error={error} ready={!!data} />
      {data && s && (
        <>
          <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
            <KpiCard label="Storage used" value={fmtBytes(data.storage.used_bytes)} hint={data.storage.quota_bytes ? `of ${fmtBytes(data.storage.quota_bytes)} quota` : undefined} />
            <KpiCard label="Files" value={data.storage.files?.toLocaleString() ?? "—"} />
            <KpiCard label="Page views" value={data.storage.page_views?.toLocaleString() ?? "—"} />
            <KpiCard label="Last activity" value={fmtDate(data.storage.last_activity_date)} />
          </div>

          <ChartCard title="Properties" size="section">
            <dl>
              <Row label="Address">{s.web_url ? <a href={s.web_url} target="_blank" rel="noreferrer" className="text-brand-700 hover:underline dark:text-brand-400">{s.web_url}</a> : "—"}</Row>
              <Row label="Template">{data.template ?? "—"}</Row>
              <Row label="Created">{fmtDate(s.created_at)}{s.created_by ? ` by ${s.created_by}` : ""}</Row>
              <Row label="Owner">{s.owner_display_name ?? "—"}</Row>
              <Row label="Archive state">{s.admin_archive_status ?? s.archive_status ?? <NotCollected />}</Row>
              <Row label="Lock state">{s.lock_state ?? <NotCollected />}</Row>
              <Row label="Group or team">
                {data.group ? <Link to={`/groups/${encodeURIComponent(data.group.id)}`} className="text-brand-700 hover:underline dark:text-brand-400">{data.group.name ?? data.group.id}{data.group.is_team ? " (team)" : ""}</Link> : "Not connected to a group"}
              </Row>
              <Row label="Channel">
                {data.channel ? <Link to={`/groups/${encodeURIComponent(data.channel.team_id)}`} className="text-brand-700 hover:underline dark:text-brand-400">{data.channel.channel} ({data.channel.type}) in {data.channel.team ?? data.channel.team_id}</Link> : "Not a channel site"}
              </Row>
              <Row label="Hub">{data.hub ? `${data.hub.name ?? data.hub.hub_site_id}${data.hub.is_hub ? " (this site is the hub)" : ""}` : sh?.collected ? "Not in a hub" : <NotCollected title="Needs the optional SharePoint admin-list source" />}</Row>
            </dl>
          </ChartCard>

          <ChartCard title="Sharing" size="section" subtitle={sh?.collected ? undefined : "These need the optional SharePoint admin-list source, which is off or returned nothing."}>
            <dl>
              <Row label="External sharing">{sh?.capability ?? <NotCollected />}</Row>
              <Row label="Guests can sign in">{sh?.allow_guest_sign_in === null || sh?.allow_guest_sign_in === undefined ? <NotCollected /> : sh.allow_guest_sign_in ? "Yes" : "No"}</Row>
              <Row label="Anyone links">{sh?.anonymous_link_count ?? <NotCollected />}</Row>
              <Row label="Organisation links">{sh?.company_link_count ?? <NotCollected />}</Row>
            </dl>
          </ChartCard>

          <ChartCard
            title="Sharing activity (30 days, beta report)"
            size="section"
            subtitle="Sharing events in the last 30 days, not links that exist today. From a beta Microsoft report."
          >
            {data.sharing_activity.activity ? (
              <>
                {[data.sharing_activity.activity.anyone_link_events, data.sharing_activity.activity.organisation_link_events,
                  data.sharing_activity.activity.guest_link_events, data.sharing_activity.activity.member_link_events]
                  .every((n) => !n) && (
                  <p className="mb-2 text-sm text-slate-500 dark:text-slate-400">No sharing events were reported for this site in the last 30 days.</p>
                )}
                <dl>
                  <Row label="Anyone link shares">{data.sharing_activity.activity.anyone_link_events?.toLocaleString() ?? <NotCollected />}</Row>
                  <Row label="Organisation link shares">{data.sharing_activity.activity.organisation_link_events?.toLocaleString() ?? <NotCollected />}</Row>
                  <Row label="Guest shares (specific people)">{data.sharing_activity.activity.guest_link_events?.toLocaleString() ?? <NotCollected />}</Row>
                  <Row label="Member shares (specific people)">{data.sharing_activity.activity.member_link_events?.toLocaleString() ?? <NotCollected />}</Row>
                  <Row label="External sharing">{data.sharing_activity.activity.external_sharing === null ? <NotCollected /> : data.sharing_activity.activity.external_sharing ? "On" : "Off"}</Row>
                  <Row label="Sensitivity label">{data.sharing_activity.activity.sensitivity_label_id ?? "None reported"}</Row>
                  <Row label="Unmanaged device policy">{data.sharing_activity.activity.unmanaged_device_policy ?? <NotCollected />}</Row>
                  <Row label="Report">{data.sharing_activity.activity.period ?? "—"}, refreshed {fmtDate(data.sharing_activity.activity.report_date)}</Row>
                </dl>
              </>
            ) : (
              <p className="text-sm text-slate-500 dark:text-slate-400"><NotCollected /> The beta report has no row for this site, or SharePoint sharing activity (beta) hasn't been run or was skipped.</p>
            )}
            <div className="mt-2"><FreshnessLine freshness={data.sharing_activity.freshness} what="Sharing activity" /></div>
          </ChartCard>

          {data.onedrive && (
            <ChartCard title="OneDrive" size="section">
              <dl>
                <Row label="Owner">{data.onedrive.user_id ? <Link to={`/users/${encodeURIComponent(data.onedrive.user_id)}`} className="text-brand-700 hover:underline dark:text-brand-400">{data.onedrive.owner ?? data.onedrive.user_id}</Link> : data.onedrive.owner ?? "—"}</Row>
                <Row label="Files">{data.onedrive.files?.toLocaleString() ?? "—"}</Row>
                <Row label="Storage">{fmtBytes(data.onedrive.storage_used_bytes)} of {fmtBytes(data.onedrive.storage_allocated_bytes)}</Row>
              </dl>
            </ChartCard>
          )}

          <ChartCard
            title="Concerns"
            size="section"
            flush
            subtitle={sh?.collected ? undefined : "Site allows anyone links needs the optional SharePoint admin-list source, which is off or returned nothing, so it isn't checked."}
          >
            <DataTable columns={CONCERN_COLUMNS} rows={data.concerns} getRowKey={(c) => c.check_id} searchPlaceholder="Search concerns" emptyMessage="No concerns raised for this site." />
          </ChartCard>

          <ChartCard title="Lists" size="section" flush subtitle={`${data.lists.length.toLocaleString()} lists and libraries`}>
            <DataTable columns={LIST_COLUMNS} rows={data.lists} getRowKey={(l) => l.id} searchPlaceholder="Search lists" emptyMessage="No lists collected for this site." />
          </ChartCard>

          <ChartCard title="Media files" size="section" flush subtitle={`${data.media.count.toLocaleString()} files, ${fmtBytes(data.media.total_bytes)}. A sample of the largest, not every file.`}>
            <DataTable columns={MEDIA_COLUMNS} rows={data.media.items} getRowKey={(m) => `${m.name}:${m.size_bytes}:${m.web_url}`} searchPlaceholder="Search files" emptyMessage="No media files stored on this site." />
          </ChartCard>
        </>
      )}
    </div>
  );
}
