import { useMemo } from "react";
import type { LicencesView } from "../../../../api/types";
import type { Column } from "../../../../components/DataTable";
import ClassicPage from "../../components/ClassicPage";
import ClassicTable from "../../components/ClassicTable";
import KpiCard from "../../components/KpiCard";
import Slicer, { distinctOptions } from "../../components/Slicer";
import { applySlicers, useSlicers } from "../../components/useSlicer";
import type { LicenceSku } from "../../../../api/types";
import { HEALTH_SYMBOL, skuHealth, skuName, skuStatus } from "./Licences";
import { num, PageState, StackedBars, useApi } from "./lib";

const used = (s: LicenceSku) => (s.utilisation == null ? null : Math.round(s.utilisation * 100));

const COLUMNS: Column<LicenceSku>[] = [
  { key: "name", header: "Licence", accessor: skuName },
  {
    key: "used", header: "Utilised", type: "number", align: "right", accessor: used,
    render: (s) => (used(s) == null ? "—" : `${used(s)}%`),
  },
  { key: "available", header: "Available", type: "number", align: "right", accessor: (s) => s.available },
  { key: "total", header: "Total", type: "number", align: "right", accessor: (s) => s.enabled },
  {
    key: "health", header: "Warning", filter: "select", accessor: skuHealth,
    render: (s) => `${HEALTH_SYMBOL[skuHealth(s)] ?? "○"} ${skuHealth(s)}`,
  },
];

/** The licence availability warning list: the most utilised products first. */
export default function LicenceMonitor() {
  const { data, loading, error } = useApi<LicencesView>("/inventory/licences?exclude_free=false&exclude_trial=false");
  const slicers = useSlicers();
  const all = useMemo(() => data?.skus.filter((s) => !s.ignored) ?? [], [data]);
  const rows = useMemo(
    () => applySlicers(all, slicers, { health: skuHealth, status: skuStatus, product: skuName }),
    [all, slicers],
  );
  if (!data) return <PageState loading={loading} error={error} />;

  const warning = rows.filter((s) => s.health === "at_risk" || s.health === "nearly_exhausted" || s.health === "exhausted");

  return (
    <ClassicPage
      title="Licence monitor"
      subtitle={`Products running low. At risk from ${data.at_risk_percent}% used, nearly exhausted from ${data.nearly_exhausted_percent}%.`}
      slicers={
        <>
          <Slicer param="health" label="Health" options={distinctOptions(all, skuHealth)} />
          <Slicer param="status" label="Status" options={distinctOptions(all, skuStatus)} />
          <Slicer param="product" label="Filter by product" options={distinctOptions(all, skuName)} />
        </>
      }
    >
      <KpiCard label="Products with a warning" value={num(warning.length)} hint={`Of ${num(rows.length)} shown`} className="col-span-12 sm:col-span-6 xl:col-span-3" />
      <ClassicTable
        title="Licence availability warning" subtitle="A-Z; sort by Utilised to see the fullest first" className="col-span-12 xl:col-span-5"
        columns={COLUMNS} rows={rows} getRowKey={(s) => s.sku_id}
      />
      <StackedBars
        title="Assigned licences" className="col-span-12 xl:col-span-7"
        data={[...rows].sort((a, b) => skuName(a).localeCompare(skuName(b))).map((s) => ({ name: skuName(s), assigned: s.assigned, available: s.available }))}
        series={[{ key: "assigned", name: "Assigned" }, { key: "available", name: "Available" }]}
      />
    </ClassicPage>
  );
}
