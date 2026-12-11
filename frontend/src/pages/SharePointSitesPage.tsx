import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import type { SiteRow, SitesResponse } from "../api/sharepoint";
import ChartCard from "../components/ChartCard";
import CollectorNoData from "../components/CollectorNoData";
import ConcernFilterBanner, { useConcernParam } from "../components/ConcernFilterBanner";
import KpiCard from "../components/KpiCard";
import ServerList, { type ServerColumn } from "../components/ServerList";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { fmtDate } from "../lib/format";
import { FreshnessLine, LastRunWarning } from "./GroupsPage";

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

const COLUMNS: ServerColumn<SiteRow>[] = [
  {
    key: "name",
    header: "Site",
    sort: "name",
    render: (s) => (
      <>
        <Link to={`/sharepoint-sites/${encodeURIComponent(s.id)}`} className="font-medium text-brand-700 hover:underline dark:text-brand-400">
          {s.name ?? "(No name)"}
        </Link>
        <div className="max-w-xs truncate text-xs text-slate-400 dark:text-slate-500" title={s.web_url ?? undefined}>
          {s.is_personal_site ? "OneDrive · " : ""}
          {s.web_url ?? "—"}
        </div>
      </>
    ),
  },
  {
    key: "owner",
    header: "Owner",
    sort: "owner",
    render: (s) => (s.owner_display_name ? <span title={s.owner_principal_name ?? undefined}>{s.owner_display_name}</span> : "—"),
  },
  {
    key: "group",
    header: "Group",
    render: (s) =>
      s.group_id ? (
        <Link to={`/groups/${encodeURIComponent(s.group_id)}`} className="text-brand-700 hover:underline dark:text-brand-400">
          Open group
        </Link>
      ) : (
        "—"
      ),
  },
  { key: "storage", header: "Storage used", sort: "storage", firstDir: "desc", render: (s) => fmtBytes(s.usage?.storage_used_bytes) },
  { key: "files", header: "Files", sort: "files", firstDir: "desc", render: (s) => s.usage?.file_count?.toLocaleString() ?? "—" },
  { key: "views", header: "Page views", sort: "page_views", firstDir: "desc", render: (s) => s.usage?.page_view_count?.toLocaleString() ?? "—" },
  { key: "activity", header: "Last activity", sort: "last_activity", firstDir: "desc", render: (s) => fmtDate(s.usage?.last_activity_date) },
  { key: "lists", header: "Lists", sort: "lists", firstDir: "desc", render: (s) => s.list_count?.toLocaleString() ?? "—" },
  { key: "created", header: "Created", sort: "created", firstDir: "desc", render: (s) => fmtDate(s.created_at) },
  { key: "hub", header: "Hub · sharing · label", render: () => NOT_COLLECTED },
];

/** The drop-down filters kept in the URL, so the overview's chart slices (and any link) open the list filtered. */
const URL_FILTERS = ["kind", "group", "archived", "activity", "template", "test_named", "page_views", "storage"] as const;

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

      <ChartCard title="Sites" size="section" flush subtitle={summary ? `${summary.sites.toLocaleString()} sites` : undefined}>
        <ServerList<SiteRow>
          endpoint="/inventory/sharepoint/sites"
          columns={COLUMNS}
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
          ]}
          onData={(d) => setData(d as unknown as SitesResponse)}
        />
        <p className="px-5 pb-4 pt-4 text-xs text-slate-400 dark:text-slate-500">
          Hub site, sharing capability and sensitivity label aren't available from Microsoft Graph (they need the SharePoint admin
          API with certificate sign-in), so they show as "Not collected". Storage, files and page views come from the usage report,
          which can lag by a couple of days.
        </p>
      </ChartCard>
    </div>
  );
}
