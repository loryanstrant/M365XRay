import { useMemo } from "react";
import type { Column } from "../../../../components/DataTable";
import ClassicColumn from "../../components/ClassicColumn";
import ClassicPage from "../../components/ClassicPage";
import ClassicTable from "../../components/ClassicTable";
import KpiCard from "../../components/KpiCard";
import Slicer, { distinctOptions } from "../../components/Slicer";
import { applySlicers, useSlicers } from "../../components/useSlicer";
import { Gate, Note, PBI_INVENTORY, countBy, skipNote, useLoad, type PowerBiInventory } from "./shared";

interface Row {
  key: string;
  dataset: string;
  datasetId: string;
  workspace: string;
  creator: string;
  type: string;
  server: string;
  database: string;
  path: string;
  misconfigured: boolean;
}

const COLUMNS: Column<Row>[] = [
  { key: "dataset", header: "Semantic model", accessor: (r) => r.dataset },
  { key: "type", header: "Data source type", filter: "select", accessor: (r) => r.type },
  { key: "server", header: "Server", accessor: (r) => r.server },
  { key: "database", header: "Database", accessor: (r) => r.database },
  { key: "path", header: "Path", accessor: (r) => r.path },
  { key: "workspace", header: "Workspace", filter: "select", accessor: (r) => r.workspace },
  { key: "creator", header: "Creator", accessor: (r) => r.creator },
  { key: "bad", header: "Configuration", filter: "select", accessor: (r) => (r.misconfigured ? "▲ Misconfigured" : "✓ OK") },
];

export default function PowerBiDataSources() {
  const inv = useLoad<PowerBiInventory>(PBI_INVENTORY);
  const slicers = useSlicers();

  // One row per semantic model and data source it reads.
  const all = useMemo<Row[]>(() => {
    const d = inv.data;
    if (!d) return [];
    const sources = new Map(d.data_sources.map((s) => [s.id, s]));
    const ws = new Map(d.workspaces.map((w) => [w.id, w.name ?? w.id]));
    const out: Row[] = [];
    d.items.filter((i) => i.item_type === "semantic_model").forEach((m) => {
      m.datasource_ids.forEach((sid) => {
        const s = sources.get(sid);
        if (!s) return;
        out.push({
          key: `${m.id}-${sid}`, dataset: m.name ?? m.id, datasetId: m.id,
          workspace: (m.workspace_id && ws.get(m.workspace_id)) || "Unknown", creator: m.owner ?? "Unknown",
          type: s.type ?? "Unknown", server: s.server ?? "", database: s.database ?? "", path: s.path ?? "",
          misconfigured: s.misconfigured,
        });
      });
    });
    return out;
  }, [inv.data]);

  const rows = useMemo(
    () => applySlicers(all, slicers, { type: (r) => r.type, workspace: (r) => r.workspace, creator: (r) => r.creator }),
    [all, slicers],
  );
  const byType = useMemo(() => countBy(rows, (r) => r.type), [rows]);

  return (
    <ClassicPage
      title="Power BI data sources"
      subtitle="Where each semantic model gets its data. Connection details only; credentials are never collected."
      slicers={
        <>
          <Slicer param="type" label="Data source type" options={distinctOptions(all, (r) => r.type)} />
          <Slicer param="workspace" label="Workspace" options={distinctOptions(all, (r) => r.workspace)} />
          <Slicer param="creator" label="Creator" options={distinctOptions(all, (r) => r.creator)} />
        </>
      }
    >
      <Gate sources={[inv]}>
        {inv.data && skipNote(inv.data.freshness["powerbi.inventory"]) && <Note>{skipNote(inv.data.freshness["powerbi.inventory"])}</Note>}
        <KpiCard label="Semantic models with a source" value={new Set(rows.map((r) => r.datasetId)).size.toLocaleString()}
          className="col-span-6 xl:col-span-3" />
        <KpiCard label="Source connections" value={rows.length.toLocaleString()} className="col-span-6 xl:col-span-3" />
        <KpiCard label="Misconfigured" value={rows.filter((r) => r.misconfigured).length.toLocaleString()}
          hint="Sources the scanner flagged" className="col-span-6 xl:col-span-3" />
        <ClassicColumn title="Semantic models by data source type" subtitle="Click a bar to filter" data={byType} slicer="type"
          valueLabel="Connections" className="col-span-12" />
        <ClassicTable title="Data sources" subtitle="Server, database and path as the source reports them" columns={COLUMNS}
          rows={rows} getRowKey={(r) => r.key} />
      </Gate>
    </ClassicPage>
  );
}
