import { useMemo } from "react";
import type { Column } from "../../../../components/DataTable";
import ClassicBar from "../../components/ClassicBar";
import ClassicColumn from "../../components/ClassicColumn";
import ClassicDonut from "../../components/ClassicDonut";
import ClassicPage from "../../components/ClassicPage";
import ClassicTable from "../../components/ClassicTable";
import KpiCard from "../../components/KpiCard";
import Slicer, { distinctOptions } from "../../components/Slicer";
import { applySlicers, useSlicers } from "../../components/useSlicer";
import { ExtLink, Gate, Note, POWER_PLATFORM, countBy, shortDate, skipNote, useLoad, type PowerPlatformData, type PpResource } from "./shared";

const COLUMNS: Column<PpResource>[] = [
  { key: "name", header: "Name", accessor: (r) => r.name ?? "" },
  { key: "kind", header: "Kind", filter: "select", accessor: (r) => r.type },
  { key: "owner", header: "Maker", accessor: (r) => r.owner ?? "Unknown" },
  { key: "env", header: "Environment", filter: "select", accessor: (r) => r.environment ?? "Unknown" },
  { key: "state", header: "State", filter: "select", accessor: (r) => r.state ?? "" },
  { key: "modified", header: "Last modified", type: "date", accessor: (r) => shortDate(r.modified) },
  { key: "link", header: "Open", sortable: false, filterable: false, render: (r) => <ExtLink href={r.url}>Open</ExtLink> },
];

export default function PowerAppsAutomate() {
  const pp = useLoad<PowerPlatformData>(POWER_PLATFORM);
  const slicers = useSlicers();
  const all = useMemo(() => pp.data?.resources ?? [], [pp.data]);
  const rows = useMemo(
    () =>
      applySlicers(all, slicers, {
        maker: (r) => r.owner ?? "Unknown",
        type: (r) => r.type,
        env: (r) => r.environment ?? "Unknown",
        envtype: (r) => r.environment_type ?? "Unknown",
      }),
    [all, slicers],
  );
  const byEnv = useMemo(() => countBy(rows, (r) => r.environment, "Unknown", 12), [rows]);
  const types = useMemo(() => countBy(all, (r) => r.type), [all]);
  const envTypes = useMemo(() => countBy(all, (r) => r.environment_type), [all]);
  const creators = useMemo(() => countBy(rows.filter((r) => r.owner), (r) => r.owner, "Unknown", 15), [rows]);

  return (
    <ClassicPage
      title="Power Apps and Automate"
      subtitle="Every app and cloud flow, with its maker and environment."
      slicers={
        <>
          <Slicer param="maker" label="Maker" options={distinctOptions(all, (r) => r.owner)} />
          <Slicer param="type" label="Type" options={distinctOptions(all, (r) => r.type)} />
          <Slicer param="env" label="Environment" options={distinctOptions(all, (r) => r.environment)} />
        </>
      }
    >
      <Gate sources={[pp]}>
        {pp.data && skipNote(pp.data.freshness.apps) && <Note>{skipNote(pp.data.freshness.apps)}</Note>}
        {pp.data?.truncated && <Note>Showing the first {pp.data.row_cap.toLocaleString()} apps and flows of each kind.</Note>}
        <KpiCard label="Apps" value={rows.filter((r) => r.kind === "App").length.toLocaleString()} className="col-span-6 xl:col-span-3" />
        <KpiCard label="Cloud flows" value={rows.filter((r) => r.kind === "Flow").length.toLocaleString()} className="col-span-6 xl:col-span-3" />
        <KpiCard label="Makers" value={new Set(rows.map((r) => r.owner_object_id ?? r.owner).filter(Boolean)).size.toLocaleString()}
          className="col-span-6 xl:col-span-3" />
        <KpiCard label="Environments" value={new Set(rows.map((r) => r.environment_id)).size.toLocaleString()}
          hint="With an app or flow" className="col-span-6 xl:col-span-3" />
        <ClassicColumn title="Items by environment" subtitle="Click a bar to filter" data={byEnv} slicer="env"
          valueLabel="Apps and flows" className="col-span-12 lg:col-span-6" />
        <ClassicDonut title="Types" data={types} slicer="type" valueLabel="Items" className="col-span-12 md:col-span-6 lg:col-span-3" />
        <ClassicDonut title="Environment types" data={envTypes} slicer="envtype" valueLabel="Items"
          className="col-span-12 md:col-span-6 lg:col-span-3" />
        <ClassicTable title="Apps and flows" columns={COLUMNS} rows={rows} getRowKey={(r) => `${r.kind}-${r.id}`}
          className="col-span-12 lg:col-span-8" />
        <ClassicBar title="Top creators" subtitle="By apps and flows owned" data={creators} slicer="maker"
          valueLabel="Apps and flows" className="col-span-12 lg:col-span-4" />
      </Gate>
    </ClassicPage>
  );
}
