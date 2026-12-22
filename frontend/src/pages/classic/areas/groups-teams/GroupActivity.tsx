import { useMemo } from "react";
import type { Column } from "../../../../components/DataTable";
import ClassicDonut from "../../components/ClassicDonut";
import ClassicPage from "../../components/ClassicPage";
import ClassicTable from "../../components/ClassicTable";
import DrillLink from "../../components/DrillLink";
import KpiCard from "../../components/KpiCard";
import NotAvailable from "../../components/NotAvailable";
import Slicer from "../../components/Slicer";
import { applySlicers, useSlicers } from "../../components/useSlicer";
import { PageState, countBy, shortDate, useLoadAll, type Surface } from "./shared";

interface Item {
  id: string;
  display_name: string | null;
  kind: "team" | "engage" | "group";
  activity_state: string | null;
  last_activity_at: string | null;
  last_activity_source: string | null;
  surfaces: Surface[];
}

const KIND: Record<Item["kind"], string> = { team: "Team", engage: "Viva Engage community", group: "Group" };
const STATE: Record<string, string> = { active: "Active", dormant: "Dormant", inactive: "Inactive", stale: "Stale", unknown: "Unknown" };
const state = (g: Item): string => STATE[g.activity_state ?? "unknown"] ?? "Unknown";
const STATUS_WORD = { dated: "", active: "Active, date unknown", none: "None", no_data: "No data" } as const;

const surface = (g: Item, id: string): Surface | undefined => g.surfaces.find((s) => s.id === id);
const surfaceDate = (g: Item, id: string): string | null => surface(g, id)?.last_activity_at ?? null;
const surfaceText = (g: Item, id: string): string => {
  const s = surface(g, id);
  if (!s) return "No data";
  return shortDate(s.last_activity_at) || STATUS_WORD[s.status];
};
const days = (g: Item): number | null =>
  g.last_activity_at ? Math.max(0, Math.floor((Date.now() - Date.parse(g.last_activity_at)) / 86_400_000)) : null;

const surfaceColumn = (id: string, header: string): Column<Item> => ({
  key: id,
  header,
  type: "date",
  accessor: (g) => surfaceDate(g, id),
  render: (g) => {
    const s = surface(g, id);
    return (
      <span title={s?.detail} className={s?.status === "dated" ? "" : "text-slate-500 dark:text-slate-400"}>
        {surfaceText(g, id)}
      </span>
    );
  },
});

const COLUMNS: Column<Item>[] = [
  {
    key: "name",
    header: "Group",
    accessor: (g) => g.display_name ?? g.id,
    render: (g) => (
      <DrillLink slug="group-details" params={{ group: g.id }} carry={false}>
        {g.display_name ?? g.id}
      </DrillLink>
    ),
  },
  { key: "kind", header: "Kind", filter: "select", accessor: (g) => KIND[g.kind] },
  { key: "state", header: "State", filter: "select", accessor: state },
  { key: "days", header: "Days since activity", type: "number", align: "right", accessor: days, render: (g) => days(g) ?? "—" },
  { key: "last", header: "Last overall", type: "date", accessor: (g) => g.last_activity_at, render: (g) => shortDate(g.last_activity_at) || "—" },
  surfaceColumn("teams", "Teams"),
  surfaceColumn("files", "SharePoint site files and pages"),
  surfaceColumn("lists", "SharePoint lists"),
  surfaceColumn("mailbox", "Mailbox and calendar"),
  surfaceColumn("planner", "Planner"),
  surfaceColumn("engage", "Viva Engage"),
];

export default function GroupActivity() {
  const { items, total, error } = useLoadAll<Item>("/inventory/group-activity");
  const slicers = useSlicers();
  const all = useMemo(() => items ?? [], [items]);
  const rows = useMemo(
    () => applySlicers(all, slicers, { kind: (g) => KIND[g.kind], state }),
    [all, slicers],
  );

  if (!items) return <PageState error={error} loading />;

  return (
    <ClassicPage
      title="Microsoft 365 group activity"
      subtitle="When each group last did anything, in every place it is connected. A word instead of a date says why there is none."
      slicers={
        <>
          <Slicer param="kind" label="Kind" options={Object.values(KIND)} />
          <Slicer param="state" label="Activity state" options={Object.values(STATE)} />
        </>
      }
    >
      <KpiCard label="Groups" value={rows.length.toLocaleString()} hint={total > all.length ? `First ${all.length.toLocaleString()} of ${total.toLocaleString()}` : undefined} />
      <KpiCard label="Active" value={rows.filter((g) => state(g) === "Active").length.toLocaleString()} />
      <KpiCard label="Stale or inactive" value={rows.filter((g) => ["Stale", "Inactive"].includes(state(g))).length.toLocaleString()} />
      <ClassicDonut title="Activity state" data={countBy(all, state)} slicer="state" valueLabel="Groups" className="col-span-12 md:col-span-6 xl:col-span-3" />
      <ClassicTable title="Group activity" columns={COLUMNS} rows={rows} getRowKey={(g) => g.id} maxBodyHeight="min(42rem, 70vh)" info="Hover a cell for how that surface's date was worked out. The mailbox date is the newest conversation in the group mailbox. If that couldn't be read, it is the groups report's date, given only when mail is the one active workload." />
      <NotAvailable title="OneNote activity" missing="Last OneNote activity per group" why="Microsoft dropped app-only access to OneNote, so X-Ray does not read notebooks." className="col-span-12" />
    </ClassicPage>
  );
}
