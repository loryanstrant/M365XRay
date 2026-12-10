import { useEffect, useState, type ReactNode } from "react";
import { Link, useParams } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { PpAppItem, PpConnection, PpConnector, PpCustomConnector, PpEnvironmentDetail, PpFlowItem, PpMaker } from "../api/powerPlatform";
import { Mark } from "../components/AppBits";
import ChartCard from "../components/ChartCard";
import DataTable, { type Column } from "../components/DataTable";
import { Count, Dash, humanise, PersonLink } from "../components/InventoryBits";
import { fmtDate, fmtDateTime } from "../lib/format";
import { ConnectorList, StateMark, TierMark } from "./PowerPlatformPage";

// Environment 360: one Power Platform environment. API: /inventory/power-platform/environments/{id}.

function Prop({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-xs text-slate-500 dark:text-slate-400">{label}</dt>
      <dd className="mt-0.5 break-words text-sm text-slate-800 dark:text-slate-100">{children}</dd>
    </div>
  );
}

type ScalarRow = Record<string, string | number | boolean | null>;

/** Capacity is a JSON array of objects whose shape varies; show the scalar keys of each. */
function toScalarRows(capacity: unknown): ScalarRow[] {
  const list = Array.isArray(capacity) ? capacity : capacity && typeof capacity === "object" ? [capacity] : [];
  return list
    .filter((c): c is Record<string, unknown> => !!c && typeof c === "object")
    .map((c) => {
      const row: ScalarRow = {};
      for (const [k, v] of Object.entries(c)) {
        if (v === null || ["string", "number", "boolean"].includes(typeof v)) row[k] = v as string | number | boolean | null;
      }
      return row;
    });
}

function CapacityTable({ capacity }: { capacity: unknown }) {
  const rows = toScalarRows(capacity);
  const keys = [...new Set(rows.flatMap((r) => Object.keys(r)))];
  if (rows.length === 0 || keys.length === 0) {
    return <span className="text-slate-400 dark:text-slate-500">Not collected</span>;
  }
  const columns: Column<ScalarRow>[] = keys.map((k, i) => ({
    key: k,
    header: humanise(k),
    type: rows.every((r) => r[k] === null || typeof r[k] === "number") ? "number" : "text",
    accessor: (r) => (typeof r[k] === "boolean" ? String(r[k]) : (r[k] as string | number | null)),
    render: (r) => (r[k] === null || r[k] === undefined ? <Dash /> : typeof r[k] === "number" ? (r[k] as number).toLocaleString() : String(r[k])),
    ...(i === 0 ? {} : {}),
  }));
  return <DataTable columns={columns} rows={rows} getRowKey={(_, i) => i} toolbar={false} emptyMessage="No capacity recorded." />;
}

const appColumns: Column<PpAppItem>[] = [
  { key: "name", header: "App", accessor: (a) => a.display_name ?? a.id, render: (a) => <span className="font-medium">{a.display_name ?? a.id}</span> },
  { key: "type", header: "Type", filter: "select", accessor: (a) => a.app_type ?? "", render: (a) => a.app_type ?? <Dash /> },
  { key: "owner", header: "Owner", accessor: (a) => a.owner_name ?? a.owner_upn ?? "", render: (a) => <PersonLink objectId={a.owner_object_id} name={a.owner_name} upn={a.owner_upn} /> },
  { key: "connectors", header: "Connectors", type: "number", accessor: (a) => a.connector_count, render: (a) => <ConnectorList connectors={a.connectors} /> },
  { key: "premium", header: "Premium connector", filter: "select", accessor: (a) => (a.has_premium_connector ? "Yes" : "No"), render: (a) => (a.has_premium_connector ? <Mark mark="◆" word="Yes" tone="text-amber-700 dark:text-amber-400" /> : <Mark mark="○" word="No" tone="text-slate-600 dark:text-slate-300" />) },
  { key: "modified", header: "Modified", type: "date", accessor: (a) => a.last_modified_date_time, render: (a) => fmtDate(a.last_modified_date_time) },
];

const flowColumns: Column<PpFlowItem>[] = [
  { key: "name", header: "Flow", accessor: (f) => f.display_name ?? f.id, render: (f) => <span className="font-medium">{f.display_name ?? f.id}</span> },
  { key: "state", header: "State", filter: "select", accessor: (f) => f.state ?? "", render: (f) => <StateMark state={f.state} /> },
  { key: "trigger", header: "Trigger", filter: "select", accessor: (f) => f.trigger_type ?? "", render: (f) => f.trigger_type ?? <Dash /> },
  { key: "owner", header: "Owner", accessor: (f) => f.owner_name ?? f.owner_upn ?? "", render: (f) => <PersonLink objectId={f.owner_object_id} name={f.owner_name} upn={f.owner_upn} /> },
  { key: "connectors", header: "Connectors", type: "number", accessor: (f) => f.connector_count, render: (f) => <ConnectorList connectors={f.connectors} /> },
  { key: "modified", header: "Modified", type: "date", accessor: (f) => f.last_modified_date_time, render: (f) => fmtDate(f.last_modified_date_time) },
];

