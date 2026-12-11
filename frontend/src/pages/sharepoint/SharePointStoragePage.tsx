import ChartCard from "../../components/ChartCard";
import DataTable, { type Column } from "../../components/DataTable";
import KpiCard from "../../components/KpiCard";
import { fmtBytes } from "../../lib/bytes";
import { fmtDate } from "../../lib/format";
import { API, BarTable, Loading, SiteLink, StateMark, siteLink, useGet, type SiteRowLite } from "./parts";

// Storage (issues #47, #158). API: /inventory/sharepoint/storage.
// The tenant's own storage pool needs a SharePoint certificate token, which X-Ray doesn't use,
// so the quota total is labelled as the sum of per-site quotas.

interface Storage {
  summary: { used_bytes: number; site_quota_sum_bytes: number | null; remaining_bytes: number | null; sites_without_quota: number };
  items: SiteRowLite[];
}

/** The "% used" range filter: a quota-less site has no range. */
const pctRange = (p: number | null) =>
  p === null ? "No quota" : p < 25 ? "Under 25%" : p < 50 ? "25 to 49%" : p < 75 ? "50 to 74%" : p < 90 ? "75 to 89%" : "90% or more";

const COLUMNS: Column<SiteRowLite>[] = [
  { key: "name", header: "Site", accessor: (s) => s.name, render: (s) => <SiteLink id={s.id} name={s.name} /> },
  { key: "state", header: "Activity", accessor: (s) => s.state, filter: "select", render: (s) => <StateMark state={s.state} /> },
  { key: "used", header: "Used", type: "number", align: "right", accessor: (s) => s.storage_used_bytes, render: (s) => fmtBytes(s.storage_used_bytes) },
  { key: "quota", header: "Quota", type: "number", align: "right", accessor: (s) => s.storage_quota_bytes, render: (s) => fmtBytes(s.storage_quota_bytes) },
  { key: "pct", header: "% used", type: "number", align: "right", accessor: (s) => s.pct_used, render: (s) => (s.pct_used === null ? "—" : `${s.pct_used}%`) },
  { key: "band", header: "% used range", accessor: (s) => pctRange(s.pct_used), filter: "select", render: (s) => pctRange(s.pct_used) },
  { key: "last", header: "Last activity", type: "date", accessor: (s) => s.last_activity_date, render: (s) => fmtDate(s.last_activity_date) },
];

export default function SharePointStoragePage() {
  const { data, error } = useGet<Storage>(`${API}/storage`);
  const s = data?.summary;
  const top20 = [...(data?.items ?? [])]
    .sort((a, b) => (b.storage_used_bytes ?? 0) - (a.storage_used_bytes ?? 0) || a.name.localeCompare(b.name))
    .slice(0, 20);
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold">SharePoint storage</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Where SharePoint storage goes, site by site. The quota total is the sum of site quotas, not the tenant&apos;s storage pool:
          the pool needs a SharePoint certificate sign-in that X-Ray doesn&apos;t use.
        </p>
      </div>
      <Loading error={error} ready={!!data} />
      {data && s && (
        <>
          <div className="grid grid-cols-2 gap-4 md:grid-cols-3">
            <KpiCard label="Storage used" value={fmtBytes(s.used_bytes)} />
            <KpiCard label="Sum of site quotas" value={s.site_quota_sum_bytes === null ? "—" : fmtBytes(s.site_quota_sum_bytes)}
              hint={s.sites_without_quota > 0 ? `${s.sites_without_quota} sites have no quota` : undefined}
              info="The total of every site's own quota. It is not the tenant's storage pool." />
            <KpiCard label="Quota minus used" value={s.remaining_bytes === null ? "—" : fmtBytes(s.remaining_bytes)} />
          </div>
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
            <ChartCard title="Storage by site" subtitle="The 20 sites using the most storage">
              <BarTable
                rows={top20.map((i) => ({ label: i.name, value: i.storage_used_bytes ?? 0, to: siteLink(i.id) }))}
                valueLabel="Used"
                format={fmtBytes}
                empty="No usage data yet."
              />
            </ChartCard>
            <ChartCard title="Used against quota" subtitle="Share of its own quota used by those 20 sites">
              <BarTable
                rows={top20.filter((i) => i.pct_used !== null).map((i) => ({ label: i.name, value: i.pct_used ?? 0, to: siteLink(i.id) }))}
                valueLabel="% used"
                format={(n) => `${n}%`}
                empty="None of these sites reports a quota."
              />
            </ChartCard>
          </div>
          <ChartCard title="Sites" size="section" flush subtitle={`${data.items.length.toLocaleString()} sites with a usage report row`}>
            <DataTable columns={COLUMNS} rows={data.items} getRowKey={(r) => r.id} searchPlaceholder="Search sites"
              emptyMessage="No usage data yet. Run SharePoint sites on the Collectors page." />
          </ChartCard>
        </>
      )}
    </div>
  );
}
