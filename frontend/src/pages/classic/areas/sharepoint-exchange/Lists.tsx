import { useMemo } from "react";
import type { Column } from "../../../../components/DataTable";
import ClassicColumn from "../../components/ClassicColumn";
import ClassicPage from "../../components/ClassicPage";
import ClassicTable from "../../components/ClassicTable";
import KpiCard from "../../components/KpiCard";
import Slicer from "../../components/Slicer";
import { applySlicers, useSlicers } from "../../components/useSlicer";
import { BASE, Status, countBy, fmtDate, useFetch } from "./common";

interface ListRow {
  site_id: string;
  id: string;
  name: string;
  items: number | null;
  capped: boolean;
  last_item_modified_at: string | null;
  site_name: string | null;
  site_url: string | null;
  hub_name: string | null;
  group_name: string | null;
}

const ITEM_BANDS: [string, number][] = [
  ["0", 0],
  ["1 to 10", 10],
  ["11 to 100", 100],
  ["101 to 1,000", 1000],
  ["1,001 to 10,000", 10000],
  ["10,001 to 99,999", 99999],
];
const ITEM_ORDER = ["Not counted", ...ITEM_BANDS.map(([l]) => l), "100,000 or more"];
function itemBand(l: ListRow): string {
  if (l.items === null) return "Not counted";
  if (l.capped) return "100,000 or more";
  for (const [label, max] of ITEM_BANDS) if (l.items <= max) return label;
  return "100,000 or more";
}

const COLUMNS: Column<ListRow>[] = [
  { key: "name", header: "List", accessor: (l) => l.name },
  { key: "site", header: "Site", filter: "select", accessor: (l) => l.site_name },
  {
    key: "items",
    header: "Items",
    type: "number",
    align: "right",
    accessor: (l) => l.items,
    render: (l) => (l.items === null ? "—" : `${l.items.toLocaleString()}${l.capped ? "+" : ""}`),
  },
  { key: "last", header: "Last item changed", type: "date", accessor: (l) => l.last_item_modified_at, render: (l) => fmtDate(l.last_item_modified_at) },
  { key: "url", header: "Site URL", accessor: (l) => l.site_url },
];

export default function Lists() {
  const { data, error } = useFetch<{ items: ListRow[]; total: number; truncated: boolean }>(`${BASE}/lists`);
  const slicers = useSlicers();
  const all = data?.items ?? [];
  const rows = useMemo(
    () =>
      applySlicers(all, slicers, {
        hub: (l) => l.hub_name ?? "(No hub)",
        site: (l) => l.site_name,
        group: (l) => l.group_name ?? "(No group)",
      }),
    [all, slicers],
  );
  if (error || !data) return <Status error={error} ready={!!data} />;

  const hasHubs = all.some((l) => l.hub_name);
  const counted = rows.filter((l) => l.items !== null);
  const biggest = counted.reduce<ListRow | null>((b, l) => (b === null || (l.items ?? 0) > (b.items ?? 0) ? l : b), null);

  return (
    <ClassicPage
      title="Lists"
      subtitle="Generic SharePoint lists (document libraries are left out) and how many items each holds."
      slicers={
        <>
          {hasHubs && <Slicer param="hub" label="Hub" options={[...new Set(all.map((l) => l.hub_name ?? "(No hub)"))]} />}
          <Slicer param="site" label="Site" options={[...new Set(all.map((l) => l.site_name ?? ""))].filter(Boolean)} />
          <Slicer param="group" label="Microsoft 365 group" options={[...new Set(all.map((l) => l.group_name ?? "(No group)"))]} />
        </>
      }
    >
      <KpiCard label="Lists" value={rows.length.toLocaleString()} className="col-span-12 sm:col-span-4" />
      <KpiCard label="Items counted" value={counted.reduce((s, l) => s + (l.items ?? 0), 0).toLocaleString()} hint="A list stops counting at 100,000" className="col-span-12 sm:col-span-4" />
      <KpiCard
        label="Largest list"
        value={biggest ? `${(biggest.items ?? 0).toLocaleString()}${biggest.capped ? "+" : ""}` : "—"}
        hint={biggest ? biggest.name : undefined}
        className="col-span-12 sm:col-span-4"
      />
      <ClassicColumn
        title="Items per list"
        subtitle="Lists by number of items"
        data={countBy(rows, itemBand, ITEM_ORDER)}
        valueLabel="Lists"
        className="col-span-12"
      />
      <ClassicTable
        title="SharePoint lists"
        subtitle={data.truncated ? `Showing the first ${all.length.toLocaleString()} of ${data.total.toLocaleString()} lists` : undefined}
        columns={COLUMNS}
        rows={rows}
        getRowKey={(l) => `${l.site_id}/${l.id}`}
      />
    </ClassicPage>
  );
}
