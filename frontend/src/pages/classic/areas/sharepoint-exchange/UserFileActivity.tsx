import { useMemo } from "react";
import type { Column } from "../../../../components/DataTable";
import ClassicPage from "../../components/ClassicPage";
import ClassicTable from "../../components/ClassicTable";
import KpiCard from "../../components/KpiCard";
import Slicer from "../../components/Slicer";
import { applySlicers, useSlicers } from "../../components/useSlicer";
import { BASE, Status, useFetch } from "./common";

interface Activity {
  key: string;
  name: string;
  country: string | null;
  company: string | null;
  onedrive_viewed_or_edited?: number;
  onedrive_synced?: number;
  onedrive_shared_internally?: number;
  onedrive_shared_externally?: number;
  sharepoint_viewed_or_edited?: number;
  sharepoint_synced?: number;
  sharepoint_shared_internally?: number;
  sharepoint_shared_externally?: number;
}

type Field = Exclude<keyof Activity, "key" | "name" | "country" | "company">;

const num = (header: string, field: Field): Column<Activity> => ({
  key: field,
  header,
  type: "number",
  align: "right",
  accessor: (a) => a[field] ?? null,
});

const COLUMNS: Column<Activity>[] = [
  { key: "name", header: "User", accessor: (a) => a.name },
  { key: "country", header: "Country", filter: "select", accessor: (a) => a.country },
  { key: "company", header: "Company", filter: "select", accessor: (a) => a.company },
  num("OneDrive viewed or edited", "onedrive_viewed_or_edited"),
  num("OneDrive synced", "onedrive_synced"),
  num("OneDrive shared internally", "onedrive_shared_internally"),
  num("OneDrive shared externally", "onedrive_shared_externally"),
  num("SharePoint viewed or edited", "sharepoint_viewed_or_edited"),
  num("SharePoint synced", "sharepoint_synced"),
  num("SharePoint shared internally", "sharepoint_shared_internally"),
  num("SharePoint shared externally", "sharepoint_shared_externally"),
];

export default function UserFileActivity() {
  const { data, error } = useFetch<{ items: Activity[]; total: number; truncated: boolean }>(`${BASE}/file-activity`);
  const slicers = useSlicers();
  const all = data?.items ?? [];
  const rows = useMemo(
    () => applySlicers(all, slicers, { country: (a) => a.country ?? "Unknown", company: (a) => a.company ?? "Unknown" }),
    [all, slicers],
  );
  if (error || !data) return <Status error={error} ready={!!data} />;

  const sum = (f: Field) => rows.reduce((s, a) => s + (a[f] ?? 0), 0).toLocaleString();

  return (
    <ClassicPage
      title="User file activity"
      subtitle="Files each person viewed, edited, synced and shared in OneDrive and SharePoint over the report period."
      slicers={
        <>
          <Slicer param="country" label="Country" options={[...new Set(all.map((a) => a.country ?? "Unknown"))]} />
          <Slicer param="company" label="Company" options={[...new Set(all.map((a) => a.company ?? "Unknown"))]} />
        </>
      }
    >
      <KpiCard label="People" value={rows.length.toLocaleString()} className="col-span-6 xl:col-span-3" />
      <KpiCard label="Files viewed or edited" value={(rows.reduce((s, a) => s + (a.onedrive_viewed_or_edited ?? 0) + (a.sharepoint_viewed_or_edited ?? 0), 0)).toLocaleString()} className="col-span-6 xl:col-span-3" />
      <KpiCard label="Files shared externally" value={(rows.reduce((s, a) => s + (a.onedrive_shared_externally ?? 0) + (a.sharepoint_shared_externally ?? 0), 0)).toLocaleString()} className="col-span-6 xl:col-span-3" />
      <KpiCard label="Files synced" value={(rows.reduce((s, a) => s + (a.onedrive_synced ?? 0) + (a.sharepoint_synced ?? 0), 0)).toLocaleString()} hint={`OneDrive ${sum("onedrive_synced")}, SharePoint ${sum("sharepoint_synced")}`} className="col-span-6 xl:col-span-3" />
      <ClassicTable
        title="Activity by user"
        subtitle={data.truncated ? "The report holds more people than are listed here" : "People missing from a report show a dash for that service"}
        columns={COLUMNS}
        rows={rows}
        getRowKey={(a) => a.key}
      />
    </ClassicPage>
  );
}
