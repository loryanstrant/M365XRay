import { useMemo } from "react";
import type { Column } from "../../../../components/DataTable";
import ClassicBar from "../../components/ClassicBar";
import ClassicColumn from "../../components/ClassicColumn";
import ClassicPage from "../../components/ClassicPage";
import ClassicTable from "../../components/ClassicTable";
import DrillLink from "../../components/DrillLink";
import KpiCard from "../../components/KpiCard";
import NotAvailable from "../../components/NotAvailable";
import Slicer, { distinctOptions } from "../../components/Slicer";
import { applySlicers, useSlicers } from "../../components/useSlicer";
import { PageState, shortDate, useLoadAll } from "./shared";

interface Plan {
  id: string;
  title: string | null;
  group_id: string;
  group_name: string | null;
  bucket_count: number | null;
  task_count: number | null;
  open_task_count: number | null;
  last_task_created: string | null;
}

const group = (p: Plan): string => p.group_name || p.group_id;
const board = (p: Plan): string => p.title || "Untitled plan";

const COLUMNS: Column<Plan>[] = [
  {
    key: "group",
    header: "Group",
    accessor: group,
    render: (p) => (
      <DrillLink slug="group-details" params={{ group: p.group_id }} carry={false}>
        {group(p)}
      </DrillLink>
    ),
  },
  { key: "board", header: "Board", accessor: board },
  { key: "buckets", header: "Buckets", type: "number", align: "right", accessor: (p) => p.bucket_count },
  { key: "tasks", header: "Tasks", type: "number", align: "right", accessor: (p) => p.task_count },
  { key: "open", header: "Open tasks", type: "number", align: "right", accessor: (p) => p.open_task_count },
  { key: "last", header: "Last task created", type: "date", accessor: (p) => p.last_task_created, render: (p) => shortDate(p.last_task_created) || "None" },
];

function sumBy(rows: Plan[], key: (p: Plan) => string, value: (p: Plan) => number) {
  const m = new Map<string, number>();
  rows.forEach((p) => m.set(key(p), (m.get(key(p)) ?? 0) + value(p)));
  return [...m].map(([name, v]) => ({ name, value: v }));
}

export default function GroupPlanner() {
  const { items, total, error } = useLoadAll<Plan>("/inventory/planner");
  const slicers = useSlicers();
  const all = useMemo(() => items ?? [], [items]);
  const rows = useMemo(() => applySlicers(all, slicers, { group, board }), [all, slicers]);

  if (!items) return <PageState error={error} loading />;

  const groups = new Set(rows.map((p) => p.group_id)).size;
  const tasks = rows.reduce((s, p) => s + (p.task_count ?? 0), 0);
  const top = sumBy(rows, group, (p) => p.task_count ?? 0)
    .sort((a, b) => b.value - a.value || a.name.localeCompare(b.name))
    .slice(0, 12);
  const boardsPerGroup = sumBy(rows, group, () => 1)
    .sort((a, b) => b.value - a.value || a.name.localeCompare(b.name))
    .slice(0, 12);
  const tasksPerBoard = [...rows]
    .sort((a, b) => (b.task_count ?? 0) - (a.task_count ?? 0))
    .slice(0, 12)
    .map((p) => ({ name: `${board(p)} (${group(p)})`, value: p.task_count ?? 0 }));

  return (
    <ClassicPage
      title="Planner"
      subtitle="Planner boards in Microsoft 365 groups: how many, how big, and whether anyone is still adding tasks. Premium plans are not in the Planner API."
      slicers={
        <>
          <Slicer param="group" label="Group" options={distinctOptions(all, group)} />
          <Slicer param="board" label="Board" options={distinctOptions(all, board)} />
        </>
      }
    >
      <KpiCard label="Boards" value={rows.length.toLocaleString()} hint={total > all.length ? `First ${all.length.toLocaleString()} of ${total.toLocaleString()}` : undefined} />
      <KpiCard label="Groups with a board" value={groups.toLocaleString()} />
      <KpiCard label="Tasks" value={tasks.toLocaleString()} hint="Open and completed" />
      <KpiCard label="Average boards per group" value={groups ? (rows.length / groups).toFixed(1) : "0"} />
      <ClassicColumn title="Tasks per board" subtitle="Largest twelve boards" data={tasksPerBoard} valueLabel="Tasks" className="col-span-12 lg:col-span-6" />
      <ClassicBar title="Top contributors" subtitle="Groups with the most tasks (click to filter)" data={top} slicer="group" valueLabel="Tasks" className="col-span-12 lg:col-span-6" />
      <ClassicBar title="Boards per group" data={boardsPerGroup} slicer="group" valueLabel="Boards" className="col-span-12 lg:col-span-6" />
      <ClassicTable title="Planner boards" columns={COLUMNS} rows={rows} getRowKey={(p) => p.id} maxBodyHeight="min(34rem, 60vh)" />
      <NotAvailable
        title="Tasks per person and due dates"
        missing="Who created or owns each task, and due dates"
        why="X-Ray stores task counts per board, not individual tasks, to keep the data small and private."
        className="col-span-12 md:col-span-6"
      />
    </ClassicPage>
  );
}
