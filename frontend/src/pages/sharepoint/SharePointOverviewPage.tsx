import { Link } from "react-router-dom";
import ChartCard from "../../components/ChartCard";
import { Donut } from "../../components/Charts";
import EmptyState from "../../components/EmptyState";
import KpiCard from "../../components/KpiCard";
import { fmtBytes } from "../../lib/bytes";
import { FreshnessLine } from "../GroupsPage";
import type { GroupFreshness } from "../../api/groups";
import { API, BarTable, Loading, NotCollected, TableView, siteLink, useGet, type Histogram } from "./parts";

/** The Sites list filtered to a chart slice (issue #47). The overview counts sites only, so OneDrive is left out. */
const sitesWhere = (filter: Record<string, string>) =>
  `/sharepoint-sites?${new URLSearchParams({ kind: "site", ...filter })}`;

// SharePoint & OneDrive overview (issues #47, #165). API: /inventory/sharepoint/overview.

interface Overview {
  admin_list: { enabled: boolean; has_data: boolean };
  kpis: {
    sites: number; group_connected: number; storage_used_bytes: number; files: number; lists: number;
    hubs: number | null; onedrives: number; onedrive_storage_used_bytes: number; stale_sites: number;
    never_active_sites: number; zero_page_views: number; test_named: number; stale_days: number;
  };
  storage: {
    used_bytes: number; site_quota_sum_bytes: number | null; remaining_bytes: number | null; sites_without_quota: number; note: string;
    pool: { available: boolean; label: string; formula: string; reason: string | null; estimated_bytes: number | null;
      eligible_licences: number; addon_units: number };
  };
  charts: {
    templates: { label: string; count: number; value: string }[];
    activity: { label: string; count: number; slug: string }[];
    page_views: BandHistogram;
    file_counts: Histogram;
    storage_bands: BandHistogram;
    top_page_views: { name: string; id: string; value: number }[];
    storage_treemap: { name: string; id: string | null; value: number }[];
    created_per_month: { month: string; count: number }[];
    sharing: { label: string; count: number }[] | null;
    /** Sharing EVENTS in the last 30 days from the beta site usage report, not links that exist today. */
    sharing_activity: {
      available: boolean; all_zero: boolean; reported_sites: number; sites_with_activity: number; note: string;
      types: { slug: string; label: string; sites: number; events: number }[]; freshness: GroupFreshness;
    };
  };
  freshness: GroupFreshness;
}

type BandHistogram = Omit<Histogram, "bins"> & { bins: { label: string; count: number; slug: string }[]; not_reported_slug: string };

const hist = (h: Histogram) => [
  ...h.bins.map((b) => ({ label: b.label, value: b.count })),
  ...(h.not_reported > 0 ? [{ label: "Not reported", value: h.not_reported }] : []),
];

/** A histogram whose bins open the Sites list filtered to that band. */
const bandRows = (h: BandHistogram, param: string) => [
  ...h.bins.map((b) => ({ label: b.label, value: b.count, to: sitesWhere({ [param]: b.slug }) })),
  ...(h.not_reported > 0
    ? [{ label: "Not reported", value: h.not_reported, to: sitesWhere({ [param]: h.not_reported_slug }) }]
    : []),
];

type SharingActivity = Overview["charts"]["sharing_activity"];

/** Sharing events by link type; each row drills to the Sites list filtered to it. Empty and all-zero data say so. */
function SharingActivityChart({ sa }: { sa: SharingActivity }) {
  return (
    <ChartCard
      title="Sharing activity by link type"
      subtitle="Sharing activity, last 30 days: sites with sharing events"
      info="Sharing events in the last 30 days (how many times items were shared with each kind of link), not links that exist today. From a beta Microsoft report. Select a link type to open the sites."
    >
      {sa.available && !sa.all_zero ? (
        <>
          <BarTable
            rows={sa.types.map((t) => ({ label: t.label, value: t.sites, to: sitesWhere({ sharing_activity: t.slug }) }))}
            valueLabel="Sites"
            footnote={`${sa.types.map((t) => `${t.label.replace(" links", "")}: ${t.events.toLocaleString()} events`).join(" · ")}. ${sa.reported_sites.toLocaleString()} sites in the report.`}
          />
          <p className="mt-2 text-xs text-slate-400 dark:text-slate-500">{sa.note}</p>
        </>
      ) : sa.available ? (
        <p className="text-sm text-slate-500 dark:text-slate-400">
          The beta report covers {sa.reported_sites.toLocaleString()} sites and shows no sharing events in the last 30 days, so there is nothing to chart.
        </p>
      ) : (
        <p className="text-sm text-slate-500 dark:text-slate-400">
          <NotCollected /> Sharing activity comes from a beta Microsoft report. Run <strong>SharePoint sharing activity (beta)</strong> on the Collectors page; if it was skipped, the run explains why.
        </p>
      )}
    </ChartCard>
  );
}

