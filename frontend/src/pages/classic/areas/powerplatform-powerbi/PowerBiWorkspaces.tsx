import { useMemo } from "react";
import type { Column } from "../../../../components/DataTable";
import ClassicColumn from "../../components/ClassicColumn";
import ClassicDonut from "../../components/ClassicDonut";
import ClassicPage from "../../components/ClassicPage";
import ClassicTable from "../../components/ClassicTable";
import KpiCard from "../../components/KpiCard";
import Slicer, { distinctOptions } from "../../components/Slicer";
import { useSlicer, useSlicers } from "../../components/useSlicer";
import {
  ExtLink, Gate, Note, PBI_ACCESS, PBI_INVENTORY, countBy, reportUrl, workspaceUrl, useLoad,
  type PbiAccess, type PbiItem, type PbiWorkspace, type PowerBiAccessData, type PowerBiInventory,
} from "./shared";

const isAdmin = (a: PbiAccess) => (a.access_right ?? "").toLowerCase() === "admin";
const isGroup = (a: PbiAccess) => (a.principal_type ?? "").toLowerCase() === "group";

export default function PowerBiWorkspaces() {
  const inv = useLoad<PowerBiInventory>(PBI_INVENTORY);
  const acc = useLoad<PowerBiAccessData>(PBI_ACCESS);
  const slicers = useSlicers();
  const [, setShown] = useSlicer("show");

  const workspaces = useMemo(() => inv.data?.workspaces ?? [], [inv.data]);
  const items = useMemo(() => inv.data?.items ?? [], [inv.data]);
  // Workspace-level access rows only (no item), grouped by workspace.
  const access = useMemo(() => {
    const map = new Map<string, PbiAccess[]>();
    (acc.data?.items ?? []).filter((a) => a.item_type === "workspace").forEach((a) => {
      map.set(a.workspace_id, [...(map.get(a.workspace_id) ?? []), a]);
    });
    return map;
  }, [acc.data]);

  const itemsByWs = useMemo(() => {
    const map = new Map<string, PbiItem[]>();
    items.forEach((i) => i.workspace_id && map.set(i.workspace_id, [...(map.get(i.workspace_id) ?? []), i]));
    return map;
  }, [items]);

  const adminNames = (id: string) =>
    (access.get(id) ?? []).filter((a) => isAdmin(a) && !isGroup(a)).map((a) => a.name ?? "Unknown");

  const rows = useMemo(() => {
    const has = (key: string) => (slicers[key]?.length ?? 0) > 0;
    return workspaces.filter((w) => {
      if (has("wstype") && !slicers.wstype.includes(w.type ?? "Unknown")) return false;
      if (has("ws") && !slicers.ws.includes(w.id)) return false;
      if (has("admin") && !adminNames(w.id).some((n) => slicers.admin.includes(n))) return false;
      const contents = itemsByWs.get(w.id) ?? [];
      if (has("model") && !contents.some((i) => i.item_type === "semantic_model" && slicers.model.includes(i.name ?? ""))) return false;
      if (has("report") && !contents.some((i) => i.item_type === "report" && slicers.report.includes(i.name ?? ""))) return false;
      if (has("creator") && !contents.some((i) => slicers.creator.includes(i.owner ?? ""))) return false;
      return true;
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [workspaces, slicers, access, itemsByWs]);

  const types = useMemo(() => countBy(workspaces, (w) => w.type), [workspaces]);
  const creators = useMemo(
    () => countBy(items.filter((i) => i.item_type === "semantic_model" && i.owner), (i) => i.owner, "Unknown", 10),
    [items],
  );
  const adminOptions = useMemo(() => [...new Set([...access.keys()].flatMap(adminNames))],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [access]);

  const shown = slicers.show ?? [];
  const shownItems = (type: string) =>
    shown.flatMap((id) => itemsByWs.get(id) ?? []).filter((i) => i.item_type === type);
  const shownAccess = (pred: (a: PbiAccess) => boolean) => shown.flatMap((id) => access.get(id) ?? []).filter(pred);

  const columns: Column<PbiWorkspace>[] = [
    { key: "name", header: "Workspace", accessor: (w) => w.name ?? "" },
    { key: "type", header: "Type", filter: "select", accessor: (w) => w.type ?? "Unknown" },
    { key: "state", header: "State", filter: "select", accessor: (w) => w.state ?? "" },
    { key: "admins", header: "Admins", type: "number", align: "right", accessor: (w) => (access.get(w.id) ?? []).filter(isAdmin).length },
    { key: "users", header: "Users", type: "number", align: "right", accessor: (w) => w.users },
    { key: "models", header: "Models", type: "number", align: "right", accessor: (w) => w.semantic_models },
    { key: "reports", header: "Reports", type: "number", align: "right", accessor: (w) => w.reports },
    { key: "dashboards", header: "Dashboards", type: "number", align: "right", accessor: (w) => w.dashboards },
    {
      key: "contents", header: "Contents", sortable: false, filterable: false,
      render: (w) => (
        <button type="button" className="text-brand-600 hover:underline dark:text-brand-400" onClick={() => setShown([w.id])}>
          Show
        </button>
      ),
    },
    { key: "link", header: "Open", sortable: false, filterable: false, render: (w) => <ExtLink href={workspaceUrl(w.id)}>Open</ExtLink> },
  ];

  const sub = (title: string, cols: Column<{ name: string; link?: string }>[], data: { name: string; link?: string }[]) => (
    <ClassicTable title={title} columns={cols} rows={data} getRowKey={(r, i) => `${r.name}-${i}`}
      emptyMessage={shown.length ? "None in the selected workspace." : "Choose Show on a workspace."}
      className="col-span-12 md:col-span-6 xl:col-span-4" maxBodyHeight="14rem" />
  );
  const nameCols: Column<{ name: string; link?: string }>[] = [
    { key: "name", header: "Name", accessor: (r) => r.name },
    { key: "link", header: "Open", sortable: false, filterable: false, render: (r) => <ExtLink href={r.link}>Open</ExtLink> },
  ];
  const itemRows = (type: string) =>
    shownItems(type).map((i) => ({
      name: i.name ?? "",
      link: i.workspace_id ? (type === "report" ? reportUrl(i.workspace_id, i.id) : workspaceUrl(i.workspace_id)) : undefined,
    }));
  const principalCols: Column<{ name: string }>[] = [
    { key: "name", header: "Name", accessor: (r) => r.name },
  ];

  return (
    <ClassicPage
      title="Power BI workspaces"
      subtitle="Workspaces, who administers them and what they contain."
      slicers={
        <>
          <Slicer param="ws" label="Workspace" options={workspaces.map((w) => ({ value: w.id, label: w.name ?? w.id }))} />
          <Slicer param="wstype" label="Type" options={distinctOptions(workspaces, (w) => w.type)} />
          <Slicer param="admin" label="Admin user" options={adminOptions} />
          <Slicer param="model" label="Semantic model" options={distinctOptions(items.filter((i) => i.item_type === "semantic_model"), (i) => i.name)} />
          <Slicer param="report" label="Report" options={distinctOptions(items.filter((i) => i.item_type === "report"), (i) => i.name)} />
          <Slicer param="creator" label="Creator" options={distinctOptions(items, (i) => i.owner)} />
        </>
      }
    >
      <Gate sources={[inv, acc]}>
        {acc.data?.truncated && <Note>Access is shown for the first {acc.data.items.length.toLocaleString()} rows only.</Note>}
        <KpiCard label="Workspaces" value={rows.length.toLocaleString()} hint="After the slicers" className="col-span-6 xl:col-span-3" />
        <KpiCard label="With an admin user" value={rows.filter((w) => adminNames(w.id).length > 0).length.toLocaleString()}
          className="col-span-6 xl:col-span-3" />
        <ClassicDonut title="Workspace type" data={types} slicer="wstype" valueLabel="Workspaces" className="col-span-12 md:col-span-6" />
        <ClassicColumn title="Top semantic model creators" data={creators} slicer="creator" valueLabel="Semantic models"
          className="col-span-12" />
        <ClassicTable title="Workspaces" columns={columns} rows={rows} getRowKey={(w) => w.id} />
        {sub("Semantic models", nameCols, itemRows("semantic_model"))}
        {sub("Reports", nameCols, itemRows("report"))}
        {sub("Dashboards", nameCols, itemRows("dashboard"))}
        {sub("Apps", nameCols, itemRows("app"))}
        {sub("Admin users", principalCols, shownAccess((a) => isAdmin(a) && !isGroup(a)).map((a) => ({ name: a.name ?? "Unknown" })))}
        {sub("Admin groups", principalCols, shownAccess((a) => isAdmin(a) && isGroup(a)).map((a) => ({ name: a.name ?? "Unknown" })))}
        {sub("Users with access", principalCols, shownAccess((a) => !isAdmin(a) && !isGroup(a)).map((a) => ({ name: a.name ?? "Unknown" })))}
        {sub("Groups with access", principalCols, shownAccess((a) => !isAdmin(a) && isGroup(a)).map((a) => ({ name: a.name ?? "Unknown" })))}
      </Gate>
    </ClassicPage>
  );
}
