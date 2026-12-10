import { useMemo } from "react";
import type { Column } from "../../../../components/DataTable";
import ClassicPage from "../../components/ClassicPage";
import ClassicTable from "../../components/ClassicTable";
import KpiCard from "../../components/KpiCard";
import Slicer, { distinctOptions } from "../../components/Slicer";
import { useSlicer, useSlicers } from "../../components/useSlicer";
import {
  ExtLink, Gate, Note, PBI_ACCESS, PBI_INVENTORY, reportUrl, useLoad,
  type PbiAccess, type PbiItem, type PowerBiAccessData, type PowerBiInventory,
} from "./shared";

const isGroup = (a: PbiAccess) => (a.principal_type ?? "").toLowerCase() === "group";

interface Row {
  report: PbiItem;
  workspace: string;
  groups: PbiAccess[];
  users: PbiAccess[];
}

export default function PowerBiReportPermissions() {
  const inv = useLoad<PowerBiInventory>(PBI_INVENTORY);
  const acc = useLoad<PowerBiAccessData>(PBI_ACCESS);
  const slicers = useSlicers();
  const [, setShown] = useSlicer("show");

  const all = useMemo<Row[]>(() => {
    if (!inv.data || !acc.data) return [];
    const ws = new Map(inv.data.workspaces.map((w) => [w.id, w.name ?? w.id]));
    const byItem = new Map<string, PbiAccess[]>();
    acc.data.items.filter((a) => a.item_type === "report" && a.item_id).forEach((a) =>
      byItem.set(a.item_id!, [...(byItem.get(a.item_id!) ?? []), a]));
    return inv.data.items.filter((i) => i.item_type === "report").map((report) => {
      const rights = byItem.get(report.id) ?? [];
      return {
        report, workspace: (report.workspace_id && ws.get(report.workspace_id)) || "Unknown",
        groups: rights.filter(isGroup), users: rights.filter((a) => !isGroup(a)),
      };
    });
  }, [inv.data, acc.data]);

  const rows = useMemo(() => {
    const has = (k: string) => (slicers[k]?.length ?? 0) > 0;
    return all.filter((r) =>
      (!has("workspace") || slicers.workspace.includes(r.workspace))
      && (!has("report") || slicers.report.includes(r.report.name ?? ""))
      && (!has("group") || r.groups.some((g) => slicers.group.includes(g.name ?? "")))
      && (!has("user") || r.users.some((u) => slicers.user.includes(u.name ?? ""))));
  }, [all, slicers]);

  const shown = rows.filter((r) => (slicers.show ?? []).includes(r.report.id));
  const rightsRows = (pick: (r: Row) => PbiAccess[]) =>
    shown.flatMap(pick).map((a, i) => ({ id: `${a.item_id}-${i}`, name: a.name ?? "Unknown", right: a.access_right ?? "" }));

  const columns: Column<Row>[] = [
    { key: "name", header: "Report", accessor: (r) => r.report.name ?? "" },
    { key: "ws", header: "Workspace", filter: "select", accessor: (r) => r.workspace },
    { key: "groups", header: "Groups", type: "number", align: "right", accessor: (r) => r.groups.length },
    { key: "users", header: "Users", type: "number", align: "right", accessor: (r) => r.users.length },
    {
      key: "show", header: "Permissions", sortable: false, filterable: false,
      render: (r) => (
        <button type="button" className="text-brand-600 hover:underline dark:text-brand-400" onClick={() => setShown([r.report.id])}>
          Show
        </button>
      ),
    },
    {
      key: "link", header: "Open", sortable: false, filterable: false,
      render: (r) => <ExtLink href={r.report.workspace_id ? reportUrl(r.report.workspace_id, r.report.id) : null}>Open</ExtLink>,
    },
  ];
  const rightsCols: Column<{ id: string; name: string; right: string }>[] = [
    { key: "name", header: "Name", accessor: (r) => r.name },
    { key: "right", header: "Access right", filter: "select", accessor: (r) => r.right },
  ];

  return (
    <ClassicPage
      title="Power BI report permissions"
      subtitle="Who can open each report, as users and as groups."
      slicers={
        <>
          <Slicer param="workspace" label="Workspace" options={distinctOptions(all, (r) => r.workspace)} />
          <Slicer param="report" label="Report" options={distinctOptions(all, (r) => r.report.name)} />
          <Slicer param="group" label="Group" options={distinctOptions(all.flatMap((r) => r.groups), (a) => a.name)} />
          <Slicer param="user" label="User" options={distinctOptions(all.flatMap((r) => r.users), (a) => a.name)} />
        </>
      }
    >
      <Gate sources={[inv, acc]}>
        {acc.data?.truncated && <Note>Permissions are shown for the first {acc.data.items.length.toLocaleString()} access rows only.</Note>}
        <KpiCard label="With group permissions" value={rows.filter((r) => r.groups.length > 0).length.toLocaleString()}
          className="col-span-6 xl:col-span-3" />
        <KpiCard label="With user permissions" value={rows.filter((r) => r.users.length > 0).length.toLocaleString()}
          className="col-span-6 xl:col-span-3" />
        <ClassicTable title="Reports" columns={columns} rows={rows} getRowKey={(r) => r.report.id} className="col-span-12 lg:col-span-8" />
        <div className="col-span-12 space-y-4 lg:col-span-4">
          <ClassicTable title="Group permissions" columns={rightsCols} rows={rightsRows((r) => r.groups)} getRowKey={(r) => r.id}
            emptyMessage={shown.length ? "No group permissions on this report." : "Choose Show on a report."}
            maxBodyHeight="14rem" className="" />
          <ClassicTable title="User permissions" columns={rightsCols} rows={rightsRows((r) => r.users)} getRowKey={(r) => r.id}
            emptyMessage={shown.length ? "No user permissions on this report." : "Choose Show on a report."}
            maxBodyHeight="14rem" className="" />
        </div>
      </Gate>
    </ClassicPage>
  );
}
