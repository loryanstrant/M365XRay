import { useEffect, useMemo, useState, type ReactNode } from "react";
import { Link, useParams } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { PbiAccessRow, PbiConcern, PbiWidelySharedRow, PbiWorkspaceDataSource, PbiWorkspaceDetail, PbiWorkspaceItem } from "../api/powerBi";
import { useAuth } from "../auth/AuthContext";
import { Mark } from "../components/AppBits";
import ChartCard from "../components/ChartCard";
import DataTable, { type Column } from "../components/DataTable";
import { Count, Dash, humanise, PersonLink } from "../components/InventoryBits";
import ServerList from "../components/ServerList";
import SeverityMark from "../components/SeverityMark";
import { fmtDate, fmtDateTime } from "../lib/format";
import { ACCESS_COLUMNS, DataSourceDetails, SHARED_COLUMNS } from "./PowerBiPage";

// Workspace 360: one Power BI workspace. API: /inventory/powerbi/workspaces/{id}.

function Prop({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-xs text-slate-500 dark:text-slate-400">{label}</dt>
      <dd className="mt-0.5 text-sm text-slate-800 dark:text-slate-100">{children}</dd>
    </div>
  );
}

export default function PowerBiWorkspacePage() {
  const { id = "" } = useParams();
  const { user } = useAuth();
  const isAdmin = !!user?.is_admin;
  const [data, setData] = useState<PbiWorkspaceDetail | null>(null);
  const [error, setError] = useState<{ status: number; text: string } | null>(null);
  const [accessExt, setAccessExt] = useState<Record<string, string>>({ workspace_id: id, scope: "workspace" });
  const [itemExt, setItemExt] = useState<Record<string, string>>({ workspace_id: id, scope: "item" });
  const [sharedExt, setSharedExt] = useState<Record<string, string>>({ workspace_id: id });

  useEffect(() => {
    let live = true;
    setData(null);
    setError(null);
    api<PbiWorkspaceDetail>(`/inventory/powerbi/workspaces/${encodeURIComponent(id)}`)
      .then((d) => live && setData(d))
      .catch((e) => live && setError({ status: e instanceof ApiError ? e.status : 0, text: e instanceof Error ? e.message : "Couldn't load the workspace" }));
    return () => {
      live = false;
    };
  }, [id]);

  useEffect(() => {
    setAccessExt({ workspace_id: id, scope: "workspace" });
    setItemExt({ workspace_id: id, scope: "item" });
    setSharedExt({ workspace_id: id });
  }, [id]);

  const sourceById = useMemo(() => new Map((data?.data_sources ?? []).map((s) => [s.id, s])), [data]);

  const concerns: PbiConcern[] = useMemo(() => {
    if (!data) return [];
    const list = [...data.concerns];
    if (data.workspace.admins === 0 && !list.some((c) => /admin/i.test(c.check_id))) {
      list.push({ check_id: "powerbi_workspace_without_admin", title: "Workspace has no admin user", severity: "medium", detail: "Nobody holds the Admin role here, so nobody can manage who has access." });
    }
    return list;
  }, [data]);

  if (error) {
    return (
      <div className="mx-auto max-w-3xl space-y-3">
        <h1 className="text-2xl font-bold">{error.status === 404 ? "Workspace not found" : "Couldn't load this workspace"}</h1>
        <p className="text-sm text-slate-600 dark:text-slate-300">
          {error.status === 404 ? "No Power BI workspace has this ID. It may have been deleted since the last scan." : error.text}
        </p>
        <Link to="/power-bi" className="inline-block text-sm font-medium text-brand-700 hover:underline dark:text-brand-300">
          Back to Power BI
        </Link>
      </div>
    );
  }
  if (!data) return <div className="text-sm text-slate-500 dark:text-slate-400">Loading…</div>;

  const w = data.workspace;

  const itemColumns: Column<PbiWorkspaceItem>[] = [
    { key: "name", header: "Item", accessor: (i) => i.name ?? i.id, render: (i) => <span className="font-medium">{i.name ?? i.id}</span> },
    { key: "type", header: "Type", filter: "select", accessor: (i) => humanise(i.item_type) },
    {
      key: "model",
      header: "Semantic model",
      accessor: (i) => i.dataset_name ?? "",
      render: (i) => (i.item_type === "report" ? i.dataset_name ?? <span className="text-slate-400 dark:text-slate-500">None found</span> : <Dash />),
    },
    {
      key: "sources",
      header: "Data sources",
      type: "number",
      accessor: (i) => i.datasource_ids.length,
      render: (i) =>
        i.datasource_ids.length === 0 ? (
          <Dash />
        ) : (
          <div className="space-y-0.5 text-xs">
            {i.datasource_ids.map((sid) => (
              <div key={sid}>{sourceById.get(sid)?.datasource_type ?? sid}</div>
            ))}
          </div>
        ),
    },
    { key: "owner", header: "Owner", accessor: (i) => i.owner ?? "", render: (i) => <PersonLink objectId={i.owner_object_id} name={i.owner} /> },
    { key: "endorsement", header: "Endorsement", filter: "select", accessor: (i) => i.endorsement ?? "", render: (i) => i.endorsement ?? <Dash /> },
    { key: "modified", header: "Modified", type: "date", accessor: (i) => i.modified_date_time, render: (i) => fmtDate(i.modified_date_time) },
  ];

  const sourceColumns: Column<PbiWorkspaceDataSource>[] = [
    { key: "type", header: "Type", accessor: (s) => s.datasource_type ?? "", render: (s) => <span className="font-medium">{s.datasource_type ?? "—"}</span> },
    { key: "details", header: "Connection", render: (s) => <DataSourceDetails details={s.connection_details} /> },
    { key: "gateway", header: "Gateway", accessor: (s) => s.gateway_id ?? "", render: (s) => (s.gateway_id ? <span className="font-mono text-xs">{s.gateway_id}</span> : "None (cloud)") },
    {
      key: "state",
      header: "Configuration",
      filter: "select",
      accessor: (s) => (s.misconfigured === null ? "Not collected" : s.misconfigured ? "Misconfigured" : "OK"),
      render: (s) =>
        s.misconfigured === null ? (
          <span className="text-slate-400 dark:text-slate-500">Not collected</span>
        ) : s.misconfigured ? (
          <Mark mark="▲" word="Misconfigured" tone="text-red-700 dark:text-red-400" />
        ) : (
          <Mark mark="●" word="OK" tone="text-emerald-700 dark:text-emerald-400" />
        ),
    },
  ];

  const accessColumns = ACCESS_COLUMNS.filter((c) => c.key !== "workspace" && c.key !== "item" && c.key !== "itype");
  const itemAccessColumns = ACCESS_COLUMNS.filter((c) => c.key !== "workspace");
  const sharedColumns = SHARED_COLUMNS.filter((c) => c.key !== "workspace");

  return (
    <div className="mx-auto max-w-[1600px] space-y-6">
      <div>
        <Link to="/power-bi" className="text-sm font-medium text-brand-700 hover:underline dark:text-brand-300">
          Back to Power BI
        </Link>
        <h1 className="mt-1 text-2xl font-bold">{w.name ?? w.id}</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">A Power BI workspace: its properties, who can reach it, what it holds and what needs attention.</p>
      </div>

      <ChartCard title="Concerns" size="section" subtitle="Worked out from this workspace's data">
        {concerns.length === 0 ? (
          <Mark mark="●" word="Nothing to flag for this workspace" tone="text-emerald-700 dark:text-emerald-400" />
        ) : (
          <ul className="space-y-2">
            {concerns.map((c) => (
              <li key={c.check_id} className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5 text-sm">
                <SeverityMark severity={c.severity} />
                <span className="font-medium">{c.title}</span>
                {c.detail && <span className="text-slate-500 dark:text-slate-400">{c.detail}</span>}
              </li>
            ))}
          </ul>
        )}
      </ChartCard>

      <ChartCard title="Properties" size="section" subtitle={w.scanned_at ? `Scanned ${fmtDateTime(w.scanned_at)}` : undefined}>
        <dl className="grid grid-cols-2 gap-4 md:grid-cols-4">
          <Prop label="Type">{w.type ?? <Dash />}</Prop>
          <Prop label="State">{w.state ?? <Dash />}</Prop>
          <Prop label="Owner">
            <PersonLink objectId={w.owner_object_id} name={w.owner} />
          </Prop>
          <Prop label="Capacity">
            {w.is_on_dedicated_capacity === null ? (
              <span className="text-slate-400 dark:text-slate-500">Not collected</span>
            ) : w.is_on_dedicated_capacity ? (
              <>Dedicated{w.capacity_id ? <span className="ml-1 font-mono text-xs">{w.capacity_id}</span> : null}</>
            ) : (
              "Shared"
            )}
          </Prop>
          <Prop label="Users">
            <Count value={w.users} />
          </Prop>
          <Prop label="Admins">{w.admins === 0 ? <Mark mark="▲" word="No admin" tone="text-red-700 dark:text-red-400" /> : <Count value={w.admins} />}</Prop>
          <Prop label="Reports">
            <Count value={w.reports} />
          </Prop>
          <Prop label="Semantic models">
            <Count value={w.semantic_models} />
          </Prop>
          <Prop label="Dataflows">
            <Count value={w.dataflows} />
          </Prop>
          <Prop label="Dashboards">
            <Count value={w.dashboards} />
          </Prop>
          <Prop label="Workbooks">
            <Count value={w.workbooks} />
          </Prop>
          <Prop label="Apps">
            <Count value={w.apps} />
          </Prop>
          {w.description && (
            <div className="col-span-2 md:col-span-4">
              <Prop label="Description">{w.description}</Prop>
            </div>
          )}
        </dl>
      </ChartCard>

      <ChartCard title="Items" size="section" flush subtitle={`${data.items.length.toLocaleString()} items`}>
        <DataTable columns={itemColumns} rows={data.items} getRowKey={(i) => i.id} searchPlaceholder="Search items" emptyMessage="This workspace holds no items." />
      </ChartCard>

      <ChartCard title="Data sources" size="section" flush subtitle={`${data.data_sources.length.toLocaleString()} data sources`}>
        <DataTable columns={sourceColumns} rows={data.data_sources} getRowKey={(s) => s.id} searchPlaceholder="Search data sources" emptyMessage="No data sources found for this workspace." />
      </ChartCard>

      {isAdmin && (
        <>
          <ChartCard title="Access" size="section" flush subtitle="Users and groups with a role on the workspace. Sorted by access right, then choose a column to re-sort.">
            <ServerList<PbiAccessRow>
              endpoint="/inventory/powerbi/access"
              external={accessExt}
              onClear={() => setAccessExt({ workspace_id: id, scope: "workspace" })}
              columns={accessColumns}
              rowKey={(r) => `${r.object_id ?? r.identifier}|${r.access_right}`}
              defaultSort="access_right"
              searchPlaceholder="Name or email"
              emptyMessage="No workspace access collected."
              filters={[
                { key: "access_right", label: "Role", options: [["Admin", "Admin"], ["Member", "Member"], ["Contributor", "Contributor"], ["Viewer", "Viewer"]] },
                { key: "principal_type", label: "Kind", options: [["User", "User"], ["Group", "Group"], ["App", "App"]] },
                { key: "unresolved", label: "Entra ID match", options: [["yes", "Not matched"]] },
              ]}
            />
          </ChartCard>

          <ChartCard title="Item permissions" size="section" flush subtitle="Access granted on single items in this workspace">
            <ServerList<PbiAccessRow>
              endpoint="/inventory/powerbi/access"
              external={itemExt}
              onClear={() => setItemExt({ workspace_id: id, scope: "item" })}
              columns={itemAccessColumns}
              rowKey={(r) => `${r.item_id}|${r.object_id ?? r.identifier}|${r.access_right}`}
              defaultSort="item"
              searchPlaceholder="Name, email or item"
              emptyMessage="No item permissions collected."
              filters={[
                { key: "principal_type", label: "Kind", options: [["User", "User"], ["Group", "Group"], ["App", "App"]] },
                { key: "unresolved", label: "Entra ID match", options: [["yes", "Not matched"]] },
              ]}
            />
          </ChartCard>

          <ChartCard title="Widely shared items" size="section" flush subtitle="Items here shared with the whole organisation or published to the web">
            <ServerList<PbiWidelySharedRow>
              endpoint="/inventory/powerbi/widely-shared"
              external={sharedExt}
              onClear={() => setSharedExt({ workspace_id: id })}
              columns={sharedColumns}
              rowKey={(s) => `${s.artifact_id}|${s.share_kind}|${s.sharer_object_id ?? s.sharer_email}`}
              defaultSort="name"
              searchPlaceholder="Item or sharer"
              emptyMessage="Nothing in this workspace is shared widely."
              filters={[{ key: "share_kind", label: "Shared", options: [["published_to_web", "Published to the web"], ["org_link", "Organisation-wide link"]] }]}
            />
          </ChartCard>
        </>
      )}
    </div>
  );
}
