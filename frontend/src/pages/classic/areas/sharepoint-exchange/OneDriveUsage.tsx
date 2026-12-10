import { useMemo } from "react";
import type { Column } from "../../../../components/DataTable";
import ClassicBar from "../../components/ClassicBar";
import ClassicPage from "../../components/ClassicPage";
import ClassicTable from "../../components/ClassicTable";
import KpiCard from "../../components/KpiCard";
import Slicer from "../../components/Slicer";
import { applySlicers, useSlicers } from "../../components/useSlicer";
import { BASE, Status, fmtGb, fmtPct, fmtTb, gbOf, pct, useFetch } from "./common";

interface Account {
  site_id: string;
  name: string;
  upn: string | null;
  files: number | null;
  active_files: number | null;
  used_bytes: number | null;
  allocated_bytes: number | null;
  last_activity_date: string | null;
}

const usage = (a: Account) => pct(a.used_bytes ?? 0, a.allocated_bytes ?? 0);
const activeShare = (a: Account) => pct(a.active_files ?? 0, a.files ?? 0);

const COLUMNS: Column<Account>[] = [
  { key: "name", header: "User", accessor: (a) => a.name },
  { key: "files", header: "Files", type: "number", align: "right", accessor: (a) => a.files },
  { key: "active", header: "Active files", type: "number", align: "right", accessor: (a) => a.active_files },
  { key: "activePct", header: "Active files %", type: "number", align: "right", accessor: activeShare, render: (a) => fmtPct(activeShare(a)) },
  { key: "used", header: "Used (GB)", type: "number", align: "right", accessor: (a) => gbOf(a.used_bytes), render: (a) => fmtGb(a.used_bytes) },
  { key: "alloc", header: "Allocated (GB)", type: "number", align: "right", accessor: (a) => gbOf(a.allocated_bytes), render: (a) => fmtGb(a.allocated_bytes) },
  { key: "usage", header: "Storage usage %", type: "number", align: "right", accessor: usage, render: (a) => fmtPct(usage(a)) },
];

export default function OneDriveUsage() {
  const { data, error } = useFetch<{ items: Account[]; total: number; truncated: boolean }>(`${BASE}/onedrive`);
  const slicers = useSlicers();
  const all = data?.items ?? [];
  const rows = useMemo(() => applySlicers(all, slicers, { user: (a) => a.name }), [all, slicers]);
  if (error || !data) return <Status error={error} ready={!!data} />;

  const top = [...rows]
    .filter((a) => usage(a) !== null)
    .sort((a, b) => (usage(b) ?? 0) - (usage(a) ?? 0))
    .slice(0, 15)
    .map((a) => ({ name: a.name, value: Number((usage(a) ?? 0).toFixed(1)) }));

  return (
    <ClassicPage
      title="OneDrive usage"
      subtitle="Storage and files in each person's OneDrive, from the OneDrive usage report."
      slicers={<Slicer param="user" label="User" options={[...new Set(all.map((a) => a.name))]} />}
    >
      <KpiCard label="OneDrives" value={rows.length.toLocaleString()} className="col-span-12 sm:col-span-4" />
      <KpiCard label="Storage used (TB)" value={fmtTb(rows.reduce((s, a) => s + (a.used_bytes ?? 0), 0))} className="col-span-12 sm:col-span-4" />
      <KpiCard label="Files" value={rows.reduce((s, a) => s + (a.files ?? 0), 0).toLocaleString()} className="col-span-12 sm:col-span-4" />
      <ClassicTable
        title="OneDrive accounts"
        subtitle={data.truncated ? `Showing the first ${all.length.toLocaleString()} of ${data.total.toLocaleString()}` : undefined}
        columns={COLUMNS}
        rows={rows}
        getRowKey={(a) => a.site_id}
        className="col-span-12 xl:col-span-8"
      />
      <ClassicBar
        title="Highest storage users"
        subtitle="Share of each OneDrive's quota used (%)"
        data={top}
        slicer="user"
        valueLabel="Used (%)"
        className="col-span-12 xl:col-span-4"
      />
    </ClassicPage>
  );
}
