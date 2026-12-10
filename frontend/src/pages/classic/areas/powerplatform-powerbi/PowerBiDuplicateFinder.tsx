import { useMemo } from "react";
import type { Column } from "../../../../components/DataTable";
import ClassicPage from "../../components/ClassicPage";
import ClassicTable from "../../components/ClassicTable";
import KpiCard from "../../components/KpiCard";
import Slicer, { distinctOptions } from "../../components/Slicer";
import { applySlicers, useSlicers } from "../../components/useSlicer";
import { Gate, PBI_INVENTORY, shortDate, useLoad, type PowerBiInventory } from "./shared";

interface Row {
  id: string;
  name: string;
  copies: number;
  workspace: string;
  creator: string;
  created: string;
}

/** The same name with different case or spacing is the same model. */
const normalise = (name: string) => name.trim().replace(/\s+/g, " ").toLowerCase();

const COLUMNS: Column<Row>[] = [
  { key: "name", header: "Semantic model", accessor: (r) => r.name },
  { key: "copies", header: "Copies", type: "number", align: "right", accessor: (r) => r.copies },
  { key: "ws", header: "Workspace", filter: "select", accessor: (r) => r.workspace },
  { key: "created", header: "Created", type: "date", accessor: (r) => r.created },
  { key: "creator", header: "Creator", accessor: (r) => r.creator },
];

export default function PowerBiDuplicateFinder() {
  const inv = useLoad<PowerBiInventory>(PBI_INVENTORY);
  const slicers = useSlicers();

  // Every semantic model whose full normalised name appears more than once.
  const { all, groups } = useMemo(() => {
    const d = inv.data;
    if (!d) return { all: [] as Row[], groups: 0 };
    const ws = new Map(d.workspaces.map((w) => [w.id, w.name ?? w.id]));
    const byName = new Map<string, PowerBiInventory["items"]>();
    d.items.filter((i) => i.item_type === "semantic_model" && i.name).forEach((m) => {
      const k = normalise(m.name!);
      byName.set(k, [...(byName.get(k) ?? []), m]);
    });
    const out: Row[] = [];
    let n = 0;
    byName.forEach((models) => {
      if (models.length < 2) return;
      n += 1;
      models.forEach((m) => out.push({
        id: m.id, name: m.name!, copies: models.length,
        workspace: (m.workspace_id && ws.get(m.workspace_id)) || "Unknown",
        creator: m.owner ?? "Unknown", created: shortDate(m.created),
      }));
    });
    return { all: out, groups: n };
  }, [inv.data]);

  const rows = useMemo(() => applySlicers(all, slicers, { creator: (r) => r.creator }), [all, slicers]);
  const shownGroups = new Set(rows.map((r) => normalise(r.name))).size;

  return (
    <ClassicPage
      title="Power BI duplicate finder"
      subtitle="Semantic models that share the same name, so you can tell copies from originals."
      slicers={<Slicer param="creator" label="Creator" options={distinctOptions(all, (r) => r.creator)} />}
    >
      <Gate sources={[inv]}>
        <KpiCard label="Duplicated names" value={(Object.keys(slicers).length ? shownGroups : groups).toLocaleString()}
          hint="Names used by more than one model" className="col-span-6 xl:col-span-3" />
        <KpiCard label="Models involved" value={rows.length.toLocaleString()} className="col-span-6 xl:col-span-3" />
        <ClassicTable title="Duplicate semantic models" columns={COLUMNS} rows={rows} getRowKey={(r) => r.id}
          emptyMessage="No semantic models share a name." />
      </Gate>
    </ClassicPage>
  );
}
