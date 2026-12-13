import { useMemo, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import type { SiteRow, SitesResponse } from "../api/sharepoint";
import AskAboutButton from "../components/AskAboutButton";
import ChartCard from "../components/ChartCard";
import CollectorNoData from "../components/CollectorNoData";
import ConcernFilterBanner, { useConcernParam } from "../components/ConcernFilterBanner";
import InventoryPreview, { PreviewLayout } from "../components/InventoryPreview";
import KpiCard from "../components/KpiCard";
import ServerList, { type ServerColumn } from "../components/ServerList";
import { PreviewField, useSiteAppPreview } from "../components/SiteAppPreview";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { fmtDate } from "../lib/format";
import { FreshnessLine, LastRunWarning } from "./GroupsPage";
import { siteLink, StateMark } from "./sharepoint/parts";

// SharePoint sites (issue #42). API: /inventory/sharepoint/sites. Server-paged.

export function fmtBytes(n: number | null | undefined): string {
  if (n === null || n === undefined) return "—";
  const units = ["B", "KB", "MB", "GB", "TB", "PB"];
  let v = n;
  let i = 0;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i += 1;
  }
  return `${v >= 10 || i === 0 ? Math.round(v) : v.toFixed(1)} ${units[i]}`;
}

const NOT_COLLECTED = (
  <span className="text-slate-400 dark:text-slate-500" title="Not available from Microsoft Graph">
    Not collected
  </span>
);

/** The columns; hub, sharing, guest sign-in and creator are real values only when the optional admin-list source has data. */
function siteColumns(adminList: boolean, sharingActivity: boolean): ServerColumn<SiteRow>[] {
  const optional = (render: (s: SiteRow) => ReactNode) => (s: SiteRow) => (adminList ? render(s) : NOT_COLLECTED);
  return [
    {
      key: "name",
      header: "Site",
      sort: "name",
      render: (s) => (
        <>
          <Link to={siteLink(s.id)} className="font-medium text-brand-700 hover:underline dark:text-brand-400">
            {s.name ?? "(No name)"}
          </Link>
          <div className="max-w-xs truncate text-xs text-slate-400 dark:text-slate-500" title={s.web_url ?? undefined}>
            {s.is_personal_site ? "OneDrive · " : ""}
            {s.web_url ?? "—"}
          </div>
        </>
      ),
    },
    { key: "template", header: "Template", sort: "template", render: (s) => s.usage?.root_web_template ?? "—" },
    {
      key: "owner",
      header: "Owner",
      sort: "owner",
      render: (s) => (s.owner_display_name ? <span title={s.owner_principal_name ?? undefined}>{s.owner_display_name}</span> : "—"),
    },
    {
      key: "group",
      header: "Group or team",
      render: (s) =>
        s.group_id ? (
          <Link to={`/groups/${encodeURIComponent(s.group_id)}`} className="text-brand-700 hover:underline dark:text-brand-400">
            Open group
          </Link>
        ) : (
          "—"
        ),
    },
    { key: "created", header: "Created", sort: "created", firstDir: "desc", render: (s) => fmtDate(s.created_at) },
    { key: "activity", header: "Last activity", sort: "last_activity", firstDir: "desc", render: (s) => fmtDate(s.usage?.last_activity_date) },
    { key: "days", header: "Days since", sort: "last_activity", firstDir: "asc", render: (s) => s.days_since_activity?.toLocaleString() ?? "—" },
    { key: "state", header: "Activity state", render: (s) => <StateMark state={s.activity_state} /> },
    { key: "views", header: "Page views", sort: "page_views", firstDir: "desc", render: (s) => s.usage?.page_view_count?.toLocaleString() ?? "—" },
    { key: "files", header: "Files", sort: "files", firstDir: "desc", render: (s) => s.usage?.file_count?.toLocaleString() ?? "—" },
    { key: "active_files", header: "Active files", sort: "active_files", firstDir: "desc", render: (s) => s.usage?.active_file_count?.toLocaleString() ?? "—" },
    { key: "storage", header: "Storage used", sort: "storage", firstDir: "desc", render: (s) => fmtBytes(s.usage?.storage_used_bytes) },
    { key: "quota", header: "Quota", sort: "quota", firstDir: "desc", render: (s) => fmtBytes(s.usage?.storage_allocated_bytes) },
    { key: "lists", header: "Lists", sort: "lists", firstDir: "desc", render: (s) => s.list_count?.toLocaleString() ?? "—" },
    { key: "hub", header: "Hub", sort: "hub", render: optional((s) => s.hub_name ?? (s.hub_site_id ? "Hub" : "—")) },
    { key: "sharing", header: "Sharing", sort: "sharing", render: optional((s) => s.sharing_capability ?? "—") },
    {
      key: "guest",
      header: "Guest sign-in",
      render: optional((s) => (s.allow_guest_sign_in === null ? "—" : s.allow_guest_sign_in ? "Allowed" : "Not allowed")),
    },
    { key: "creator", header: "Creator", render: optional((s) => s.created_by ?? "—") },
    // Sharing EVENTS in the last 30 days (beta report), not links that exist today.
    ...(sharingActivity
      ? ([
          ["anyone_events", "Anyone shares", "anyone_link_events"],
          ["organisation_events", "Organisation shares", "organisation_link_events"],
          ["guest_events", "Guest shares", "guest_link_events"],
          ["member_events", "Member shares", "member_link_events"],
        ] as const).map(
          ([key, header, field]): ServerColumn<SiteRow> => ({
            key, header, sort: key, firstDir: "desc",
            render: (s) => s.sharing_activity?.[field]?.toLocaleString() ?? "—",
          }),
        )
      : []),
  ];
}

