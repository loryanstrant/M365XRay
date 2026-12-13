import { useEffect, useMemo, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type {
  PpConnection,
  PpConnector,
  PpConnectorRef,
  PpCustomConnector,
  PpDlpConnector,
  PpDlpDetail,
  PpDlpPolicy,
  PpEnvironment,
  PpItem,
  PpList,
  PpMakerList,
  PpSummary,
} from "../api/powerPlatform";
import { Mark } from "../components/AppBits";
import ChartCard from "../components/ChartCard";
import CollectorNoData from "../components/CollectorNoData";
import DataTable, { type Column } from "../components/DataTable";
import { BarChartCard, Count, Dash, DonutChartCard, humanise, PersonLink, TabBar, type ChartRow } from "../components/InventoryBits";
import KpiCard from "../components/KpiCard";
import PersonFilterChip from "../components/PersonFilterChip";
import ServerList, { type ServerColumn } from "../components/ServerList";
import { fmtDate } from "../lib/format";

// Power Platform adoption (docs/plan/pages-and-charts.md, Power Platform & Power BI). API: /inventory/power-platform.

const API = "/inventory/power-platform";

type TabId = "environments" | "items" | "connections" | "connectors" | "custom" | "dlp";
const TABS: { id: TabId; label: string }[] = [
  { id: "environments", label: "Environments" },
  { id: "items", label: "Apps and flows" },
  { id: "connections", label: "Connections" },
  { id: "connectors", label: "Connectors" },
  { id: "custom", label: "Custom connectors" },
  { id: "dlp", label: "DLP policies" },
];
// URL parameters that pre-set a filter on a tab.
const FILTER_PARAMS = ["type", "kind", "state", "connector", "premium", "tier", "environment_id", "owner", "connector_id", "creator", "status"];

/** The security group of an environment, linked to Group / Team 360 when it is in the Entra ID inventory. */
export function SecurityGroupLink({ id, name, resolved }: { id: string | null; name?: string | null; resolved?: boolean }) {
  if (!id) return <Dash />;
  if (resolved === false) {
    return (
      <span className="text-slate-600 dark:text-slate-300">
        <span className="break-all font-mono text-xs">{id}</span> <span className="text-xs text-amber-700 dark:text-amber-400">(not matched)</span>
      </span>
    );
  }
  return (
    <Link to={`/groups/${id}`} className="text-brand-700 hover:underline dark:text-brand-300" title={id}>
      {name ?? id}
    </Link>
  );
}

/** Who owns an app or flow: matched people link to User 360; others are shown as the service gave them. */
export function ownerProps(i: { owner_object_id: string | null; owner_name: string | null; owner_upn: string | null; owner_id?: string | null }) {
  return { objectId: i.owner_object_id, name: i.owner_name ?? (i.owner_upn ? null : i.owner_id ?? null), upn: i.owner_upn };
}

export function EnvLink({ id, name }: { id: string | null; name: string | null }) {
  if (!id) return <Dash />;
  return (
    <Link to={`/power-platform/environments/${id}`} className="font-medium text-brand-700 hover:underline dark:text-brand-300">
      {name ?? id}
    </Link>
  );
}

export function TierMark({ tier }: { tier: string | null }) {
  const t = (tier ?? "").toLowerCase();
  if (t === "premium") return <Mark mark="◆" word="Premium" tone="text-amber-700 dark:text-amber-400" />;
  if (!t) return <span className="text-slate-400 dark:text-slate-500">Not collected</span>;
  return <Mark mark="○" word={humanise(t)} tone="text-slate-600 dark:text-slate-300" />;
}

export function StateMark({ state }: { state: string | null }) {
  if (!state) return <Dash />;
  const s = state.toLowerCase();
  if (s.includes("suspend") || s.includes("stop")) return <Mark mark="▲" word={state} tone="text-amber-700 dark:text-amber-400" />;
  if (s.includes("start") || s.includes("ready") || s.includes("running") || s.includes("connected") || s.includes("enabled")) {
    return <Mark mark="●" word={state} tone="text-emerald-700 dark:text-emerald-400" />;
  }
  if (s.includes("error") || s.includes("fail")) return <Mark mark="✕" word={state} tone="text-red-700 dark:text-red-400" />;
  return <Mark mark="◇" word={state} tone="text-slate-600 dark:text-slate-300" />;
}

export function ConnectorList({ connectors }: { connectors: PpConnectorRef[] }) {
  if (connectors.length === 0) return <Dash />;
  return (
    <div className="space-y-0.5 text-xs">
      {connectors.slice(0, 3).map((c) => (
        <div key={c.id}>
          <span aria-hidden>{(c.tier ?? "").toLowerCase() === "premium" ? "◆ " : "○ "}</span>
          {c.name ?? c.id}
          <span className="sr-only">{(c.tier ?? "").toLowerCase() === "premium" ? " (premium)" : " (standard)"}</span>
        </div>
      ))}
      {connectors.length > 3 && <div className="text-slate-400 dark:text-slate-500">+{connectors.length - 3} more</div>}
    </div>
  );
}

export const ENV_TYPE_WORD: Record<string, string> = {
  AllEnvironments: "All environments",
  OnlyEnvironments: "Only some environments",
  ExceptEnvironments: "All except some",
};

const ENV_COLUMNS: ServerColumn<PpEnvironment>[] = [
  { key: "name", header: "Environment", sort: "name", render: (e) => <EnvLink id={e.id} name={e.display_name} /> },
  {
    key: "type",
    header: "Type",
    sort: "type",
    render: (e) => (
      <>
        {e.type ?? "—"}
        {e.is_default && <span className="ml-1 text-xs text-slate-500 dark:text-slate-400">· default</span>}
      </>
    ),
  },
  { key: "state", header: "State", render: (e) => <StateMark state={e.state} /> },
  { key: "region", header: "Region", sort: "region", render: (e) => e.azure_region ?? e.geo ?? "—" },
  { key: "dataverse", header: "Dataverse", render: (e) => (e.has_dataverse === null ? <span className="text-slate-400 dark:text-slate-500">Not collected</span> : e.has_dataverse ? <Mark mark="●" word="Yes" tone="text-emerald-700 dark:text-emerald-400" /> : <Mark mark="○" word="No" tone="text-slate-600 dark:text-slate-300" />) },
  {
    key: "group",
    header: "Security group",
    render: (e) => <SecurityGroupLink id={e.security_group_id} name={e.security_group_name} resolved={e.security_group_resolved} />,
  },
  { key: "apps", header: "Apps", render: (e) => <Count value={e.app_count} /> },
  { key: "flows", header: "Flows", render: (e) => <Count value={e.flow_count} /> },
  { key: "created", header: "Created", sort: "created", firstDir: "desc", render: (e) => fmtDate(e.created_date_time) },
];

const CONNECTOR_PILL = "text-brand-700 hover:underline dark:text-brand-300";

const CONN_COLUMNS: ServerColumn<PpConnection>[] = [
  { key: "name", header: "Connection", sort: "name", render: (c) => <span className="font-medium">{c.display_name ?? c.id}</span> },
  { key: "connector", header: "Connector", sort: "connector", render: (c) => c.connector_name ?? c.connector_id ?? "—" },
  { key: "environment", header: "Environment", sort: "environment", render: (c) => <EnvLink id={c.environment_id} name={c.environment_name} /> },
  { key: "creator", header: "Created by", sort: "creator", render: (c) => <PersonLink objectId={c.created_by_object_id} name={c.created_by_name} upn={c.created_by_upn ?? c.created_by_id} /> },
  { key: "status", header: "Status", sort: "status", render: (c) => <StateMark state={c.status} /> },
  { key: "created", header: "Created", sort: "created", firstDir: "desc", render: (c) => fmtDate(c.created_date_time) },
];

const CUSTOM_COLUMNS: ServerColumn<PpCustomConnector>[] = [
  {
    key: "name",
    header: "Custom connector",
    sort: "name",
    render: (c) => (
      <>
        <span className="font-medium">{c.display_name ?? c.id}</span>
        {c.description && <div className="max-w-xs truncate text-xs text-slate-400 dark:text-slate-500">{c.description}</div>}
      </>
    ),
  },
  { key: "environment", header: "Environment", sort: "environment", render: (c) => <EnvLink id={c.environment_id} name={c.environment_name} /> },
  { key: "publisher", header: "Publisher", sort: "publisher", render: (c) => c.publisher ?? "—" },
  { key: "creator", header: "Created by", sort: "creator", render: (c) => <PersonLink objectId={c.created_by_object_id} name={c.created_by_name} upn={c.created_by_upn} /> },
  { key: "created", header: "Created", sort: "created", firstDir: "desc", render: (c) => fmtDate(c.created_date_time) },
  { key: "modified", header: "Modified", sort: "modified", firstDir: "desc", render: (c) => fmtDate(c.last_modified_date_time) },
];

const GROUP_LABEL: { key: "business" | "non_business" | "blocked"; label: string; mark: string; tone: string }[] = [
  { key: "business", label: "Business", mark: "●", tone: "text-emerald-700 dark:text-emerald-400" },
  { key: "non_business", label: "Non-business", mark: "◆", tone: "text-amber-700 dark:text-amber-400" },
  { key: "blocked", label: "Blocked", mark: "✕", tone: "text-red-700 dark:text-red-400" },
];

const DLP_CONNECTOR_COLUMNS: Column<PpDlpConnector>[] = [
  { key: "name", header: "Connector", accessor: (c) => c.name ?? c.id, render: (c) => <span className="font-medium">{c.name ?? c.id}</span> },
  { key: "type", header: "Type", filter: "select", accessor: (c) => c.type ?? "", render: (c) => c.type ?? "—" },
  { key: "id", header: "ID", accessor: (c) => c.id, render: (c) => <span className="break-all font-mono text-xs">{c.id}</span> },
];

function DlpDetail({ id, onClose }: { id: string; onClose: () => void }) {
  const [data, setData] = useState<PpDlpDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    setData(null);
    setError(null);
    api<PpDlpDetail>(`${API}/dlp-policies/${encodeURIComponent(id)}`)
      .then((d) => live && setData(d))
      .catch((e) => live && setError(e instanceof ApiError && e.status === 404 ? "This policy no longer exists." : e instanceof Error ? e.message : "Couldn't load the policy"));
    return () => {
      live = false;
    };
  }, [id]);
  return (
    <ChartCard
      title={data?.policy.display_name ?? "DLP policy"}
      size="section"
      subtitle={data ? `${data.policy.scope === "tenant" ? "Tenant-wide" : "Environment"} policy` : undefined}
      action={
        <button type="button" className="btn-secondary" onClick={onClose}>
          Close details
        </button>
      }
    >
      {error && <p className="text-sm text-red-700 dark:text-red-400">{error}</p>}
      {!data && !error && <p className="text-sm text-slate-500 dark:text-slate-400">Loading…</p>}
      {data && (
        <div className="space-y-5">
          <p className="text-sm text-slate-600 dark:text-slate-300">
            {data.policy.environment_type ? ENV_TYPE_WORD[data.policy.environment_type] ?? data.policy.environment_type : "Environment scope not collected"}
            {data.environments.length > 0 && ": "}
            {data.environments.map((e, i) => (
              <span key={e.id}>
                {i > 0 && ", "}
                <EnvLink id={e.id} name={e.name} />
              </span>
            ))}
          </p>
          {GROUP_LABEL.map((g) => (
            <div key={g.key}>
              <h3 className={`mb-1 text-sm font-semibold ${g.tone}`}>
                <span aria-hidden>{g.mark} </span>
                {g.label} ({data.connector_groups[g.key].length.toLocaleString()})
              </h3>
              <DataTable
                columns={DLP_CONNECTOR_COLUMNS}
                rows={data.connector_groups[g.key]}
                getRowKey={(c) => c.id}
                searchPlaceholder={`Search ${g.label.toLowerCase()} connectors`}
                emptyMessage={`No connectors are classed as ${g.label.toLowerCase()}.`}
              />
            </div>
          ))}
        </div>
      )}
    </ChartCard>
  );
}