const connectionColumns: Column<PpConnection>[] = [
  { key: "name", header: "Connection", accessor: (c) => c.display_name ?? c.id, render: (c) => <span className="font-medium">{c.display_name ?? c.id}</span> },
  { key: "connector", header: "Connector", filter: "select", accessor: (c) => c.connector_name ?? c.connector_id ?? "", render: (c) => c.connector_name ?? c.connector_id ?? <Dash /> },
  { key: "creator", header: "Created by", accessor: (c) => c.created_by_name ?? c.created_by_upn ?? "", render: (c) => <PersonLink objectId={c.created_by_object_id} name={c.created_by_name} upn={c.created_by_upn} /> },
  { key: "status", header: "Status", filter: "select", accessor: (c) => c.status ?? "", render: (c) => <StateMark state={c.status} /> },
  { key: "created", header: "Created", type: "date", accessor: (c) => c.created_date_time, render: (c) => fmtDate(c.created_date_time) },
];

const makerColumns: Column<PpMaker>[] = [
  { key: "name", header: "Maker", accessor: (m) => m.name ?? m.upn ?? "", render: (m) => <PersonLink objectId={m.owner_object_id} name={m.name} upn={m.upn} /> },
  { key: "apps", header: "Apps", type: "number", align: "right", accessor: (m) => m.apps, render: (m) => m.apps.toLocaleString() },
  { key: "flows", header: "Flows", type: "number", align: "right", accessor: (m) => m.flows, render: (m) => m.flows.toLocaleString() },
];

const connectorColumns: Column<PpConnector>[] = [
  { key: "name", header: "Connector", accessor: (c) => c.connector_name ?? c.connector_id, render: (c) => <span className="font-medium">{c.connector_name ?? c.connector_id}</span> },
  { key: "tier", header: "Tier", filter: "select", accessor: (c) => (c.tier ? humanise(c.tier) : ""), render: (c) => <TierMark tier={c.tier} /> },
  { key: "apps", header: "Apps", type: "number", align: "right", accessor: (c) => c.app_count, render: (c) => c.app_count.toLocaleString() },
  { key: "flows", header: "Flows", type: "number", align: "right", accessor: (c) => c.flow_count, render: (c) => c.flow_count.toLocaleString() },
];

const customColumns: Column<PpCustomConnector>[] = [
  { key: "name", header: "Custom connector", accessor: (c) => c.display_name ?? c.id, render: (c) => <span className="font-medium">{c.display_name ?? c.id}</span> },
  { key: "publisher", header: "Publisher", filter: "select", accessor: (c) => c.publisher ?? "", render: (c) => c.publisher ?? <Dash /> },
  { key: "creator", header: "Created by", accessor: (c) => c.created_by_name ?? c.created_by_upn ?? "", render: (c) => <PersonLink objectId={c.created_by_object_id} name={c.created_by_name} upn={c.created_by_upn} /> },
  { key: "created", header: "Created", type: "date", accessor: (c) => c.created_date_time, render: (c) => fmtDate(c.created_date_time) },
  { key: "modified", header: "Modified", type: "date", accessor: (c) => c.last_modified_date_time, render: (c) => fmtDate(c.last_modified_date_time) },
];

function Section<T>({ title, columns, rows, getRowKey, empty }: { title: string; columns: Column<T>[]; rows: T[]; getRowKey: (r: T) => string; empty: string }) {
  return (
    <ChartCard title={title} size="section" flush subtitle={`${rows.length.toLocaleString()} ${rows.length === 1 ? "row" : "rows"}`}>
      <DataTable columns={columns} rows={rows} getRowKey={getRowKey} searchPlaceholder={`Search ${title.toLowerCase()}`} emptyMessage={empty} />
    </ChartCard>
  );
}

