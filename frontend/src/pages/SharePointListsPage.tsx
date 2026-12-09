import { useState } from "react";
import { Link } from "react-router-dom";
import type { ListsResponse, SiteListRow } from "../api/sharepoint";
import ChartCard from "../components/ChartCard";
import ConcernFilterBanner, { useConcernParam } from "../components/ConcernFilterBanner";
import EmptyState from "../components/EmptyState";
import KpiCard from "../components/KpiCard";
import ServerList, { type ServerColumn } from "../components/ServerList";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { fmtDate } from "../lib/format";
import { FreshnessLine, LastRunWarning } from "./GroupsPage";

// SharePoint lists (issue #43). API: /inventory/sharepoint/lists. Server-paged.

/** An item count; a capped list (counting stopped at 100,000) shows "100,000+". */
export function ItemCount({ list }: { list: SiteListRow }) {
  if (list.item_count === null) return <span className="text-slate-400 dark:text-slate-500">Not counted</span>;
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
    render: (l) => (l.site_web_url ? <a href={l.site_web_url} target="_blank" rel="noreferrer" className="text-brand-700 hover:underline dark:text-brand-400">{l.site_name ?? l.site_web_url}</a> : l.site_name ?? "—"),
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

  return (
    <div className="mx-auto max-w-[1600px] space-y-6">
      <div>
        <h1 className="text-2xl font-bold">SharePoint lists</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          The visible lists and libraries of every site (not OneDrive), with how many items each holds and when the newest item
          changed. Counting stops at 100,000, shown as "100,000+".
        </p>
        <div className="mt-2">
          <FreshnessLine freshness={data?.freshness} what="Lists" />
        </div>
      </div>

      <ConcernFilterBanner />
      <LastRunWarning freshness={data?.freshness} what="SharePoint lists" />

      {data && summary && summary.lists === 0 && !concern && !data.freshness.last_run_status && (
        <EmptyState title="No SharePoint lists collected yet">
          This page fills in once the SharePoint sites and lists collectors have run. An administrator can run them from{" "}
          <Link to="/run-history" className="font-semibold underline">
            Run history
          </Link>
          .
        </EmptyState>
      )}

      {summary && (
        <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
          <KpiCard label="Lists" value={summary.lists.toLocaleString()} info="Visible lists and libraries. Hidden and system lists are left out." />
          <KpiCard label="Sites with lists" value={summary.sites.toLocaleString()} />
          <KpiCard label="Counted" value={summary.counted.toLocaleString()} info="Lists whose items have been counted." />
          <KpiCard
            label="Large lists"
            value={summary.large.toLocaleString()}
            hint={summary.large > 0 ? "▲ 100,000 items or more" : undefined}
            info="Lists with 100,000 items or more. Counting stops at 100,000."
          />
        </div>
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
          ]}
          onData={(d) => setData(d as unknown as ListsResponse)}
        />
      </ChartCard>
    </div>
  );
}
