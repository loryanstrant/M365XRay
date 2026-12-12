import { useState } from "react";
import type { ListsResponse, SiteListRow } from "../api/sharepoint";
import ChartCard from "../components/ChartCard";
import ConcernFilterBanner, { useConcernParam } from "../components/ConcernFilterBanner";
import CollectorNoData from "../components/CollectorNoData";
import KpiCard from "../components/KpiCard";
import ServerList, { type ServerColumn } from "../components/ServerList";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { fmtDate } from "../lib/format";
import { FreshnessLine, LastRunWarning } from "./GroupsPage";
import { BarTable, SiteLink } from "./sharepoint/parts";

// SharePoint lists (issue #43). API: /inventory/sharepoint/lists. Server-paged.

/** An item count; a capped list (counting stopped at 100,000) shows "100,000+". */
export function ItemCount({ list }: { list: SiteListRow }) {
  if (list.item_count === null) {
    return (
      <span className="text-slate-400 dark:text-slate-500" title={list.not_counted_reason ?? "Not counted yet."}>
        Not counted
        {list.not_counted_reason && <span className="sr-only">: {list.not_counted_reason}</span>}
      </span>
    );
  }
  return (
    <span className={`whitespace-nowrap tabular-nums ${list.item_count_capped ? "text-amber-700 dark:text-amber-400" : ""}`}>
      {list.item_count_capped && <span aria-hidden>▲ </span>}
      {list.item_count.toLocaleString()}
      {list.item_count_capped ? "+" : ""}
      {list.item_count_capped && <span className="sr-only"> (counting stopped here)</span>}
    </span>
  );
}

const COLUMNS: ServerColumn<SiteListRow>[] = [
  {
    key: "name",
    header: "List",
    sort: "name",
    render: (l) => (
      <>
        <span className="font-medium">{l.name ?? "(No name)"}</span>
        {l.description && <div className="max-w-xs truncate text-xs text-slate-400 dark:text-slate-500">{l.description}</div>}
      </>
    ),
  },
  {
    key: "site",
    header: "Site",
    sort: "site",
    render: (l) => (
      <>
        <SiteLink id={l.site_id} name={l.site_name ?? l.site_web_url ?? "Site"} />
        {l.site_web_url && (
          <a href={l.site_web_url} target="_blank" rel="noreferrer" className="ml-2 text-xs text-slate-400 hover:underline dark:text-slate-500">
            Open site ↗
          </a>
        )}
      </>
    ),
  },
  { key: "template", header: "Type", sort: "template", render: (l) => l.template ?? "—" },
  { key: "items", header: "Items", sort: "items", firstDir: "desc", render: (l) => <ItemCount list={l} /> },
  { key: "last_item", header: "Newest item changed", sort: "last_item", firstDir: "desc", render: (l) => fmtDate(l.last_item_modified_at) },
  { key: "modified", header: "List modified", sort: "modified", firstDir: "desc", render: (l) => fmtDate(l.last_modified_at) },
  { key: "created", header: "Created", sort: "created", firstDir: "desc", render: (l) => fmtDate(l.created_at) },
];

export default function SharePointListsPage() {
  const { demoLoaded } = useDemoStatus();
  const concern = useConcernParam();
  const [data, setData] = useState<ListsResponse | null>(null);
  const summary = data?.summary;
  const noLists = !!data && !!summary && summary.lists === 0 && !concern;

  return (
    <div className="mx-auto max-w-[1600px] space-y-6">
      <div>
        <h1 className="text-2xl font-bold">SharePoint lists</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          The visible lists and libraries of every site (not OneDrive). Generic lists show how many items they hold and when the
          newest item changed; counting stops at 100,000, shown as "100,000+". Libraries and classic list types (events, tasks,
          announcements, discussions) are listed but not counted.
        </p>
        <div className="mt-2">
          <FreshnessLine freshness={data?.freshness} what="Lists" />
        </div>
      </div>

      <ConcernFilterBanner />
      {!noLists && <LastRunWarning freshness={data?.freshness} what="SharePoint lists" />}

      <CollectorNoData
        collectorId="sharepoint.lists"
        collectorTitle="SharePoint lists"
        freshness={data?.freshness}
        empty={noLists}
        what="SharePoint lists"
      />

      {summary && (
        <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
          <KpiCard label="Lists" value={summary.lists.toLocaleString()} info="Visible lists and libraries. Hidden and system lists are left out." />
          <KpiCard label="Sites with lists" value={summary.sites.toLocaleString()} />
          <KpiCard label="Counted" value={summary.counted.toLocaleString()} info="Generic lists whose items have been counted. Libraries and classic list types aren't counted." />
          <KpiCard
            label="Large lists"
            value={summary.large.toLocaleString()}
            hint={summary.large > 0 ? "▲ 100,000 items or more" : undefined}
            info="Lists with 100,000 items or more. Counting stops at 100,000."
          />
        </div>
      )}

      {data && summary && summary.lists > 0 && (
        <ChartCard
          title="Items per list"
          subtitle="Lists by number of items, for the lists of the chosen type"
          info="A list whose counting stopped at 100,000 is in the last band. Lists whose items haven't been counted are shown separately."
        >
          <BarTable
            rows={[
              ...data.histogram.bins.map((b) => ({ label: b.label, value: b.count })),
              ...(data.histogram.not_counted > 0 ? [{ label: "Not counted", value: data.histogram.not_counted }] : []),
            ]}
            valueLabel="Lists"
          />
        </ChartCard>
      )}

      <ChartCard title="Lists" size="section" flush subtitle={summary ? `${summary.lists.toLocaleString()} lists` : undefined}>
        <ServerList<SiteListRow>
          endpoint="/inventory/sharepoint/lists"
          concern={concern}
          columns={COLUMNS}
          rowKey={(l) => `${l.site_id}|${l.id}`}
          defaultSort="name"
          searchPlaceholder="List, description or site"
          emptyMessage="No lists collected yet."
          refreshKey={demoLoaded}
          filters={[
            { key: "template", label: "Type", options: (data?.templates ?? []).map((t) => [t, t] as [string, string]) },
            { key: "large", label: "Size", options: [["yes", "100,000 items or more"], ["no", "Under 100,000"]] },
            { key: "group", label: "Group or team", options: [["yes", "Group- or team-connected site"], ["no", "Not group-connected"]] },
            // The hub filter needs the optional admin-list source, so it is hidden while that has no data.
            ...(data?.admin_list.has_data
              ? [{ key: "hub", label: "Hub", options: [["yes", "Site in a hub"], ["no", "Site not in a hub"]] as [string, string][] }]
              : []),
          ]}
          onData={(d) => setData(d as unknown as ListsResponse)}
        />
      </ChartCard>
    </div>
  );
}