/** The drop-down filters kept in the URL, so the overview's chart slices (and any link) open the list filtered. */
const URL_FILTERS = [
  "kind", "group", "archived", "activity", "template", "test_named", "page_views", "storage",
  "created", "hub", "sharing", "guest", "sharing_activity",
] as const;

const SHARING_ACTIVITY_OPTIONS: [string, string][] = [
  ["any", "Any sharing"], ["anyone", "Anyone-link sharing"], ["organisation", "Organisation-link sharing"],
  ["guest", "Specific people: guests"], ["member", "Specific people: members"],
];

const CREATED_BANDS: [string, string][] = [
  ["30d", "Last 30 days"], ["90d", "Last 90 days"], ["1y", "Last year"], ["older", "Over a year ago"],
];

const PAGE_VIEW_BANDS: [string, string][] = [
  ["0", "0"], ["1-10", "1 to 10"], ["11-100", "11 to 100"], ["101-1000", "101 to 1,000"],
  ["1001-5000", "1,001 to 5,000"], ["5001+", "Over 5,000"], ["not-reported", "Not reported"],
];
const STORAGE_BANDS: [string, string][] = [
  ["0gb-1gb", "Under 1 GB"], ["1gb-10gb", "1 to 10 GB"], ["10gb-100gb", "10 to 100 GB"],
  ["100gb-1024gb", "100 GB to 1 TB"], ["1024gb+", "1 TB or more"], ["not-reported", "Not reported"],
];