function stateWord(s: string | null) {
  return s ?? "—";
}

export default function PowerPlatformPage() {
  const [params, setParams] = useSearchParams();
  const [showCharts, setShowCharts] = useState(() => !params.has("tab"));
  const [summary, setSummary] = useState<PpSummary | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [topConnectors, setTopConnectors] = useState<PpConnector[]>([]);
  const [lists, setLists] = useState<{ envTypes: string[]; states: string[] }>({ envTypes: [], states: [] });
  // Options for the environment, owner and connector filters.
  const [envOptions, setEnvOptions] = useState<[string, string][]>([]);
  const [ownerOptions, setOwnerOptions] = useState<[string, string][]>([]);
  const [connectorOptions, setConnectorOptions] = useState<[string, string][]>([]);

  useEffect(() => {
    let live = true;
    api<PpList<PpEnvironment>>(`${API}/environments?sort=name&order=asc&page_size=200`)
      .then((d) => live && setEnvOptions(d.items.map((e) => [e.id, e.display_name ?? e.id] as [string, string])))
      .catch(() => undefined);
    api<PpList<PpConnector>>(`${API}/connectors?sort=name&order=asc&page_size=200`)
      .then((d) => live && setConnectorOptions(d.items.map((c) => [c.connector_id, c.connector_name ?? c.connector_id] as [string, string])))
      .catch(() => undefined);
    api<PpMakerList>(`${API}/makers`)
      .then((d) =>
        live &&
        setOwnerOptions(
          d.items
            .filter((m) => m.owner_object_id)
            .slice(0, 200)
            .map((m) => [m.owner_object_id as string, m.name ?? m.upn ?? (m.owner_object_id as string)] as [string, string]),
        ),
      )
      .catch(() => undefined);
    api<PpSummary>(`${API}/summary`)
      .then((d) => live && setSummary(d))
      .catch((e) => live && setError(e instanceof ApiError && e.status === 403 ? "Power Platform is for administrators and adoption viewers." : e instanceof Error ? e.message : "Couldn't load Power Platform"));
    api<PpList<PpConnector>>(`${API}/connectors?sort=apps&order=desc&page_size=10`)
      .then((d) => live && setTopConnectors(d.items))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, []);

  const requested = params.get("tab") as TabId | null;
  const tab: TabId = TABS.some((t) => t.id === requested) ? (requested as TabId) : "environments";
  const policyId = params.get("policy");

  const go = (id: TabId, extra?: Record<string, string>) =>
    setParams(
      (p) => {
        const n = new URLSearchParams(p);
        n.set("tab", id);
        n.delete("policy");
        for (const k of FILTER_PARAMS) n.delete(k);
        for (const [k, v] of Object.entries(extra ?? {})) n.set(k, v);
        return n;
      },
      { replace: true },
    );
  const openPolicy = (id: string | null) =>
    setParams(
      (p) => {
        const n = new URLSearchParams(p);
        if (id) n.set("policy", id);
        else n.delete("policy");
        return n;
      },
      { replace: true },
    );

  const pick = (k: string) => params.get(k);
  const envExternal = useMemo(() => (pick("type") ? { type: pick("type") as string } : undefined), [params]); // eslint-disable-line react-hooks/exhaustive-deps
  const itemsExternal = useMemo(() => {
    const e: Record<string, string> = {};
    for (const k of ["kind", "state", "connector", "premium", "environment_id", "owner"]) {
      const v = params.get(k);
      if (v) e[k] = v;
    }
    return Object.keys(e).length ? e : undefined;
  }, [params]);
  const connectionsExternal = useMemo(() => {
    const e: Record<string, string> = {};
    for (const k of ["environment_id", "connector_id", "creator", "status"]) {
      const v = params.get(k);
      if (v) e[k] = v;
    }
    return Object.keys(e).length ? e : undefined;
  }, [params]);
  const connectorExternal = useMemo(() => (pick("tier") ? { tier: pick("tier") as string } : undefined), [params]); // eslint-disable-line react-hooks/exhaustive-deps

  const fr = summary?.freshness;
  const stoppedState = Object.keys(summary?.flows_by_state ?? {}).filter((s) => /stop|suspend/i.test(s));

  const envRows: ChartRow[] = Object.entries(summary?.environments_by_type ?? {})
    .filter(([, n]) => n > 0)
    .sort((a, b) => b[1] - a[1])
    .map(([k, n]) => ({ key: k, name: k, values: [n], onPick: () => go("environments", { type: k }) }));
  const topEnvRows: ChartRow[] = (summary?.top_environments ?? []).map((e) => ({
    key: e.id,
    name: e.name ?? e.id,
    values: [e.apps, e.flows],
    href: `/power-platform/environments/${e.id}`,
  }));
  const makerRows: ChartRow[] = (summary?.top_makers ?? []).map((m, i) => ({
    key: `${m.owner_object_id ?? m.upn ?? m.name ?? "none"}:${i}`,
    name: m.name ?? m.upn ?? m.owner_id ?? m.owner_object_id ?? "Unknown maker",
    values: [m.apps, m.flows],
    href: m.owner_object_id ? `/users/${m.owner_object_id}` : undefined,
  }));
  const stateRows: ChartRow[] = Object.entries(summary?.flows_by_state ?? {})
    .filter(([, n]) => n > 0)
    .sort((a, b) => b[1] - a[1])
    .map(([k, n]) => ({ key: k, name: humanise(k), values: [n], onPick: () => go("items", { kind: "flow", state: k }) }));
  const connectorRows: ChartRow[] = topConnectors.map((c) => ({
    key: c.connector_id,
    name: c.connector_name ?? c.connector_id,
    values: [c.app_count, c.flow_count],
    onPick: () => go("items", { connector: c.connector_id }),
  }));

  const itemColumns: ServerColumn<PpItem>[] = [
    {
      key: "name",
      header: "Name",
      sort: "name",
      render: (i) => (
        <>
          <span className="font-medium">{i.display_name ?? i.id}</span>
          {i.app_type && <div className="text-xs text-slate-400 dark:text-slate-500">{i.app_type}</div>}
        </>
      ),
    },
    { key: "kind", header: "Kind", sort: "kind", render: (i) => (i.kind === "app" ? <Mark mark="▣" word="App" tone="text-brand-700 dark:text-brand-300" /> : <Mark mark="◆" word="Flow" tone="text-slate-600 dark:text-slate-300" />) },
    { key: "state", header: "State", render: (i) => (i.kind === "flow" ? <StateMark state={i.state} /> : <Dash />) },
    { key: "environment", header: "Environment", sort: "environment", render: (i) => <EnvLink id={i.environment_id} name={i.environment_name} /> },
    { key: "owner", header: "Owner", sort: "owner", render: (i) => <PersonLink {...ownerProps(i)} /> },
    {
      key: "connectors",
      header: "Connectors",
      sort: "connectors",
      firstDir: "desc",
      render: (i) => (
        <>
          <ConnectorList connectors={i.connectors} />
          {i.has_premium_connector && <div className="mt-0.5 text-xs text-amber-700 dark:text-amber-400">◆ Uses a premium connector</div>}
        </>
      ),
    },
    { key: "created", header: "Created", sort: "created", firstDir: "desc", render: (i) => fmtDate(i.created_date_time) },
    { key: "modified", header: "Modified", sort: "modified", firstDir: "desc", render: (i) => fmtDate(i.last_modified_date_time) },
  ];

  const connectorColumns: ServerColumn<PpConnector>[] = [
    {
      key: "name",
      header: "Connector",
      sort: "name",
      render: (c) => (
        <button type="button" className={`text-left font-medium ${CONNECTOR_PILL}`} onClick={() => go("items", { connector: c.connector_id })} title="List the apps and flows that use it">
          {c.connector_name ?? c.connector_id}
        </button>
      ),
    },
    { key: "tier", header: "Tier", sort: "tier", render: (c) => <TierMark tier={c.tier} /> },
    { key: "apps", header: "Apps", sort: "apps", firstDir: "desc", render: (c) => c.app_count.toLocaleString() },
    { key: "flows", header: "Flows", sort: "flows", firstDir: "desc", render: (c) => c.flow_count.toLocaleString() },
  ];

  const dlpColumns: ServerColumn<PpDlpPolicy>[] = [
    {
      key: "name",
      header: "Policy",
      sort: "name",
      render: (p) => (
        <button
          type="button"
          aria-expanded={policyId === p.id}
          className={`text-left font-medium ${CONNECTOR_PILL}`}
          onClick={() => openPolicy(policyId === p.id ? null : p.id)}
        >
          <span aria-hidden>{policyId === p.id ? "▾ " : "▸ "}</span>
          {p.display_name ?? p.id}
          <span className="sr-only">{policyId === p.id ? " (hide connector groups)" : " (show connector groups)"}</span>
        </button>
      ),
    },
    { key: "scope", header: "Scope", render: (p) => (p.scope === "tenant" ? "Tenant-wide" : p.scope === "environment" ? "Environment" : p.scope ?? "—") },
    {
      key: "envs",
      header: "Environments",
      sort: "environments",
      firstDir: "desc",
      render: (p) => (
        <>
          {p.environment_type ? ENV_TYPE_WORD[p.environment_type] ?? p.environment_type : "—"}
          {p.environment_count !== null && p.environment_type !== "AllEnvironments" && <div className="text-xs text-slate-400 dark:text-slate-500">{p.environment_count.toLocaleString()} listed</div>}
        </>
      ),
    },
    { key: "business", header: "Business", sort: "business", firstDir: "desc", render: (p) => p.business_count.toLocaleString() },
    { key: "non_business", header: "Non-business", sort: "non_business", firstDir: "desc", render: (p) => p.non_business_count.toLocaleString() },
    { key: "blocked", header: "Blocked", sort: "blocked", firstDir: "desc", render: (p) => p.blocked_count.toLocaleString() },
    { key: "default", header: "Unlisted connectors", render: (p) => (p.default_classification ? humanise(p.default_classification) : <span className="text-slate-400 dark:text-slate-500">Not collected</span>) },
    { key: "modified", header: "Modified", sort: "modified", firstDir: "desc", render: (p) => fmtDate(p.last_modified_date_time) },
    { key: "created", header: "Created", sort: "created", firstDir: "desc", render: (p) => fmtDate(p.created_date_time) },
  ];

  const kpiLink = (label: string, onClick: () => void): ReactNode => (
    <button type="button" className="text-xs font-medium text-brand-700 hover:underline dark:text-brand-300" onClick={onClick}>
      {label}
    </button>
  );

  return (
    <div className="mx-auto max-w-[1600px] space-y-6">
      <div>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h1 className="text-2xl font-bold">Power Platform</h1>
          {summary && (
            <button type="button" className="btn-secondary" aria-expanded={showCharts} onClick={() => setShowCharts((show) => !show)}>
              {showCharts ? "Hide charts" : "Show charts"}
            </button>
          )}
        </div>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Explore environments, apps and flows, their makers, connectors and data loss prevention policies.
        </p>
      </div>

      {error && <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{error}</div>}

      {summary && (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
            <KpiCard label="Environments" value={summary.environments.toLocaleString()} footer={kpiLink("Show the list", () => go("environments"))} />
            <KpiCard label="Apps" value={summary.apps.toLocaleString()} footer={kpiLink("Show the list", () => go("items", { kind: "app" }))} />
            <KpiCard label="Flows" value={summary.flows.toLocaleString()} footer={kpiLink("Show the list", () => go("items", { kind: "flow" }))} />
            <KpiCard label="Connections" value={summary.connections.toLocaleString()} footer={kpiLink("Show the list", () => go("connections"))} />
            <KpiCard label="Makers" value={summary.makers.toLocaleString()} info="People who own at least one app or flow. Owners who no longer match a person in Entra ID still count, listed as the service gave them." />
            <KpiCard
              label="Apps using a premium connector"
              value={summary.premium_apps.toLocaleString()}
              info="Apps that use at least one premium connector, which needs a premium licence."
              footer={kpiLink("Show these", () => go("items", { kind: "app", premium: "yes" }))}
            />
            <KpiCard
              label="Flows stopped or suspended"
              value={summary.flows_stopped.toLocaleString()}
              hint={summary.flows_stopped > 0 ? "▲ Not running" : undefined}
              footer={kpiLink("Show these", () => go("items", stoppedState.length === 1 ? { kind: "flow", state: stoppedState[0] } : { kind: "flow" }))}
            />
            <KpiCard label="Custom connectors" value={summary.custom_connectors.toLocaleString()} footer={kpiLink("Show the list", () => go("custom"))} />
            <KpiCard label="DLP policies" value={summary.dlp_policies.toLocaleString()} info="Data loss prevention policies decide which connectors can be used together." footer={kpiLink("Show the list", () => go("dlp"))} />
          </div>

          {showCharts && <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <DonutChartCard title="Environments by type" subtitle="Choose a type in the table view to list its environments" rows={envRows} valueLabel="Environments" emptyText="No environments collected yet." />
            <BarChartCard title="Top environments by apps and flows" subtitle="Choose a bar to open the environment" rows={topEnvRows} series={["Apps", "Flows"]} emptyText="No apps or flows in any environment yet." />
            <BarChartCard title="Top makers" subtitle="Apps and flows owned. Choose a bar to open the person." rows={makerRows} series={["Apps", "Flows"]} emptyText="No makers found yet." />
            <BarChartCard title="Flows by state" subtitle="Choose a bar to list those flows" rows={stateRows} series={["Flows"]} emptyText="No flows collected yet." />
            <BarChartCard title="Most used connectors" subtitle="By apps, top ten. Choose a bar to list what uses it." rows={connectorRows} series={["Apps", "Flows"]} emptyText="No connector use collected yet." className="lg:col-span-2" />
          </div>}
        </>
      )}

      <TabBar<TabId> label="Power Platform sections" tabs={TABS} active={tab} onChange={(id) => go(id)} />

      {tab === "environments" && (
        <>
          <CollectorNoData collectorId="powerplatform.environments" collectorTitle="Power Platform environments" freshness={fr?.environments} empty={!!summary && summary.environments === 0} what="Power Platform environments" />
          <ChartCard title="Environments" size="section" flush subtitle={summary ? `${summary.environments.toLocaleString()} environments` : undefined}>
            <ServerList<PpEnvironment>
              endpoint={`${API}/environments`}
              external={envExternal}
              columns={ENV_COLUMNS}
              rowKey={(e) => e.id}
              defaultSort="name"
              searchPlaceholder="Environment name"
              emptyMessage="No environments collected yet."
              filters={[{ key: "type", label: "Type", options: lists.envTypes.map((t) => [t, t] as [string, string]) }]}
              onData={(d) => setLists((s) => ({ ...s, envTypes: (d.types as string[]) ?? s.envTypes }))}
            />
          </ChartCard>
        </>
      )}

      {tab === "items" && (
        <>
          <CollectorNoData collectorId="powerplatform.apps" collectorTitle="Power Platform apps" freshness={fr?.apps} empty={!!summary && summary.apps === 0} what="Power Apps" />
          <CollectorNoData collectorId="powerplatform.flows" collectorTitle="Power Automate flows" freshness={fr?.flows} empty={!!summary && summary.flows === 0} what="Power Automate flows" />
          <ChartCard title="Apps and flows" size="section" flush subtitle={summary ? `${(summary.apps + summary.flows).toLocaleString()} in total` : undefined}>
            {params.get("owner") && (
              <div className="px-5 pb-3">
                <PersonFilterChip param="owner" what="apps and flows they own" />
              </div>
            )}
            <ServerList<PpItem>
              key={params.get("owner") ?? "all"}
              endpoint={`${API}/items`}
              external={itemsExternal}
              columns={itemColumns}
              rowKey={(i) => `${i.kind}:${i.id}`}
              defaultSort="name"
              searchPlaceholder="Name, owner or environment"
              emptyMessage="No apps or flows collected yet."
              filters={[
                { key: "kind", label: "Kind", options: [["app", "Apps"], ["flow", "Flows"]] },
                { key: "environment_id", label: "Environment", options: envOptions },
                { key: "owner", label: "Owner", options: ownerOptions },
                { key: "connector", label: "Connector", options: connectorOptions },
                { key: "state", label: "Flow state", options: lists.states.map((t) => [t, stateWord(t)] as [string, string]) },
                { key: "premium", label: "Connectors", options: [["yes", "Uses a premium connector"], ["no", "Standard only"]] },
                { key: "unresolved", label: "Owner", options: [["yes", "Not matched to Entra ID"]] },
              ]}
              onData={(d) => setLists((s) => ({ ...s, states: (d.states as string[]) ?? s.states }))}
            />
            {params.get("connector") && (
              <p className="px-5 pt-3 text-xs text-slate-500 dark:text-slate-400">
                Filtered to one connector. Use Clear filters to see everything, or{" "}
                <button type="button" className={CONNECTOR_PILL} onClick={() => go("connectors")}>
                  go to the connectors list
                </button>
                .
              </p>
            )}
          </ChartCard>
        </>
      )}

      {tab === "connections" && (
        <>
          <CollectorNoData collectorId="powerplatform.connections" collectorTitle="Power Platform connections" freshness={fr?.connections} empty={!!summary && summary.connections === 0} what="Power Platform connections" />
          <ChartCard title="Connections" size="section" flush subtitle={summary ? `${summary.connections.toLocaleString()} connections` : undefined}>
            <ServerList<PpConnection>
              endpoint={`${API}/connections`}
              external={connectionsExternal}
              columns={CONN_COLUMNS}
              rowKey={(c) => c.id}
              defaultSort="name"
              searchPlaceholder="Connection, connector, creator or environment"
              emptyMessage="No connections collected yet."
              filters={[
                { key: "environment_id", label: "Environment", options: envOptions },
                { key: "connector_id", label: "Connector", options: connectorOptions },
                { key: "creator", label: "Creator", options: ownerOptions },
                { key: "status", label: "Status", options: [["connected", "Connected"], ["error", "Error"]] },
              ]}
            />
          </ChartCard>
        </>
      )}

      {tab === "connectors" && (
        <>
          <CollectorNoData collectorId="powerplatform.apps" collectorTitle="Power Platform apps" freshness={fr?.apps} empty={!!summary && summary.apps === 0 && summary.flows === 0} what="connectors in use" />
          <ChartCard title="Connectors" size="section" flush subtitle="Every connector used by an app or flow. Premium connectors need a premium licence.">
            <ServerList<PpConnector>
              endpoint={`${API}/connectors`}
              external={connectorExternal}
              columns={connectorColumns}
              rowKey={(c) => c.connector_id}
              defaultSort="name"
              searchPlaceholder="Connector name or ID"
              emptyMessage="No connector use collected yet."
              filters={[{ key: "tier", label: "Tier", options: [["premium", "Premium"], ["standard", "Standard"]] }]}
            />
          </ChartCard>
        </>
      )}

      {tab === "custom" && (
        <>
          <CollectorNoData collectorId="powerplatform.custom_connectors" collectorTitle="Custom connectors" freshness={fr?.custom_connectors} empty={!!summary && summary.custom_connectors === 0} what="custom connectors" />
          <ChartCard title="Custom connectors" size="section" flush subtitle={summary ? `${summary.custom_connectors.toLocaleString()} custom connectors` : undefined}>
            <ServerList<PpCustomConnector>
              endpoint={`${API}/custom-connectors`}
              columns={CUSTOM_COLUMNS}
              rowKey={(c) => c.id}
              defaultSort="name"
              searchPlaceholder="Connector, publisher or environment"
              emptyMessage="No custom connectors collected yet."
              filters={[]}
            />
          </ChartCard>
        </>
      )}

      {tab === "dlp" && (
        <>
          <CollectorNoData collectorId="powerplatform.dlp" collectorTitle="Power Platform DLP policies" freshness={fr?.dlp} empty={!!summary && summary.dlp_policies === 0} what="data loss prevention policies" />
          <ChartCard title="DLP policies" size="section" flush subtitle="Choose a policy name to see its Business, Non-business and Blocked connectors">
            <ServerList<PpDlpPolicy>
              endpoint={`${API}/dlp-policies`}
              columns={dlpColumns}
              rowKey={(p) => p.id}
              defaultSort="name"
              searchPlaceholder="Policy name"
              emptyMessage="No data loss prevention policies collected yet."
              filters={[{ key: "scope", label: "Scope", options: [["tenant", "Tenant-wide"], ["environment", "Environment"]] }]}
            />
          </ChartCard>
          {policyId && <DlpDetail id={policyId} onClose={() => openPolicy(null)} />}
        </>
      )}
    </div>
  );
}
