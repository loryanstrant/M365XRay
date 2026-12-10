import ClassicColumn from "../../components/ClassicColumn";
import ClassicPage from "../../components/ClassicPage";
import KpiCard from "../../components/KpiCard";
import { useSlicers } from "../../components/useSlicer";
import { SiteSlicerBar, Status, TB, fmtTb, gbOf, useSiteSlicers, useSites } from "./common";
import { ClassicTreemap, PercentStackedBars } from "./visuals";

export default function SiteStorage() {
  const { data, error } = useSites();
  const slicers = useSlicers();
  const all = data?.items ?? [];
  const rows = useSiteSlicers(all, slicers);
  if (error || !data) return <Status error={error} ready={!!data} />;

  const withUsage = rows.filter((r) => r.has_usage);
  const used = withUsage.reduce((s, r) => s + (r.storage_used_bytes ?? 0), 0);
  const quota = withUsage.reduce((s, r) => s + (r.storage_allocated_bytes ?? 0), 0);
  const byQuota = [...withUsage]
    .filter((r) => (r.storage_allocated_bytes ?? 0) > 0)
    .sort((a, b) => (b.storage_allocated_bytes ?? 0) - (a.storage_allocated_bytes ?? 0))
    .slice(0, 20);
  const byUsed = [...byQuota].sort((a, b) => (b.storage_used_bytes ?? 0) - (a.storage_used_bytes ?? 0));

  return (
    <ClassicPage
      title="Site storage"
      subtitle="Storage used against each site's quota. Quotas are per site: their sum is not the tenant's storage pool."
      slicers={<SiteSlicerBar rows={all} adminData={data.admin_list.has_data} />}
    >
      <KpiCard label="Storage used (TB)" value={fmtTb(used)} className="col-span-12 sm:col-span-4" />
      <KpiCard label="Sum of site quotas (TB)" value={fmtTb(quota)} hint="Not the tenant pool" className="col-span-12 sm:col-span-4" />
      <KpiCard label="Unused quota (TB)" value={(Math.max(0, quota - used) / TB).toLocaleString(undefined, { maximumFractionDigits: 2 })} className="col-span-12 sm:col-span-4" />

      <ClassicColumn
        title="Storage quotas (TB)"
        subtitle="The 20 sites with the largest quota"
        data={byQuota.map((r) => ({ name: r.name, value: Number(((r.storage_allocated_bytes ?? 0) / TB).toFixed(3)) }))}
        valueLabel="Quota (TB)"
        className="col-span-12 lg:col-span-7"
      />
      <PercentStackedBars
        title="Storage used against quota"
        subtitle="The same 20 sites, used and unused as a share of quota"
        data={byUsed.map((r) => {
          const u = gbOf(r.storage_used_bytes) ?? 0;
          const q = gbOf(r.storage_allocated_bytes) ?? 0;
          return { name: r.name, used: Number(u.toFixed(2)), unused: Number(Math.max(0, q - u).toFixed(2)) };
        })}
        className="col-span-12 lg:col-span-5"
      />
      <ClassicTreemap
        title="Storage by site (GB)"
        subtitle="The 60 largest sites"
        data={withUsage
          .map((r) => ({ name: r.name, value: gbOf(r.storage_used_bytes) ?? 0 }))
          .sort((a, b) => b.value - a.value)
          .slice(0, 60)}
        height={380}
        className="col-span-12"
      />
    </ClassicPage>
  );
}
