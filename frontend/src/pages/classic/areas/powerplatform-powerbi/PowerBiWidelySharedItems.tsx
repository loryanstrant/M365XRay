import { useMemo } from "react";
import type { Column } from "../../../../components/DataTable";
import ClassicDonut from "../../components/ClassicDonut";
import ClassicPage from "../../components/ClassicPage";
import ClassicTable from "../../components/ClassicTable";
import KpiCard from "../../components/KpiCard";
import Slicer, { distinctOptions } from "../../components/Slicer";
import { applySlicers, useSlicers } from "../../components/useSlicer";
import { ExtLink, Gate, Note, PBI_SHARED, countBy, useLoad, type PbiShared, type PowerBiSharedData } from "./shared";

const kindLabel = (s: PbiShared) => (s.share_kind === "published_to_web" ? "Published to the web" : "Organisation link");

const COLUMNS: Column<PbiShared>[] = [
  { key: "name", header: "Item", accessor: (s) => s.name ?? s.artifact_id },
  { key: "type", header: "Item type", filter: "select", accessor: (s) => s.artifact_type ?? "Unknown" },
  { key: "kind", header: "Link type", filter: "select", accessor: kindLabel },
  { key: "right", header: "Access", filter: "select", accessor: (s) => s.access_right ?? "" },
  { key: "sharer", header: "Shared by", accessor: (s) => s.sharer ?? "Unknown" },
  { key: "ws", header: "Workspace", filter: "select", accessor: (s) => s.workspace ?? "Unknown" },
  { key: "link", header: "Open", sortable: false, filterable: false, render: (s) => <ExtLink href={s.url}>Open</ExtLink> },
];

export default function PowerBiWidelySharedItems() {
  const shared = useLoad<PowerBiSharedData>(PBI_SHARED);
  const slicers = useSlicers();
  const all = useMemo(() => shared.data?.items ?? [], [shared.data]);
  const rows = useMemo(
    () =>
      applySlicers(all, slicers, {
        kind: kindLabel, item: (s) => s.name, sharer: (s) => s.sharer ?? "Unknown",
        workspace: (s) => s.workspace ?? "Unknown", wstype: (s) => s.workspace_type ?? "Unknown",
      }),
    [all, slicers],
  );
  const byWsType = useMemo(() => countBy(all, (s) => s.workspace_type), [all]);
  const byKind = useMemo(() => countBy(all, kindLabel), [all]);

  return (
    <ClassicPage
      title="Power BI widely shared items"
      subtitle="Items published to the web or shared by a link with the whole organisation."
      slicers={
        <>
          <Slicer param="kind" label="Link type" options={distinctOptions(all, kindLabel)} />
          <Slicer param="item" label="Item" options={distinctOptions(all, (s) => s.name)} />
          <Slicer param="sharer" label="Shared by" options={distinctOptions(all, (s) => s.sharer)} />
          <Slicer param="workspace" label="Workspace" options={distinctOptions(all, (s) => s.workspace)} />
        </>
      }
    >
      <Gate sources={[shared]}>
        {all.length === 0 && (
          <Note>No widely shared items were found. Either none exist, or the widely shared collector has not run.</Note>
        )}
        <KpiCard label="Widely shared items" value={rows.length.toLocaleString()} hint="After the slicers" className="col-span-6 xl:col-span-3" />
        <KpiCard label="People who shared" value={new Set(rows.map((s) => s.sharer_object_id ?? s.sharer)).size.toLocaleString()}
          className="col-span-6 xl:col-span-3" />
        <ClassicDonut title="Workspace type" data={byWsType} slicer="wstype" valueLabel="Items" className="col-span-12 md:col-span-6 xl:col-span-3" />
        <ClassicDonut title="Link type" data={byKind} slicer="kind" valueLabel="Items" className="col-span-12 md:col-span-6 xl:col-span-3" />
        <ClassicTable title="Widely shared items" columns={COLUMNS} rows={rows} getRowKey={(s) => s.id} />
      </Gate>
    </ClassicPage>
  );
}
