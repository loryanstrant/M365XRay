import { useMemo } from "react";
import type { Column } from "../../../../components/DataTable";
import ClassicBar from "../../components/ClassicBar";
import ClassicDonut from "../../components/ClassicDonut";
import ClassicPage from "../../components/ClassicPage";
import ClassicTable from "../../components/ClassicTable";
import KpiCard from "../../components/KpiCard";
import Slicer from "../../components/Slicer";
import { applySlicers, useSlicers } from "../../components/useSlicer";
import { BASE, Status, countBy, useFetch, yesNo } from "./common";

interface Person {
  key: string;
  name: string;
  state: string | null;
  posted: number;
  read: number;
  liked: number;
}

const isActive = (p: Person) => p.posted > 0 || p.read > 0 || p.liked > 0;

const COLUMNS: Column<Person>[] = [
  { key: "name", header: "User", accessor: (p) => p.name },
  { key: "active", header: "Active", filter: "select", accessor: (p) => yesNo(isActive(p)) },
  { key: "posted", header: "Posted", type: "number", align: "right", accessor: (p) => p.posted },
  { key: "read", header: "Read", type: "number", align: "right", accessor: (p) => p.read },
  { key: "liked", header: "Liked", type: "number", align: "right", accessor: (p) => p.liked },
];

const top = (rows: Person[], f: "posted" | "read" | "liked") =>
  [...rows]
    .filter((p) => p[f] > 0)
    .sort((a, b) => b[f] - a[f] || a.name.localeCompare(b.name))
    .slice(0, 15)
    .map((p) => ({ name: p.name, value: p[f] }));

export default function VivaEngageActivity() {
  const { data, error } = useFetch<{ items: Person[]; total: number; truncated: boolean }>(`${BASE}/engage`);
  const slicers = useSlicers();
  const all = data?.items ?? [];
  const rows = useMemo(() => applySlicers(all, slicers, { user: (p) => p.name }), [all, slicers]);
  if (error || !data) return <Status error={error} ready={!!data} />;

  const sum = (f: "posted" | "read" | "liked") => rows.reduce((s, p) => s + p[f], 0);
  const flag = (f: "posted" | "read" | "liked") => countBy(rows, (p) => yesNo(p[f] > 0), ["Yes", "No"]);

  return (
    <ClassicPage
      title="Viva Engage activity"
      subtitle="Posts, reads and likes per person over the report period. Only people in the Viva Engage report are counted."
      slicers={<Slicer param="user" label="User" options={[...new Set(all.map((p) => p.name))]} />}
    >
      <KpiCard label="Active people" value={rows.filter(isActive).length.toLocaleString()} hint={`of ${rows.length.toLocaleString()} in the report`} className="col-span-6 xl:col-span-3" />
      <KpiCard label="Posted" value={sum("posted").toLocaleString()} className="col-span-6 xl:col-span-3" />
      <KpiCard label="Read" value={sum("read").toLocaleString()} className="col-span-6 xl:col-span-3" />
      <KpiCard label="Liked" value={sum("liked").toLocaleString()} className="col-span-6 xl:col-span-3" />

      <ClassicDonut title="Is active" data={countBy(rows, (p) => yesNo(isActive(p)), ["Yes", "No"])} valueLabel="People" height={140} className="col-span-12 md:col-span-6 xl:col-span-3" />
      <ClassicDonut title="Has posted" data={flag("posted")} valueLabel="People" height={140} className="col-span-12 md:col-span-6 xl:col-span-3" />
      <ClassicDonut title="Has read" data={flag("read")} valueLabel="People" height={140} className="col-span-12 md:col-span-6 xl:col-span-3" />
      <ClassicDonut title="Has liked" data={flag("liked")} valueLabel="People" height={140} className="col-span-12 md:col-span-6 xl:col-span-3" />

      <ClassicTable
        title="Activity by user"
        subtitle={data.truncated ? "The report holds more people than are listed here" : undefined}
        columns={COLUMNS}
        rows={rows}
        getRowKey={(p) => p.key}
        className="col-span-12 xl:col-span-6"
      />
      <ClassicBar title="Top posters" data={top(rows, "posted")} slicer="user" valueLabel="Posts" className="col-span-12 md:col-span-4 xl:col-span-2" />
      <ClassicBar title="Top readers" data={top(rows, "read")} slicer="user" valueLabel="Reads" className="col-span-12 md:col-span-4 xl:col-span-2" />
      <ClassicBar title="Top likers" data={top(rows, "liked")} slicer="user" valueLabel="Likes" className="col-span-12 md:col-span-4 xl:col-span-2" />
    </ClassicPage>
  );
}
