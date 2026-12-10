import { useMemo } from "react";
import type { Column } from "../../../../components/DataTable";
import ClassicBar from "../../components/ClassicBar";
import ClassicPage from "../../components/ClassicPage";
import ClassicTable from "../../components/ClassicTable";
import KpiCard from "../../components/KpiCard";
import Slicer from "../../components/Slicer";
import { applySlicers, useSlicers } from "../../components/useSlicer";
import { BASE, Status, fmtDate, fmtGb, fmtPct, fmtTb, gbOf, useFetch } from "./common";

interface Mailbox {
  key: string;
  name: string;
  items: number | null;
  used_bytes: number | null;
  quota_bytes: number | null;
  used_pct: number | null;
  has_archive: boolean | null;
  last_activity_date: string | null;
}

const COLUMNS: Column<Mailbox>[] = [
  { key: "name", header: "User", accessor: (m) => m.name },
  { key: "items", header: "Items", type: "number", align: "right", accessor: (m) => m.items },
  { key: "used", header: "Used (GB)", type: "number", align: "right", accessor: (m) => gbOf(m.used_bytes), render: (m) => fmtGb(m.used_bytes) },
  { key: "quota", header: "Quota (GB)", type: "number", align: "right", accessor: (m) => gbOf(m.quota_bytes), render: (m) => fmtGb(m.quota_bytes) },
  { key: "pct", header: "Mailbox storage usage %", type: "number", align: "right", accessor: (m) => m.used_pct, render: (m) => fmtPct(m.used_pct) },
  {
    key: "archive",
    header: "Archive",
    filter: "select",
    accessor: (m) => (m.has_archive === null ? "Unknown" : m.has_archive ? "Yes" : "No"),
  },
  { key: "last", header: "Last activity", type: "date", accessor: (m) => m.last_activity_date, render: (m) => fmtDate(m.last_activity_date) },
];

export default function MailboxUsage() {
  const { data, error } = useFetch<{ items: Mailbox[]; total: number; truncated: boolean; report_date: string | null }>(`${BASE}/mailboxes`);
  const slicers = useSlicers();
  const all = data?.items ?? [];
  const rows = useMemo(() => applySlicers(all, slicers, { user: (m) => m.name }), [all, slicers]);
  if (error || !data) return <Status error={error} ready={!!data} />;

  const top = [...rows]
    .filter((m) => m.used_bytes !== null)
    .sort((a, b) => (b.used_bytes ?? 0) - (a.used_bytes ?? 0))
    .slice(0, 15)
    .map((m) => ({ name: m.name, value: Number(((m.used_bytes ?? 0) / 1024 ** 3).toFixed(2)) }));
  const noQuota = rows.filter((m) => m.quota_bytes === null).length;

  return (
    <ClassicPage
      title="Mailbox usage"
      subtitle="Mailbox size against each mailbox's own quota (from the usage report: the send and receive limit, else the send limit, else the warning limit), not a fixed size."
      slicers={<Slicer param="user" label="User" options={[...new Set(all.map((m) => m.name))]} />}
    >
      <KpiCard label="Mailboxes" value={rows.length.toLocaleString()} className="col-span-12 sm:col-span-4" />
      <KpiCard label="Storage used (TB)" value={fmtTb(rows.reduce((s, m) => s + (m.used_bytes ?? 0), 0))} className="col-span-12 sm:col-span-4" />
      <KpiCard label="Without a quota in the report" value={noQuota.toLocaleString()} hint="No percentage is shown for these" className="col-span-12 sm:col-span-4" />
      <ClassicTable
        title="Mailboxes"
        subtitle={data.truncated ? "The report holds more mailboxes than are listed here" : undefined}
        columns={COLUMNS}
        rows={rows}
        getRowKey={(m) => m.key}
        className="col-span-12 xl:col-span-8"
      />
      <ClassicBar title="Highest storage users (GB)" data={top} slicer="user" valueLabel="Used (GB)" className="col-span-12 xl:col-span-4" />
    </ClassicPage>
  );
}