export default function SharePointOverviewPage() {
  const { data, error } = useGet<Overview>(`${API}/overview`);
  const k = data?.kpis;
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold">SharePoint &amp; OneDrive</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          The state of SharePoint sites and OneDrive in one place. OneDrive personal sites are not counted as sites. Open the{" "}
          <Link to="/sharepoint-sites" className="font-medium text-brand-700 hover:underline dark:text-brand-400">site list</Link>,{" "}
          <Link to="/sharepoint-storage" className="font-medium text-brand-700 hover:underline dark:text-brand-400">storage</Link>,{" "}
          <Link to="/teams-storage" className="font-medium text-brand-700 hover:underline dark:text-brand-400">team and channel storage</Link>
          {data?.admin_list.has_data && (
            <>
              {" "}or the{" "}
              <Link to="/sharepoint-hubs" className="font-medium text-brand-700 hover:underline dark:text-brand-400">hub explorer</Link>
            </>
          )}
          .
        </p>
        {data && <div className="mt-2"><FreshnessLine freshness={data.freshness} what="Sites" /></div>}
      </div>
      <Loading error={error} ready={!!data} />
      {data && k && (k.sites === 0 ? (
        <EmptyState title="No SharePoint sites collected yet">
          Run <strong>SharePoint sites</strong> on the Collectors page. Usage, page views and storage come from the site usage report,
          which can lag by a couple of days.
        </EmptyState>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">
            <KpiCard label="Sites" value={k.sites.toLocaleString()} info="SharePoint sites, leaving out OneDrive personal sites." />
            <KpiCard label="Group-connected" value={k.group_connected.toLocaleString()} info="Sites that belong to a Microsoft 365 group or team." />
            <KpiCard label="Storage used" value={fmtBytes(k.storage_used_bytes)} info="From the site usage report, summed over every site with a report row." />
            <KpiCard label="Files" value={k.files.toLocaleString()} info="Files across sites, from the site usage report." />
            <KpiCard label="Lists" value={k.lists.toLocaleString()} info="Visible lists and libraries on the sites." />
            <KpiCard
              label="Hubs"
              value={k.hubs === null ? "Not collected" : k.hubs.toLocaleString()}
              hint={k.hubs === null ? "Needs the SharePoint admin-list source" : undefined}
              info="Hub sites. Microsoft Graph doesn't return them; they come from the optional SharePoint admin-list source."
            />
            <KpiCard label="OneDrives" value={k.onedrives.toLocaleString()} />
            <KpiCard label="OneDrive storage" value={fmtBytes(k.onedrive_storage_used_bytes)} />
            <KpiCard label="Stale sites" value={k.stale_sites.toLocaleString()} hint={`${k.never_active_sites.toLocaleString()} never active`} footer={<Link to={sitesWhere({ activity: "stale" })} className="text-xs text-brand-700 hover:underline dark:text-brand-400">Open these sites</Link>} info={`Stale: last activity ${k.stale_days} days ago or longer (change it in Settings, Concern thresholds). Never active is counted separately.`} />
            <KpiCard label="Sites with no page views" value={k.zero_page_views.toLocaleString()} info="Sites the usage report lists with 0 page views. Sites with no report row are not counted." />
            <KpiCard label="Sites named “test”" value={k.test_named.toLocaleString()} footer={<Link to={sitesWhere({ test_named: "yes" })} className="text-xs text-brand-700 hover:underline dark:text-brand-400">Open these sites</Link>} info="The title has the whole word “test”, in any case (“Contest” doesn't match)." />
            <KpiCard
              label="Estimated storage pool"
              value={data.storage.pool.estimated_bytes === null ? "Not collected" : fmtBytes(data.storage.pool.estimated_bytes)}
              hint={data.storage.pool.estimated_bytes === null ? data.storage.pool.reason ?? undefined : `${data.storage.pool.label} · ${fmtBytes(k.storage_used_bytes)} used`}
              info={`${data.storage.pool.formula}. The real pool is only shown in the SharePoint admin centre, so this is an estimate: ${data.storage.pool.eligible_licences.toLocaleString()} eligible licences and ${data.storage.pool.addon_units.toLocaleString()} Extra File Storage units were counted.`}
            />
            <KpiCard
              label="Sum of site quotas"
              value={data.storage.site_quota_sum_bytes === null ? "—" : fmtBytes(data.storage.site_quota_sum_bytes)}
              hint={data.storage.remaining_bytes === null ? undefined : `${fmtBytes(data.storage.remaining_bytes)} quota minus used`}
              info={data.storage.note}
            />
          </div>

          <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
            <ChartCard title="Site activity" info="Active: some activity in the last 180 days. Stale: older. Never active: in the usage report with no activity date. Unknown: no usage report row.">
              <Donut slices={data.charts.activity.map((a) => ({ name: a.label, value: a.count, to: sitesWhere({ activity: a.slug }) }))} centre={k.sites.toLocaleString()} centreLabel="sites" />
              <TableView rows={data.charts.activity.map((a) => ({ label: a.label, value: a.count, to: sitesWhere({ activity: a.slug }) }))} valueLabel="Sites" />
            </ChartCard>
            <ChartCard title="Site templates">
              <BarTable rows={data.charts.templates.map((t) => ({ label: t.label, value: t.count, to: sitesWhere({ template: t.value }) }))} valueLabel="Sites" />
            </ChartCard>
            <ChartCard title="Page views" subtitle="Sites by number of page views">
              <BarTable rows={bandRows(data.charts.page_views, "page_views")} valueLabel="Sites" />
            </ChartCard>
            <ChartCard title="File counts" subtitle="Sites by number of files">
              <BarTable rows={hist(data.charts.file_counts)} valueLabel="Sites" />
            </ChartCard>
            <ChartCard title="Storage used" subtitle="Sites by storage used">
              <BarTable rows={bandRows(data.charts.storage_bands, "storage")} valueLabel="Sites" />
            </ChartCard>
            <ChartCard title="Top 10 sites by page views">
              <BarTable
                rows={data.charts.top_page_views.map((t) => ({ label: t.name, value: t.value, to: siteLink(t.id) }))}
                valueLabel="Page views"
                empty="No site has page views in the report period."
              />
            </ChartCard>
            <ChartCard title="Sites created per month">
              <BarTable rows={data.charts.created_per_month.map((m) => ({ label: m.month, value: m.count }))} valueLabel="Sites" />
            </ChartCard>
            <ChartCard title="Storage by site" subtitle="The 50 largest sites; the rest are grouped" className="lg:col-span-2">
              <BarTable
                rows={data.charts.storage_treemap.map((t) => ({ label: t.name, value: t.value, to: t.id ? siteLink(t.id) : undefined }))}
                valueLabel="Used"
                format={fmtBytes}
              />
            </ChartCard>
            <SharingActivityChart sa={data.charts.sharing_activity} />
            <ChartCard title="External sharing capability" info="Each site's sharing setting. Microsoft Graph doesn't return it; it comes from the optional SharePoint admin-list source.">
              {data.charts.sharing ? (
                <>
                  <Donut slices={data.charts.sharing.map((s) => ({ name: s.label, value: s.count }))} />
                  <TableView rows={data.charts.sharing.map((s) => ({ label: s.label, value: s.count }))} valueLabel="Sites" />
                </>
              ) : (
                <p className="text-sm text-slate-500 dark:text-slate-400">
                  <NotCollected /> The optional SharePoint admin-list source is {data.admin_list.enabled ? "on, but its last run returned no values" : "off"}.
                </p>
              )}
            </ChartCard>
          </div>
        </>
      ))}
    </div>
  );
}
