import { useEffect, useMemo, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type {
  PbiAccessRow,
  PbiContentExplorer,
  PbiContentModel,
  PbiContentWorkspace,
  PbiDataSource,
  PbiDuplicate,
  PbiItem,
  PbiSummary,
  PbiWidelySharedRow,
  PbiWorkspace,
} from "../api/powerBi";
import { useAuth } from "../auth/AuthContext";
import { Mark } from "../components/AppBits";
import ChartCard from "../components/ChartCard";
import CollectorNoData from "../components/CollectorNoData";
import ConcernFilterBanner, { useConcernParam } from "../components/ConcernFilterBanner";
import { BarChartCard, Count, Dash, DonutChartCard, humanise, PersonLink, TabBar, type ChartRow } from "../components/InventoryBits";
import KpiCard from "../components/KpiCard";
import PersonFilterChip from "../components/PersonFilterChip";
import ServerList, { type ServerColumn } from "../components/ServerList";
import { fmtDate } from "../lib/format";

// Power BI adoption (docs/plan/pages-and-charts.md, Power Platform & Power BI). API: /inventory/powerbi.

type TabId = "workspaces" | "items" | "explorer" | "permissions" | "datasources" | "shared" | "duplicates";
const ADMIN_TABS: TabId[] = ["permissions", "shared"];
const ALL_TABS: { id: TabId; label: string }[] = [
  { id: "workspaces", label: "Workspaces" },
  { id: "items", label: "Items" },
  { id: "explorer", label: "Content explorer" },
  { id: "permissions", label: "Permissions" },
  { id: "datasources", label: "Data sources" },
  { id: "shared", label: "Widely shared" },
  { id: "duplicates", label: "Duplicate semantic models" },
];

const CONCERN_TAB: Record<string, TabId> = {
  powerbi_duplicate_models: "duplicates",
  powerbi_published_to_web: "shared",
  powerbi_workspace_without_admin: "workspaces",
};

const ITEM_TYPE_WORD: Record<string, string> = {
  report: "Reports",
  semantic_model: "Semantic models",
  dataflow: "Dataflows",
  dashboard: "Dashboards",
  datamart: "Datamarts",
  app: "Apps",
  workbook: "Workbooks",
};

const itemTypeWord = (t: string) => ITEM_TYPE_WORD[t] ?? humanise(t);

export const SHARE_KIND: Record<string, { mark: string; word: string; tone: string }> = {
  published_to_web: { mark: "▲", word: "Published to the web", tone: "text-red-700 dark:text-red-400" },
  org_link: { mark: "◆", word: "Organisation-wide link", tone: "text-amber-700 dark:text-amber-400" },
};

export function ShareKindMark({ kind }: { kind: string }) {
  return <Mark {...(SHARE_KIND[kind] ?? { mark: "●", word: humanise(kind), tone: "text-slate-600 dark:text-slate-300" })} />;
}

export function WorkspaceLink({ id, name }: { id: string | null; name: string | null }) {
  if (!id) return <Dash />;
  return (
    <Link to={`/power-bi/workspaces/${id}`} className="font-medium text-brand-700 hover:underline dark:text-brand-300">
      {name ?? id}
    </Link>
  );
}

export function DataSourceDetails({ details }: { details: Record<string, string> | string | null }) {
  if (!details) return <Dash />;
  if (typeof details === "string") return <span className="break-all font-mono text-xs">{details}</span>;
  const entries = Object.entries(details);
  if (entries.length === 0) return <Dash />;
  return (
    <div className="space-y-0.5 text-xs">
      {entries.map(([k, v]) => (
        <div key={k} className="break-all">
          <span className="text-slate-400 dark:text-slate-500">{k}: </span>
          <span className="font-mono">{String(v)}</span>
        </div>
      ))}
    </div>
  );
}

const WS_COLUMNS: ServerColumn<PbiWorkspace>[] = [
  {
    key: "name",
    header: "Workspace",
    sort: "name",
    render: (w) => (
      <>
        <WorkspaceLink id={w.id} name={w.name} />
        {w.description && <div className="max-w-xs truncate text-xs text-slate-400 dark:text-slate-500">{w.description}</div>}
      </>
    ),
  },
  { key: "type", header: "Type", sort: "type", render: (w) => w.type ?? "—" },
  { key: "state", header: "State", sort: "state", render: (w) => w.state ?? "—" },
  { key: "owner", header: "Owner", sort: "owner", render: (w) => <PersonLink objectId={w.owner_object_id} name={w.owner} /> },
  {
    key: "capacity",
    header: "Capacity",
    render: (w) =>
      w.is_on_dedicated_capacity === null ? (
        <span className="text-slate-400 dark:text-slate-500">Not collected</span>
      ) : w.is_on_dedicated_capacity ? (
        <span className="text-xs">Dedicated{w.capacity_id ? <span className="ml-1 font-mono">{w.capacity_id}</span> : null}</span>
      ) : (
        "Shared"
      ),
  },
  {
    key: "items",
    header: "Content",
    sort: "items",
    firstDir: "desc",
    render: (w) => (
      <span className="text-xs">
        {[
          ["report", w.reports],
          ["semantic model", w.semantic_models],
          ["dataflow", w.dataflows],
          ["dashboard", w.dashboards],
          ["workbook", w.workbooks],
          ["app", w.apps],
        ]
          .filter(([, n]) => typeof n === "number" && n > 0)
          .map(([label, n]) => `${(n as number).toLocaleString()} ${label}${n === 1 ? "" : "s"}`)
          .join(", ") || "Empty"}
      </span>
    ),
  },
  { key: "users", header: "Users", sort: "users", firstDir: "desc", render: (w) => <Count value={w.users} /> },
  {
    key: "admins",
    header: "Admins",
    sort: "admins",
    firstDir: "desc",
    render: (w) =>
      w.admins === 0 ? <Mark mark="▲" word="No admin" tone="text-red-700 dark:text-red-400" /> : <Count value={w.admins} />,
  },
];

function principalLink(r: PbiAccessRow) {
  const label = r.display_name || r.email_address || r.identifier || r.object_id || "—";
  const type = (r.principal_type ?? "").toLowerCase();
  if (r.resolved && r.object_id && (type === "user" || type === "group")) {
    return (
      <Link to={type === "group" ? `/groups/${r.object_id}` : `/users/${r.object_id}`} className="text-brand-700 hover:underline dark:text-brand-300" title={r.email_address ?? undefined}>
        {label}
      </Link>
    );
  }
  return (
    <span className="text-slate-600 dark:text-slate-300">
      {label} {!r.resolved && <span className="text-xs text-amber-700 dark:text-amber-400">(not matched)</span>}
    </span>
  );
}

export const ACCESS_COLUMNS:ServerColumn<PbiAccessRow>[] = [
  { key: "principal", header: "Principal", sort: "principal", render: principalLink },
  { key: "ptype", header: "Kind", render: (r) => r.principal_type ?? "—" },
  { key: "right", header: "Access right", sort: "access_right", render: (r) => r.access_right ?? "—" },
  {
    key: "item",
    header: "On",
    sort: "item",
    render: (r) => (r.item_id ? r.item_name ?? r.item_id : <span className="text-slate-500 dark:text-slate-400">Whole workspace</span>),
  },
  { key: "itype", header: "Item type", sort: "item_type", render: (r) => (r.item_type ? humanise(r.item_type) : "Workspace") },
  { key: "workspace", header: "Workspace", sort: "workspace", render: (r) => <WorkspaceLink id={r.workspace_id} name={r.workspace_name} /> },
];

const ITEM_COLUMNS: ServerColumn<PbiItem>[] = [
  { key: "name", header: "Item", sort: "name", render: (i) => <span className="font-medium">{i.name ?? i.id}</span> },
  { key: "type", header: "Type", sort: "type", render: (i) => itemTypeWord(i.item_type) },
  { key: "workspace", header: "Workspace", sort: "workspace", render: (i) => <WorkspaceLink id={i.workspace_id} name={i.workspace_name} /> },
  { key: "owner", header: "Owner", sort: "owner", render: (i) => <PersonLink objectId={i.owner_object_id} name={i.owner} /> },
  { key: "modified", header: "Modified", sort: "modified", firstDir: "desc", render: (i) => fmtDate(i.modified_date_time) },
  { key: "users", header: "Users", sort: "users", firstDir: "desc", render: (i) => <Count value={i.users} /> },
];

const SOURCE_COLUMNS: ServerColumn<PbiDataSource>[] = [
  { key: "type", header: "Type", sort: "type", render: (d) => <span className="font-medium">{d.datasource_type ?? "—"}</span> },
  { key: "details", header: "Connection", sort: "server", render: (d) => <DataSourceDetails details={d.connection_details} /> },
  { key: "gateway", header: "Gateway", sort: "gateway", render: (d) => (d.gateway_id ? <span className="font-mono text-xs">{d.gateway_id}</span> : <span className="text-slate-500 dark:text-slate-400">None (cloud)</span>) },
  {
    key: "state",
    header: "Configuration",
    render: (d) =>
      d.misconfigured === null ? (
        <span className="text-slate-400 dark:text-slate-500">Not collected</span>
      ) : d.misconfigured ? (
        <Mark mark="▲" word="Misconfigured" tone="text-red-700 dark:text-red-400" />
      ) : (
        <Mark mark="●" word="OK" tone="text-emerald-700 dark:text-emerald-400" />
      ),
  },
  { key: "items", header: "Used by", sort: "items", firstDir: "desc", render: (d) => `${d.item_count.toLocaleString()} item${d.item_count === 1 ? "" : "s"}` },
  {
    key: "models",
    header: "Semantic models",
    render: (d) =>
      d.models.length === 0 ? (
        <Dash />
      ) : (
        <div className="space-y-0.5 text-xs">
          {d.models.map((m) =>
            m.workspace_id ? (
              <div key={m.id}>
                <Link to={`/power-bi/workspaces/${m.workspace_id}`} className="text-brand-700 hover:underline dark:text-brand-300">
                  {m.name ?? m.id}
                </Link>
              </div>
            ) : (
              <div key={m.id}>{m.name ?? m.id}</div>
            ),
          )}
          {d.item_count > d.models.length && <div className="text-slate-400 dark:text-slate-500">and more</div>}
        </div>
      ),
  },
];

export const SHARED_COLUMNS:ServerColumn<PbiWidelySharedRow>[] = [
  { key: "name", header: "Item", sort: "name", render: (s) => <span className="font-medium">{s.display_name ?? s.artifact_id}</span> },
  { key: "type", header: "Type", sort: "type", render: (s) => (s.artifact_type ? humanise(s.artifact_type) : "—") },
  { key: "kind", header: "Shared", sort: "kind", render: (s) => <ShareKindMark kind={s.share_kind} /> },
  { key: "right", header: "Access", render: (s) => s.access_right ?? s.share_type ?? "—" },
  {
    key: "sharer",
    header: "Shared by",
    sort: "sharer",
    render: (s) => <PersonLink objectId={s.sharer_object_id} name={s.sharer_display_name} upn={s.sharer_email} />,
  },
  { key: "workspace", header: "Workspace", sort: "workspace", render: (s) => <WorkspaceLink id={s.workspace_id} name={s.workspace_name} /> },
];

const DUP_COLUMNS: ServerColumn<PbiDuplicate>[] = [
  { key: "name", header: "Semantic model", sort: "name", render: (d) => <span className="font-medium">{d.name ?? d.id}</span> },
  { key: "workspace", header: "Workspace", sort: "workspace", render: (d) => <WorkspaceLink id={d.workspace_id} name={d.workspace_name} /> },
  { key: "owner", header: "Owner", sort: "owner", render: (d) => <PersonLink objectId={d.owner_object_id} name={d.owner} /> },
  { key: "created", header: "Created", sort: "created", firstDir: "desc", render: (d) => fmtDate(d.created_date_time) },
  { key: "group", header: "Copies of this name", sort: "group", firstDir: "desc", render: (d) => d.group_size.toLocaleString() },
];

// --- Content explorer: workspace -> semantic model -> reports --------------------------------

function Toggle({ open, onClick, children }: { open: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button
      type="button"
      aria-expanded={open}
      onClick={onClick}
      className="inline-flex items-center gap-1.5 rounded text-left font-medium text-slate-800 hover:text-brand-700 dark:text-slate-100 dark:hover:text-brand-300"
    >
      <span aria-hidden>{open ? "▾" : "▸"}</span>
      <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] font-normal uppercase tracking-wide text-slate-500 dark:bg-slate-700 dark:text-slate-300">
        {open ? "Hide" : "Show"}
      </span>
      {children}
    </button>
  );
}