export default function PowerPlatformEnvironmentPage() {
  const { id = "" } = useParams();
  const [data, setData] = useState<PpEnvironmentDetail | null>(null);
  const [error, setError] = useState<{ status: number; text: string } | null>(null);

  useEffect(() => {
    let live = true;
    setData(null);
    setError(null);
    api<PpEnvironmentDetail>(`/inventory/power-platform/environments/${encodeURIComponent(id)}`)
      .then((d) => live && setData(d))
      .catch((e) => live && setError({ status: e instanceof ApiError ? e.status : 0, text: e instanceof Error ? e.message : "Couldn't load the environment" }));
    return () => {
      live = false;
    };
  }, [id]);

  if (error) {
    return (
      <div className="mx-auto max-w-3xl space-y-3">
        <h1 className="text-2xl font-bold">{error.status === 404 ? "Environment not found" : "Couldn't load this environment"}</h1>
        <p className="text-sm text-slate-600 dark:text-slate-300">{error.status === 404 ? "No Power Platform environment has this ID. It may have been deleted since the last scan." : error.text}</p>
        <Link to="/power-platform" className="inline-block text-sm font-medium text-brand-700 hover:underline dark:text-brand-300">
          Back to Power Platform
        </Link>
      </div>
    );
  }
  if (!data) return <div className="text-sm text-slate-500 dark:text-slate-400">Loading…</div>;

  const e = data.environment;

  return (
    <div className="mx-auto max-w-[1600px] space-y-6">
      <div>
        <Link to="/power-platform" className="text-sm font-medium text-brand-700 hover:underline dark:text-brand-300">
          Back to Power Platform
        </Link>
        <h1 className="mt-1 text-2xl font-bold">{e.display_name ?? e.id}</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">A Power Platform environment: its properties and capacity, and the apps, flows, connections and connectors inside it.</p>
      </div>

      <ChartCard title="Properties" size="section">
        <dl className="grid grid-cols-2 gap-4 md:grid-cols-4">
          <Prop label="Type">
            {e.type ?? <Dash />}
            {e.is_default && <span className="ml-1 text-xs text-slate-500 dark:text-slate-400">· default environment</span>}
          </Prop>
          <Prop label="State">
            <StateMark state={e.state} />
          </Prop>
          <Prop label="Region">{e.azure_region ?? e.geo ?? <Dash />}</Prop>
          <Prop label="Created">{e.created_date_time ? fmtDateTime(e.created_date_time) : <Dash />}</Prop>
          <Prop label="Dataverse">
            {e.has_dataverse === null ? (
              <span className="text-slate-400 dark:text-slate-500">Not collected</span>
            ) : e.has_dataverse ? (
              <Mark mark="●" word="Yes" tone="text-emerald-700 dark:text-emerald-400" />
            ) : (
              <Mark mark="○" word="No" tone="text-slate-600 dark:text-slate-300" />
            )}
          </Prop>
          <Prop label="Dataverse address">{e.dataverse_url ? <span className="break-all font-mono text-xs">{e.dataverse_url}</span> : <Dash />}</Prop>
          <Prop label="Security group">
            {e.security_group_id ? (
              <Link to={`/groups/${e.security_group_id}`} className="font-mono text-xs text-brand-700 hover:underline dark:text-brand-300">
                {e.security_group_id}
              </Link>
            ) : (
              <Dash />
            )}
          </Prop>
          <Prop label="Environment group">{e.environment_group_id ? <span className="font-mono text-xs">{e.environment_group_id}</span> : <Dash />}</Prop>
          <Prop label="Protection level">{e.protection_level ?? <Dash />}</Prop>
          <Prop label="Created by">{e.created_by_id ? <span className="font-mono text-xs">{e.created_by_id}</span> : <Dash />}</Prop>
          <Prop label="Apps">
            <Count value={e.app_count} />
          </Prop>
          <Prop label="Flows">
            <Count value={e.flow_count} />
          </Prop>
        </dl>
      </ChartCard>

      <ChartCard title="Capacity" size="section" flush subtitle="As reported by the environment">
        <CapacityTable capacity={e.capacity} />
      </ChartCard>

      <Section title="Apps" columns={appColumns} rows={data.apps} getRowKey={(a) => a.id} empty="No apps in this environment." />
      <Section title="Flows" columns={flowColumns} rows={data.flows} getRowKey={(f) => f.id} empty="No flows in this environment." />
      <Section title="Connections" columns={connectionColumns} rows={data.connections} getRowKey={(c) => c.id} empty="No connections in this environment." />
      <Section title="Makers" columns={makerColumns} rows={data.makers} getRowKey={(m) => m.owner_object_id ?? m.upn ?? m.name ?? "none"} empty="No makers found in this environment." />
      <Section title="Connectors used" columns={connectorColumns} rows={data.connectors} getRowKey={(c) => c.connector_id} empty="No connectors are used in this environment." />
      <Section title="Custom connectors" columns={customColumns} rows={data.custom_connectors} getRowKey={(c) => c.id} empty="No custom connectors in this environment." />
    </div>
  );
}