export default function SharePointSitesPage() {
  const { demoLoaded } = useDemoStatus();
  const concern = useConcernParam();
  const [params, setParams] = useSearchParams();
  const paramKey = URL_FILTERS.map((k) => params.get(k) ?? "").join("|");
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const external = useMemo(() => Object.fromEntries(URL_FILTERS.flatMap((k) => (params.get(k) ? [[k, params.get(k)!]] : []))), [paramKey]);
  const syncUrl = (values: Record<string, string>) => {
    const next = new URLSearchParams(params);
    let changed = false;
    for (const k of URL_FILTERS) {
      const v = values[k] ?? "";
      if ((next.get(k) ?? "") !== v) {
        changed = true;
        if (v) next.set(k, v);
        else next.delete(k);
      }
    }
    if (changed) setParams(next, { replace: true });
  };
  const [data, setData] = useState<SitesResponse | null>(null);
  const summary = data?.summary;
  const ts = data?.tenant_settings;
  const noSites = !!data && !!summary && summary.sites === 0;
  const adminList = !!data?.admin_list.has_data;
  const sharingActivity = !!data?.sharing_activity?.available;
  const siteName = (s: SiteRow) => s.name || s.web_url || s.id;
  const preview = useSiteAppPreview("site-preview", demoLoaded, siteName);
  const site = preview.selected;
  if (demoLoaded === null) return <p role="status" className="muted text-sm">Loading sites…</p>;

  return (
    <div className="mx-auto max-w-[1600px] space-y-6">
      <div>
        <h1 className="text-2xl font-bold">SharePoint sites</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Every SharePoint site, including OneDrive personal sites, with its owner, storage, files and page views over the last 30
          days (from the Microsoft 365 usage report) and the group behind it.
        </p>
        <div className="mt-2">
          <FreshnessLine freshness={data?.freshness} what="Sites" />
        </div>
      </div>

      <ConcernFilterBanner />
      {!noSites && <LastRunWarning freshness={data?.freshness} what="SharePoint sites" />}

      <CollectorNoData
        collectorId="sharepoint.sites"
        collectorTitle="SharePoint sites"
        freshness={data?.freshness}
        empty={noSites}
        what="SharePoint sites"
      />

      {summary && (
        <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-5">
          <KpiCard label="Sites" value={summary.sites.toLocaleString()} hint={`${summary.personal.toLocaleString()} OneDrive`} info="Every site Microsoft Graph lists, including OneDrive personal sites." />
          <KpiCard label="Group-connected" value={summary.group_connected.toLocaleString()} info="Sites that belong to a Microsoft 365 group or team." />
          <KpiCard label="Storage used" value={fmtBytes(summary.storage_used_bytes)} info="From the site usage report, summed over the sites shown." />
          <KpiCard label="Lists" value={summary.lists.toLocaleString()} info="Visible lists and libraries, from the SharePoint lists collector." />
          <KpiCard
            label="Tenant sharing setting"
            value={ts?.status === "collected" ? ts.sharingCapability ?? "Collected" : "Not collected"}
            info={ts?.reason ?? "Needs the optional SharePointTenantSettings.Read.All permission."}
          />
        </div>
      )}

      <PreviewLayout preview={site && (
        <InventoryPreview
          key={site.id}
          {...preview.panelProps}
          title="Site preview"
          selection={siteName(site)}
          detailPath={siteLink(site.id)}
          detailLabel="Open full site details"
          footer={<AskAboutButton type="site" id={site.id} />}
        >
          <div>
            <h3 className="text-xl font-bold">{siteName(site)}</h3>
            <p className="muted mt-1">{site.is_personal_site ? "OneDrive personal site" : "SharePoint site"}</p>
            {site.name && site.web_url && <p className="muted mt-1 text-xs">{site.web_url}</p>}
          </div>
          <section className="space-y-1 rounded-lg bg-slate-50 p-4 dark:bg-slate-900/50">
            <h4 className="font-semibold">Owner</h4>
            <p>{site.owner_display_name || site.owner_principal_name || "Not reported"}</p>
            {site.group_id && (
              <Link className="inline-block text-brand-700 hover:underline dark:text-brand-300" to={`/groups/${encodeURIComponent(site.group_id)}`}>
                Open group
              </Link>
            )}
          </section>
          <dl>
            <PreviewField label="Activity"><StateMark state={site.activity_state} /></PreviewField>
            <PreviewField label="Last activity">{fmtDate(site.usage?.last_activity_date)}</PreviewField>
            <PreviewField label="Page views (30 days)">{site.usage?.page_view_count?.toLocaleString() ?? "—"}</PreviewField>
            <PreviewField label="Files">{site.usage?.file_count?.toLocaleString() ?? "—"}</PreviewField>
            <PreviewField label="Storage used">{fmtBytes(site.usage?.storage_used_bytes)}</PreviewField>
            <PreviewField label="Quota">{fmtBytes(site.usage?.storage_allocated_bytes)}</PreviewField>
            <PreviewField label="Sharing">{adminList ? site.sharing_capability ?? "—" : "Not collected"}</PreviewField>
          </dl>
        </InventoryPreview>
      )}>
      <div {...preview.listProps}>
      <ChartCard title="Sites" size="section" flush subtitle={summary ? `${summary.sites.toLocaleString()} sites` : undefined}>
        <ServerList<SiteRow>
          endpoint="/inventory/sharepoint/sites"
          columns={[preview.column, ...siteColumns(adminList, sharingActivity)]}
          rowKey={(s) => s.id}
          defaultSort="name"
          searchPlaceholder="Site, URL or owner"
          emptyMessage="No sites collected yet."
          refreshKey={demoLoaded}
          concern={concern}
          external={external}
          onValuesChange={syncUrl}
          filters={[
            { key: "kind", label: "Kind", options: [["site", "Sites"], ["personal", "OneDrive personal"]] },
            { key: "group", label: "Group", options: [["yes", "Group-connected"], ["no", "Not group-connected"]] },
            { key: "archived", label: "Archived", options: [["yes", "Archived"], ["no", "Not archived"]] },
            { key: "activity", label: "Activity", options: [["active", "Active"], ["stale", "Stale"], ["never-active", "Never active"], ["unknown", "Unknown"]] },
            {
              key: "template",
              label: "Template",
              options: [["none", "No template recorded"], ...(data?.facets?.templates ?? []).map((t) => [t, t] as [string, string])],
            },
            { key: "test_named", label: "Named “test”", options: [["yes", "Test-named"], ["no", "Not test-named"]] },
            { key: "page_views", label: "Page views", options: PAGE_VIEW_BANDS },
            { key: "storage", label: "Storage used", options: STORAGE_BANDS },
            { key: "created", label: "Created", options: CREATED_BANDS },
            // Beta report: only once it has collected rows.
            ...(sharingActivity
              ? [{ key: "sharing_activity", label: "Sharing activity, last 30 days", options: SHARING_ACTIVITY_OPTIONS }]
              : []),
            // Hub, sharing and guest filters need the optional admin-list source: hidden while it has no data.
            ...(adminList
              ? [
                  { key: "hub", label: "Hub", options: [["yes", "In a hub"], ["no", "Not in a hub"]] as [string, string][] },
                  {
                    key: "sharing",
                    label: "Sharing capability",
                    options: [["none", "Not set"] as [string, string], ...(data?.facets?.sharing ?? []).map((t) => [t, t] as [string, string])],
                  },
                  { key: "guest", label: "Guest sign-in", options: [["yes", "Allowed"], ["no", "Not allowed"]] as [string, string][] },
                ]
              : []),
          ]}
          onData={(d) => {
            preview.clear();
            setData(d as unknown as SitesResponse);
          }}
        />
        <p className="px-5 pb-4 pt-4 text-xs text-slate-400 dark:text-slate-500">
          {adminList
            ? "Hub, sharing capability, guest sign-in and creator come from the optional SharePoint admin-list source. "
            : "Hub, sharing capability, guest sign-in and creator aren't available from Microsoft Graph; they show once the SharePoint admin list has been collected, until then as \"Not collected\". "}
          {sharingActivity
            ? "The four sharing columns count sharing events in the last 30 days (how many times items were shared with an Anyone, organisation, guest or member link), not links that exist today. They come from a beta Microsoft report. "
            : "Sharing activity (events in the last 30 days, from a beta Microsoft report) isn't collected yet: run SharePoint sharing activity (beta) on the Collectors page, or it was skipped with a reason shown there. "}
          Storage, files and page views come from the usage report, which can lag by a couple of days. Activity state is Active
          (some activity in the last 180 days), Stale or Never active (in the report with no activity date).
        </p>
      </ChartCard>
      </div>
      </PreviewLayout>
    </div>
  );
}
