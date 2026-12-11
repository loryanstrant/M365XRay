import { useMemo } from "react";
import type { LicenceSku, LicencesView } from "../../../../api/types";
import type { Column } from "../../../../components/DataTable";
import ClassicDonut from "../../components/ClassicDonut";
import ClassicPage from "../../components/ClassicPage";
import ClassicTable from "../../components/ClassicTable";
import DrillLink from "../../components/DrillLink";
import KpiCard from "../../components/KpiCard";
import Slicer, { distinctOptions } from "../../components/Slicer";
import { applySlicers, useSlicers } from "../../components/useSlicer";
import { num, PageState, pct, StackedBars, useApi } from "./lib";

export const skuName = (s: LicenceSku) => s.display_name || s.sku_part_number || s.sku_id;
export const skuHealth = (s: LicenceSku) => {
  const h = s.health.replace(/_/g, " ");
  return h.charAt(0).toUpperCase() + h.slice(1);
};
export const skuStatus = (s: LicenceSku) => s.capability_status ?? "Unknown";

export const HEALTH_SYMBOL: Record<string, string> = {
  Healthy: "◆", "At risk": "▲", "Nearly exhausted": "▲", Exhausted: "■", Inactive: "○",
};

const COLUMNS: Column<LicenceSku>[] = [
  { key: "name", header: "Licence", accessor: skuName },
  { key: "total", header: "Total", type: "number", align: "right", accessor: (s) => s.enabled },
  { key: "assigned", header: "Assigned", type: "number", align: "right", accessor: (s) => s.assigned },
  { key: "available", header: "Available", type: "number", align: "right", accessor: (s) => s.available },
  {
    key: "used", header: "Used", type: "number", align: "right",
    accessor: (s) => (s.utilisation == null ? null : Math.round(s.utilisation * 100)),
    render: (s) => (s.utilisation == null ? "—" : `${Math.round(s.utilisation * 100)}%`),
  },
  {
    key: "health", header: "Health", filter: "select", accessor: skuHealth,
    render: (s) => `${HEALTH_SYMBOL[skuHealth(s)] ?? "○"} ${skuHealth(s)}`,
  },
  { key: "status", header: "Status", filter: "select", accessor: skuStatus },
];

export default function Licences() {
  const { data, loading, error } = useApi<LicencesView>("/inventory/licences?exclude_free=false&exclude_trial=false");
  const slicers = useSlicers();
  const all = useMemo(() => data?.skus.filter((s) => !s.ignored) ?? [], [data]);
  const rows = useMemo(
    () => applySlicers(all, slicers, { product: skuName, health: skuHealth, status: skuStatus }),
    [all, slicers],
  );
  if (!data) return <PageState loading={loading} error={error} />;

  const assigned = rows.reduce((n, s) => n + s.assigned, 0);
  const total = rows.reduce((n, s) => n + s.enabled, 0);
  const sorted = [...rows].sort((a, b) => skuName(a).localeCompare(skuName(b)));

  return (
    <ClassicPage
      title="Licences"
      subtitle="Seats assigned and available for each product."
      slicers={
        <>
          <Slicer param="product" label="Product" options={distinctOptions(all, skuName)} />
          <Slicer param="health" label="Health" options={distinctOptions(all, skuHealth)} />
          <Slicer param="status" label="Status" options={distinctOptions(all, skuStatus)} />
        </>
      }
    >
      <KpiCard label="Products" value={num(rows.length)} className="col-span-12 sm:col-span-6 xl:col-span-3" />
      <KpiCard label="Seats assigned" value={num(assigned)} hint={`Of ${num(total)} (${pct(assigned, total)})`} className="col-span-12 sm:col-span-6 xl:col-span-3" />
      <KpiCard
        label="Seats available" value={num(Math.max(0, total - assigned))} className="col-span-12 sm:col-span-6 xl:col-span-3"
        footer={<DrillLink slug="licence-monitor">Licence monitor →</DrillLink>}
      />
      <ClassicDonut
        title="Seats" className="col-span-12 md:col-span-6 xl:col-span-3" valueLabel="Seats"
        data={[{ name: "Assigned", value: assigned }, { name: "Available", value: Math.max(0, total - assigned) }]}
      />
      <ClassicDonut
        title="Products by health" className="col-span-12 md:col-span-6" valueLabel="Products" slicer="health"
        data={Object.entries(
          rows.reduce<Record<string, number>>((acc, s) => ({ ...acc, [skuHealth(s)]: (acc[skuHealth(s)] ?? 0) + 1 }), {}),
        ).map(([name, value]) => ({ name, value }))}
      />
      <StackedBars
        title="Assigned and available seats" subtitle="Each product as a share of its seats" className="col-span-12"
        data={sorted.map((s) => ({ name: skuName(s), assigned: s.assigned, available: s.available }))}
        series={[{ key: "assigned", name: "Assigned" }, { key: "available", name: "Available" }]}
      />
      <ClassicTable title="Licences" columns={COLUMNS} rows={sorted} getRowKey={(s) => s.sku_id} />
    </ClassicPage>
  );
}