function ModelNode({ model, defaultOpen }: { model: PbiContentModel; defaultOpen: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <li className="py-1">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <Toggle open={open} onClick={() => setOpen((o) => !o)}>
          {model.name ?? model.id}
        </Toggle>
        <span className="text-xs text-slate-500 dark:text-slate-400">
          Semantic model · {model.reports.length.toLocaleString()} report{model.reports.length === 1 ? "" : "s"}
        </span>
        {(model.owner || model.owner_object_id) && (
          <span className="text-xs">
            Owner: <PersonLink objectId={model.owner_object_id} name={model.owner} />
          </span>
        )}
      </div>
      {open && (
        <ul className="ml-6 mt-1 space-y-0.5 border-l border-slate-200 pl-3 text-sm dark:border-slate-700">
          {model.reports.length === 0 && <li className="text-xs text-slate-400 dark:text-slate-500">No reports use this model.</li>}
          {model.reports.map((r) => (
            <li key={r.id}>
              {r.name ?? r.id} <span className="text-xs text-slate-400 dark:text-slate-500">· {r.report_type ? humanise(r.report_type) : "Report"}</span>
            </li>
          ))}
        </ul>
      )}
    </li>
  );
}

function WorkspaceNode({ ws, defaultOpen }: { ws: PbiContentWorkspace; defaultOpen: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  const reports = ws.models.reduce((n, m) => n + m.reports.length, 0) + ws.orphan_reports.length;
  return (
    <li className="py-2">
      <div className="flex flex-wrap items-center gap-2">
        <Toggle open={open} onClick={() => setOpen((o) => !o)}>
          {ws.workspace_name ?? ws.workspace_id}
        </Toggle>
        <span className="text-xs text-slate-500 dark:text-slate-400">
          {ws.workspace_type ? `${ws.workspace_type} · ` : ""}
          {ws.models.length.toLocaleString()} semantic model{ws.models.length === 1 ? "" : "s"} · {reports.toLocaleString()} report{reports === 1 ? "" : "s"}
          {ws.apps.length > 0 ? ` · ${ws.apps.length.toLocaleString()} app${ws.apps.length === 1 ? "" : "s"}` : ""}
          {ws.other_items.length > 0 ? ` · ${ws.other_items.length.toLocaleString()} other` : ""}
        </span>
        <Link to={`/power-bi/workspaces/${ws.workspace_id}`} className="text-xs text-brand-700 hover:underline dark:text-brand-300">
          Open workspace
        </Link>
      </div>
      {open && (
        <div className="ml-6 mt-1 border-l border-slate-200 pl-3 dark:border-slate-700">
          <ul className="divide-y divide-slate-100 dark:divide-slate-700/60">
            {ws.models.map((m) => (
              <ModelNode key={m.id} model={m} defaultOpen={defaultOpen} />
            ))}
          </ul>
          {ws.orphan_reports.length > 0 && (
            <div className="mt-2 text-sm">
              <div className="text-xs font-semibold uppercase tracking-wide text-slate-400 dark:text-slate-500">Reports without a semantic model here</div>
              <ul className="ml-1 mt-0.5 space-y-0.5">
                {ws.orphan_reports.map((r) => (
                  <li key={r.id}>
                    {r.name ?? r.id} <span className="text-xs text-slate-400 dark:text-slate-500">· {r.report_type ? humanise(r.report_type) : "Report"}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {ws.apps.length > 0 && (
            <div className="mt-2 text-sm">
              <div className="text-xs font-semibold uppercase tracking-wide text-slate-400 dark:text-slate-500">Apps</div>
              <ul className="ml-1 mt-0.5 space-y-1">
                {ws.apps.map((a) => (
                  <li key={a.id}>
                    {a.name ?? a.id}{" "}
                    <span className="text-xs text-slate-500 dark:text-slate-400">
                      · App · publishes {a.items.length.toLocaleString()} item{a.items.length === 1 ? "" : "s"}
                    </span>
                    {a.items.length > 0 && (
                      <ul className="ml-6 mt-0.5 space-y-0.5 border-l border-slate-200 pl-3 dark:border-slate-700">
                        {a.items.map((i) => (
                          <li key={i.id}>
                            {i.name ?? i.id} <span className="text-xs text-slate-400 dark:text-slate-500">· {humanise(i.item_type)}</span>
                          </li>
                        ))}
                      </ul>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          )}
          {ws.other_items.length > 0 && (
            <div className="mt-2 text-sm">
              <div className="text-xs font-semibold uppercase tracking-wide text-slate-400 dark:text-slate-500">Other items</div>
              <ul className="ml-1 mt-0.5 space-y-0.5">
                {ws.other_items.map((i) => (
                  <li key={i.id}>
                    {i.name ?? i.id} <span className="text-xs text-slate-400 dark:text-slate-500">· {humanise(i.item_type)}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {ws.models.length === 0 && ws.orphan_reports.length === 0 && ws.apps.length === 0 && ws.other_items.length === 0 && (
            <p className="py-1 text-xs text-slate-400 dark:text-slate-500">This workspace has no content.</p>
          )}
        </div>
      )}
    </li>
  );
}

function ContentExplorer() {
  const [query, setQuery] = useState("");
  const [req, setReq] = useState({ q: "", page: 1 });
  const [rows, setRows] = useState<PbiContentWorkspace[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const t = setTimeout(() => setReq((r) => (r.q === query ? r : { q: query, page: 1 })), 300);
    return () => clearTimeout(t);
  }, [query]);

  useEffect(() => {
    let live = true;
    setLoading(true);
    const params = new URLSearchParams({ page: String(req.page), page_size: "25" });
    if (req.q) params.set("q", req.q);
    api<PbiContentExplorer>(`/inventory/powerbi/content-explorer?${params}`)
      .then((d) => {
        if (!live) return;
        setRows((prev) => (req.page === 1 ? d.items : [...prev, ...d.items]));
        setTotal(d.total);
        setError(null);
      })
      .catch((e) => live && setError(e instanceof Error ? e.message : "Couldn't load the content explorer"))
      .finally(() => live && setLoading(false));
    return () => {
      live = false;
    };
  }, [req]);

  return (
    <ChartCard title="Content explorer" size="section" subtitle={`${total.toLocaleString()} workspace${total === 1 ? "" : "s"}, A to Z. Workspace, then semantic model, then the reports built on it; apps list the reports and dashboards they publish.`}>
      <input
        type="search"
        aria-label="Search workspaces, models or reports"
        className="input mb-3 w-full sm:max-w-xs"
        value={query}
        placeholder="Workspace, model or report name"
        onChange={(e) => setQuery(e.target.value)}
      />
      {error && <p className="text-sm text-red-700 dark:text-red-400">{error}</p>}
      {!loading && rows.length === 0 && !error && (
        <p className="text-sm text-slate-500 dark:text-slate-400">{req.q ? "Nothing matches this search." : "No content collected yet."}</p>
      )}
      <ul className="divide-y divide-slate-100 dark:divide-slate-700/60">
        {rows.map((w) => (
          <WorkspaceNode key={`${w.workspace_id}:${req.q ? 1 : 0}`} ws={w} defaultOpen={!!req.q} />
        ))}
      </ul>
      {rows.length < total && (
        <div className="mt-3 flex items-center gap-3 text-sm text-slate-500 dark:text-slate-400">
          <span>
            Showing {rows.length.toLocaleString()} of {total.toLocaleString()}
          </span>
          <button type="button" className="btn-secondary" disabled={loading} onClick={() => setReq((r) => ({ ...r, page: r.page + 1 }))}>
            {loading ? "Loading…" : "Load more"}
          </button>
        </div>
      )}
    </ChartCard>
  );
}

// --- Page ------------------------------------------------------------------------------------

export default function PowerBiPage() {
  const { user } = useAuth();
  const isAdmin = !!user?.is_admin;
  const concern = useConcernParam();
  const [params, setParams] = useSearchParams();
  const [showCharts, setShowCharts] = useState(() => !params.has("tab") && !concern);
  const [summary, setSummary] = useState<PbiSummary | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [accessUnresolved, setAccessUnresolved] = useState<number | null>(null);
  const [sharedUnmatched, setSharedUnmatched] = useState<number | null>(null);
  const [dupGroups, setDupGroups] = useState<number | null>(null);
  const [typesLists, setTypesLists] = useState<{ states: string[]; types: string[]; sources: string[]; rights: string[] }>({ states: [], types: [], sources: [], rights: [] });

  useEffect(() => {
    let live = true;
    api<PbiSummary>("/inventory/powerbi/summary")
      .then((d) => live && setSummary(d))
      .catch((e) => live && setError(e instanceof ApiError && e.status === 403 ? "Power BI is for administrators and adoption viewers." : e instanceof Error ? e.message : "Couldn't load Power BI"));
    return () => {
      live = false;
    };
  }, []);

  const tabs = ALL_TABS.filter((t) => isAdmin || !ADMIN_TABS.includes(t.id));
  const requested = (params.get("tab") as TabId | null) ?? (concern ? CONCERN_TAB[concern] : undefined) ?? "workspaces";
  const tab: TabId = tabs.some((t) => t.id === requested) ? requested : "workspaces";
  const kindParam = params.get("kind") ?? (concern === "powerbi_published_to_web" ? "published_to_web" : null);
  const wtypeParam = params.get("wtype");
  // `?owner_object_id=` lists one person's items (drill-through from the footprint, issue #58).
  const ownerParam = params.get("owner_object_id");
  const itemsExternal = useMemo(() => (ownerParam ? { owner_object_id: ownerParam } : undefined), [ownerParam]);

  const go = (id: TabId, extra?: Record<string, string>) =>
    setParams(
      (p) => {
        const n = new URLSearchParams(p);
        n.set("tab", id);
        n.delete("concern");
        n.delete("kind");
        n.delete("wtype");
        n.delete("owner_object_id");
        for (const [k, v] of Object.entries(extra ?? {})) n.set(k, v);
        return n;
      },
      { replace: true },
    );

  const sharedExternal = useMemo(() => (kindParam ? { share_kind: kindParam } : undefined), [kindParam]);
  const wsExternal = useMemo(() => (wtypeParam ? { workspace_type: wtypeParam } : undefined), [wtypeParam]);
  const inventory = summary?.freshness["powerbi.inventory"];
  const sharedFresh = summary?.freshness["powerbi.widely_shared"];
  const noData = !!summary && summary.workspaces === 0;
  const listConcern = concern && CONCERN_TAB[concern] === tab ? concern : null;

  const typeRows: ChartRow[] = Object.entries(summary?.items_by_type ?? {})
    .filter(([, n]) => n > 0)
    .sort((a, b) => b[1] - a[1])
    .map(([k, n]) => ({ key: k, name: itemTypeWord(k), values: [n] }));
  const wsTypeRows: ChartRow[] = Object.entries(summary?.workspaces_by_type ?? {})
    .filter(([, n]) => n > 0)
    .sort((a, b) => b[1] - a[1])
    .map(([k, n]) => ({ key: k, name: k, values: [n], onPick: () => go("workspaces", { wtype: k }) }));
  const ownerRows: ChartRow[] = (summary?.top_model_owners ?? []).map((o, i) => ({
    key: `${o.owner_object_id ?? o.owner ?? "none"}:${i}`,
    name: o.owner ? (o.owner_object_id ? o.owner : `${o.owner} (not matched)`) : "No owner recorded",
    values: [o.count],
    href: o.owner_object_id ? `/users/${o.owner_object_id}` : undefined,
  }));
  const sharedRows: ChartRow[] = summary
    ? [
        { key: "published_to_web", name: "Published to the web", values: [summary.published_to_web], onPick: isAdmin ? () => go("shared", { kind: "published_to_web" }) : undefined },
        { key: "org_link", name: "Organisation-wide link", values: [summary.org_links], onPick: isAdmin ? () => go("shared", { kind: "org_link" }) : undefined },
      ].filter((r) => r.values[0] > 0)
    : [];

  return (
    <div className="mx-auto max-w-[1600px] space-y-6">
      <div>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h1 className="text-2xl font-bold">Power BI</h1>
          {summary && (
            <button type="button" className="btn-secondary" aria-expanded={showCharts} onClick={() => setShowCharts((show) => !show)}>
              {showCharts ? "Hide charts" : "Show charts"}
            </button>
          )}
        </div>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Explore workspace content, owners, data sources, sharing and duplicate semantic models.
        </p>
      </div>

      <ConcernFilterBanner />
      {error && <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{error}</div>}

      <CollectorNoData collectorId="powerbi.inventory" collectorTitle="Power BI inventory" freshness={inventory} empty={noData} what="Power BI workspaces" />

      {summary && (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
            <KpiCard label="Workspaces" value={summary.workspaces.toLocaleString()} hint={summary.workspaces_without_admin > 0 ? `▲ ${summary.workspaces_without_admin.toLocaleString()} without an admin` : undefined} info="Power BI workspaces found by the inventory scan." />
            <KpiCard label="Reports" value={(summary.items_by_type.report ?? 0).toLocaleString()} />
            <KpiCard label="Semantic models" value={(summary.items_by_type.semantic_model ?? 0).toLocaleString()} info="Formerly called datasets." />
            <KpiCard label="Dashboards" value={(summary.items_by_type.dashboard ?? 0).toLocaleString()} />
            <KpiCard label="Dataflows" value={(summary.items_by_type.dataflow ?? 0).toLocaleString()} />
            <KpiCard label="Apps" value={(summary.items_by_type.app ?? 0).toLocaleString()} />
            <KpiCard label="Workbooks" value={(summary.items_by_type.workbook ?? 0).toLocaleString()} />
            <KpiCard
              label="Widely shared"
              value={summary.widely_shared.toLocaleString()}
              hint={`${summary.org_links.toLocaleString()} organisation-wide links`}
              info="Items shared with the whole organisation or published to the web."
              footer={isAdmin ? <button type="button" className="text-xs font-medium text-brand-700 hover:underline dark:text-brand-300" onClick={() => go("shared")}>Show the list</button> : undefined}
            />
            <KpiCard
              label="Published to the web"
              value={summary.published_to_web.toLocaleString()}
              hint={summary.published_to_web > 0 ? "▲ Anyone with the link can view" : undefined}
              info="Reports published to the web are open to anyone on the internet who has the link."
              footer={isAdmin ? <button type="button" className="text-xs font-medium text-brand-700 hover:underline dark:text-brand-300" onClick={() => go("shared", { kind: "published_to_web" })}>Show these</button> : undefined}
            />
            <KpiCard
              label="Duplicate semantic models"
              value={summary.duplicate_models.toLocaleString()}
              hint={`In ${summary.duplicate_groups.toLocaleString()} group${summary.duplicate_groups === 1 ? "" : "s"} sharing a name`}
              info="Semantic models whose names match once case, spaces and copy suffixes are ignored."
              footer={<button type="button" className="text-xs font-medium text-brand-700 hover:underline dark:text-brand-300" onClick={() => go("duplicates")}>Show these</button>}
            />
          </div>

          {showCharts && <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <BarChartCard title="Items by type" subtitle="All workspaces" rows={typeRows} series={["Items"]} emptyText="No items collected yet." />
            <DonutChartCard title="Workspace types" subtitle="Choose a type in the table view to list its workspaces" rows={wsTypeRows} valueLabel="Workspaces" emptyText="No workspaces collected yet." />
            <BarChartCard
              title="Top owners of semantic models"
              subtitle={summary.unresolved_owners > 0 ? `${summary.unresolved_owners.toLocaleString()} owners not matched to Entra ID` : "Top ten"}
              rows={ownerRows}
              series={["Semantic models"]}
              emptyText="No semantic model owners recorded yet."
            />
            <DonutChartCard
              title="Widely shared by kind"
              subtitle={isAdmin ? "Choose a kind in the table view to list its items" : undefined}
              rows={sharedRows}
              valueLabel="Items"
              emptyText="Nothing is shared widely."
            />
          </div>}
        </>
      )}

      <TabBar<TabId> label="Power BI sections" tabs={tabs} active={tab} onChange={(id) => go(id)} />

      {tab === "workspaces" && (
        <ChartCard title="Workspaces" size="section" flush subtitle={summary ? `${summary.workspaces.toLocaleString()} workspaces` : undefined}>
          <ServerList<PbiWorkspace>
            endpoint="/inventory/powerbi/workspaces"
            concern={listConcern}
            external={wsExternal}
            columns={WS_COLUMNS}
            rowKey={(w) => w.id}
            defaultSort="name"
            searchPlaceholder="Workspace name"
            emptyMessage="No workspaces collected yet."
            filters={[
              { key: "workspace_type", label: "Type", options: typesLists.types.map((t) => [t, t] as [string, string]) },
              { key: "state", label: "State", options: typesLists.states.map((t) => [t, t] as [string, string]) },
            ]}
            onData={(d) => setTypesLists((s) => ({ ...s, types: (d.types as string[]) ?? s.types, states: (d.states as string[]) ?? s.states }))}
          />
        </ChartCard>
      )}

      {tab === "items" && (
        <ChartCard title="Items" size="section" flush subtitle={summary ? `${Object.values(summary.items_by_type).reduce((a, b) => a + b, 0).toLocaleString()} items` : undefined}>
          {ownerParam && (
            <div className="px-5 pb-3">
              <PersonFilterChip param="owner_object_id" what="Power BI items they own" />
            </div>
          )}
          <ServerList<PbiItem>
            key={ownerParam ?? "all"}
            endpoint="/inventory/powerbi/items"
            external={itemsExternal}
            columns={ITEM_COLUMNS}
            rowKey={(i) => i.id}
            defaultSort="name"
            searchPlaceholder="Item or owner"
            emptyMessage="No Power BI items collected yet."
            filters={[{ key: "item_type", label: "Type", options: Object.keys(summary?.items_by_type ?? {}).sort().map((t) => [t, itemTypeWord(t)] as [string, string]) }]}
          />
        </ChartCard>
      )}

      {tab === "explorer" && <ContentExplorer />}

      {tab === "permissions" && isAdmin && (
        <ChartCard
          title="Permissions"
          size="section"
          flush
          subtitle={
            accessUnresolved === null
              ? "Who holds access to workspaces and items"
              : `Who holds access to workspaces and items. ${accessUnresolved.toLocaleString()} principal${accessUnresolved === 1 ? "" : "s"} not matched to Entra ID.`
          }
        >
          <ServerList<PbiAccessRow>
            endpoint="/inventory/powerbi/access"
            columns={ACCESS_COLUMNS}
            rowKey={(r) => `${r.workspace_id}|${r.item_id}|${r.object_id ?? r.identifier}|${r.access_right}`}
            defaultSort="principal"
            searchPlaceholder="Name, email or item"
            emptyMessage="No permissions collected yet."
            filters={[
              { key: "scope", label: "Scope", options: [["workspace", "Whole workspace"], ["item", "Single item"]] },
              { key: "principal_type", label: "Kind", options: [["User", "User"], ["Group", "Group"], ["App", "App"]] },
              { key: "access_right", label: "Access right", options: typesLists.rights.map((t) => [t, t] as [string, string]) },
              { key: "unresolved", label: "Entra ID match", options: [["yes", "Not matched"]] },
            ]}
            onData={(d) => {
              setAccessUnresolved(typeof d.unresolved_total === "number" ? d.unresolved_total : null);
              setTypesLists((s) => ({ ...s, rights: (d.rights as string[]) ?? s.rights }));
            }}
          />
        </ChartCard>
      )}

      {tab === "datasources" && (
        <>
          <CollectorNoData collectorId="powerbi.inventory" collectorTitle="Power BI inventory" freshness={inventory} empty={!!summary && summary.workspaces > 0 && summary.data_sources === 0} what="Power BI data sources" />
          <ChartCard title="Data sources" size="section" flush subtitle={summary ? `${summary.data_sources.toLocaleString()} data sources` : undefined}>
            <ServerList<PbiDataSource>
              endpoint="/inventory/powerbi/data-sources"
              columns={SOURCE_COLUMNS}
              rowKey={(d) => d.id}
              defaultSort="type"
              searchPlaceholder="Type, server or database"
              emptyMessage="No data sources collected yet."
              filters={[
                { key: "datasource_type", label: "Type", options: typesLists.sources.map((t) => [t, t] as [string, string]) },
                { key: "misconfigured", label: "Configuration", options: [["yes", "Misconfigured"], ["no", "OK"]] },
              ]}
              onData={(d) => setTypesLists((s) => ({ ...s, sources: (d.types as string[]) ?? s.sources }))}
            />
          </ChartCard>
        </>
      )}

      {tab === "shared" && isAdmin && (
        <>
          <CollectorNoData collectorId="powerbi.widely_shared" collectorTitle="Power BI widely shared items" freshness={sharedFresh} empty={!!summary && summary.widely_shared === 0} what="widely shared Power BI items" />
          <ChartCard
            title="Widely shared"
            size="section"
            flush
            subtitle={sharedUnmatched === null ? "Items shared with the whole organisation or published to the web" : `${sharedUnmatched.toLocaleString()} sharer${sharedUnmatched === 1 ? "" : "s"} not matched to Entra ID`}
          >
            <ServerList<PbiWidelySharedRow>
              endpoint="/inventory/powerbi/widely-shared"
              concern={listConcern}
              external={sharedExternal}
              columns={SHARED_COLUMNS}
              rowKey={(s) => `${s.artifact_id}|${s.share_kind}|${s.sharer_object_id ?? s.sharer_email}`}
              defaultSort="name"
              searchPlaceholder="Item, sharer or workspace"
              emptyMessage="Nothing is shared widely."
              filters={[{ key: "share_kind", label: "Shared", options: [["published_to_web", "Published to the web"], ["org_link", "Organisation-wide link"]] }]}
              onData={(d) => setSharedUnmatched(typeof d.unresolved_total === "number" ? d.unresolved_total : null)}
            />
          </ChartCard>
        </>
      )}

      {tab === "duplicates" && (
        <ChartCard
          title="Duplicate semantic models"
          size="section"
          flush
          subtitle={dupGroups === null ? "Models that share a name once case, spaces and copy suffixes are ignored" : `${dupGroups.toLocaleString()} group${dupGroups === 1 ? "" : "s"} of models sharing a name`}
        >
          <ServerList<PbiDuplicate>
            endpoint="/inventory/powerbi/duplicates"
            concern={listConcern}
            columns={DUP_COLUMNS}
            rowKey={(d) => d.id}
            defaultSort="name"
            searchPlaceholder="Model, workspace or owner"
            emptyMessage="No duplicate semantic models found."
            filters={[]}
            onData={(d) => setDupGroups(typeof d.groups === "number" ? d.groups : null)}
          />
        </ChartCard>
      )}
    </div>
  );
}
