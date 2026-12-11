import { useEffect, useMemo, useState } from "react";
import { api, ApiError } from "../api/client";
import DataTable, { type Column } from "../components/DataTable";
import { LoadDemoDataButton } from "../components/DemoDataCard";
import EmptyState from "../components/EmptyState";
import CopyButton from "../components/CopyButton";
import KpiCard from "../components/KpiCard";
import TenantName, { TENANT_NOT_FOUND, TENANT_NOT_FOUND_HINT } from "../components/TenantName";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { fmtDateTime } from "../lib/format";

// Types for /inventory/cross-tenant (api/routers/cross_tenant.py).
type SettingState = "inherits" | "matches" | "differs";
type PartnerStatus = "default" | "customised" | "differs";

interface SettingRow {
  key: string;
  group: string;
  label: string;
  state: SettingState;
  partner: string | null;
  default: string;
  effective: string;
}

interface PartnerRow {
  tenant_id: string;
  display_name: string | null;
  default_domain_name: string | null;
  name_status: string | null;
  name: string | null;
  name_source: "graph" | "partner" | "member_domain" | "none";
  name_label: string;
  not_found: boolean;
  inferred_domains: string[];
  is_in_multi_tenant_organization: boolean | null;
  is_service_provider: boolean | null;
  status: PartnerStatus;
  differences: number;
  settings: SettingRow[];
  demo: boolean;
}

interface DefaultRow {
  key: string;
  group: string;
  label: string;
  value: string;
}

interface CrossTenantView {
  has_default: boolean;
  default: DefaultRow[];
  partners: PartnerRow[];
  summary: {
    partners: number;
    differ: number;
    default_only: number;
    direct_connect_inbound_set: number;
    trust_mfa_differs: number;
    unnamed: number;
  };
  freshness: {
    collected_at: string | null;
    last_run_at: string | null;
    last_run_status: "succeeded" | "partial" | "failed" | "skipped" | "running" | null;
    last_run_reason: string | null;
  };
}

const TONE = {
  warn: "text-amber-700 dark:text-amber-400",
  good: "text-emerald-700 dark:text-emerald-400",
  muted: "text-slate-500 dark:text-slate-400",
};

const STATUS: Record<PartnerStatus, { mark: string; word: string; tone: string }> = {
  differs: { mark: "◆", word: "Differs from default", tone: TONE.warn },
  customised: { mark: "●", word: "Set, matches default", tone: TONE.good },
  default: { mark: "○", word: "Uses defaults", tone: TONE.muted },
};

const STATE: Record<SettingState, { mark: string; word: string; tone: string }> = {
  differs: { mark: "◆", word: "Differs", tone: TONE.warn },
  matches: { mark: "●", word: "Matches", tone: TONE.good },
  inherits: { mark: "○", word: "Inherits", tone: TONE.muted },
};

function Mark({ mark, word, tone }: { mark: string; word: string; tone: string }) {
  return (
    <span className={`inline-flex items-center gap-1 whitespace-nowrap ${tone}`}>
      <span aria-hidden>{mark}</span> {word}
    </span>
  );
}

/** One setting's cell in the partner table: shape plus word, with the value on hover. */
function SettingCell({ s }: { s: SettingRow | undefined }) {
  if (!s) return <>—</>;
  return (
    <span title={`Partner: ${s.partner ?? "inherits the default"}\nDefault: ${s.default}`}>
      <Mark {...STATE[s.state]} />
    </span>
  );
}

function partnerName(p: PartnerRow): string {
  return p.name ?? (p.not_found ? TENANT_NOT_FOUND : "Unnamed tenant");
}

function partnerType(p: PartnerRow): string {
  if (p.is_in_multi_tenant_organization) return "Multitenant organisation";
  if (p.is_service_provider) return "Service provider";
  return "Partner";
}

const DEFAULT_COLUMNS: Column<DefaultRow>[] = [
  { key: "group", header: "Area", accessor: (r) => r.group, filter: "select" },
  { key: "label", header: "Setting", accessor: (r) => r.label },
  { key: "value", header: "Default value", accessor: (r) => r.value, fill: true },
];

const DETAIL_COLUMNS: Column<SettingRow>[] = [
  { key: "group", header: "Area", accessor: (r) => r.group, filter: "select" },
  { key: "label", header: "Setting", accessor: (r) => r.label },
  {
    key: "state",
    header: "Compared with default",
    accessor: (r) => STATE[r.state].word,
    filter: "select",
    render: (r) => <Mark {...STATE[r.state]} />,
  },
  {
    key: "partner",
    header: "Partner",
    accessor: (r) => r.partner ?? "Inherits the default",
    fill: true,
    fillShare: "w-1/2",
  },
  { key: "default", header: "Default", accessor: (r) => r.default, fill: true, fillShare: "w-1/2" },
];

export default function CrossTenantPage() {
  const { demoLoaded } = useDemoStatus();
  const [data, setData] = useState<CrossTenantView | null>(null);
  const [forbidden, setForbidden] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    api<CrossTenantView>("/inventory/cross-tenant")
      .then((d) => {
        if (!live) return;
        setData(d);
        setSelected((s) => (s && d.partners.some((p) => p.tenant_id === s) ? s : null));
      })
      .catch((e) => {
        if (!live) return;
        if (e instanceof ApiError && e.status === 403) setForbidden(true);
        else setError(e instanceof Error ? e.message : "Couldn't load cross-tenant access");
      });
    return () => {
      live = false;
    };
  }, [demoLoaded]);

  const columns = useMemo<Column<PartnerRow>[]>(() => {
    const setting = (key: string, header: string): Column<PartnerRow> => {
      const find = (r: PartnerRow) => r.settings.find((s) => s.key === key);
      return {
        key,
        header,
        accessor: (r) => {
          const s = find(r);
          return s ? STATE[s.state].word : null;
        },
        filter: "select",
        render: (r) => <SettingCell s={find(r)} />,
      };
    };
    return [
      {
        key: "name",
        header: "Partner",
        accessor: (r) => partnerName(r),
        fill: true,
        render: (r) => (
          <span className="block min-w-0">
            <TenantName
              name={r.name}
              domain={[r.default_domain_name ?? r.inferred_domains[0] ?? null, partnerType(r) !== "Partner" ? partnerType(r) : null]
                .filter(Boolean)
                .join(" · ") || null}
              tenantId={r.tenant_id}
              notFound={r.not_found}
              source={r.name_source}
              compact
            />
          </span>
        ),
      },
      {
        key: "status",
        header: "Status",
        accessor: (r) => STATUS[r.status].word,
        filter: "select",
        render: (r) => <Mark {...STATUS[r.status]} />,
      },
      {
        key: "differences",
        header: "Differences",
        type: "number",
        align: "right",
        accessor: (r) => r.differences,
        filterable: false,
      },
      setting("b2b_collab_inbound", "Collaboration in"),
      setting("b2b_collab_outbound", "Collaboration out"),
      setting("b2b_direct_inbound", "Direct connect in"),
      setting("b2b_direct_outbound", "Direct connect out"),
      setting("trust_mfa", "Trust MFA"),
      setting("trust_compliant_device", "Trust device"),
      setting("auto_redeem_inbound", "Auto-redeem in"),
    ];
  }, []);

  const s = data?.summary;
  const chosen = data?.partners.find((p) => p.tenant_id === selected) ?? null;

  return (
    <div className="mx-auto max-w-[1600px] space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Cross-tenant access</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Partner organisations with their own cross-tenant access settings, compared with the
          default policy. A setting a partner doesn't set inherits the default. Select a partner
          for every setting.
        </p>
        {data?.freshness.collected_at && (
          <p className="mt-1 text-xs text-slate-400 dark:text-slate-500">
            Collected {fmtDateTime(data.freshness.collected_at)}
          </p>
        )}
      </div>

      {error && (
        <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">
          {error}
        </div>
      )}

      {forbidden && (
        <EmptyState title="Cross-tenant access is for administrators">
          Ask your administrator if you need this view.
        </EmptyState>
      )}

      {data && !data.has_default && data.partners.length === 0 && (
        <>
          <EmptyState title="No cross-tenant access data yet">
            This page fills in once the Cross-tenant access collector (
            <code className="font-mono text-xs">entra.cross_tenant</code>) has run. It needs the{" "}
            <code className="font-mono text-xs">Policy.Read.All</code> and{" "}
            <code className="font-mono text-xs">CrossTenantInformation.ReadBasic.All</code>{" "}
            permissions.
            {data.freshness.last_run_status && data.freshness.last_run_reason && (
              <span className="mt-2 block">Last run: {data.freshness.last_run_reason}</span>
            )}
          </EmptyState>
          {demoLoaded === false && (
            <div className="flex flex-wrap gap-3">
              <LoadDemoDataButton />
            </div>
          )}
        </>
      )}

      {data && s && (data.has_default || data.partners.length > 0) && (
        <>
          <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-5">
            <KpiCard label="Partners" value={s.partners} hint="With their own configuration" />
            <KpiCard
              label="Differ from default"
              value={s.differ}
              hint={`${s.default_only} use defaults only`}
              info="Partners with at least one setting that is set explicitly to something other than the default."
            />
            <KpiCard
              label="Direct connect inbound set"
              value={s.direct_connect_inbound_set}
              hint="Partner-specific"
              info="Partners with their own B2B direct connect inbound setting (matching or not)."
            />
            <KpiCard
              label="Trust partner MFA differently"
              value={s.trust_mfa_differs}
              hint="Inbound trust"
            />
            <KpiCard
              label="Unnamed tenants"
              value={s.unnamed}
              hint="Name couldn't be found"
              info="Graph found no tenant name for these IDs, or the lookup hasn't succeeded yet."
            />
          </div>

          <div className="card p-4">
            <h2 className="mb-3 text-lg font-semibold">Partners</h2>
            {data.partners.length === 0 ? (
              <EmptyState title="No partner configurations">
                Only the default policy is set: every organisation gets the defaults.
              </EmptyState>
            ) : (
              <DataTable
                columns={columns}
                rows={data.partners}
                getRowKey={(r) => r.tenant_id}
                initialSort={{ key: "name", dir: "asc" }}
                filterable
                onRowClick={(r) => setSelected((cur) => (cur === r.tenant_id ? null : r.tenant_id))}
                rowClassName={(r) =>
                  `cursor-pointer ${r.tenant_id === selected ? "bg-brand-50 dark:bg-brand-900/30" : ""}`
                }
                maxBodyHeight="max(24rem, calc(100vh - 26rem))"
              />
            )}
            <p className="mt-3 text-xs text-slate-500 dark:text-slate-400">
              ◆ differs from the default · ● set, same as the default · ○ inherits the default.
              Hover a cell for the values.
            </p>
          </div>

          {chosen && (
            <div className="card p-6" data-testid="cross-tenant-detail">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <h2 className="text-lg font-semibold" title={chosen.not_found ? TENANT_NOT_FOUND_HINT : undefined}>
                    {partnerName(chosen)}
                  </h2>
                  <p className="flex flex-wrap items-center gap-1 text-sm text-slate-500 dark:text-slate-400">
                    {chosen.default_domain_name ? `${chosen.default_domain_name} · ` : ""}
                    <span className="font-mono text-xs">{chosen.tenant_id}</span>
                    <CopyButton text={chosen.tenant_id} label="Copy ID" />
                    <span>· {partnerType(chosen)}</span>
                  </p>
                </div>
                <Mark {...STATUS[chosen.status]} />
              </div>
              <div className="mt-4">
                <DataTable
                  columns={DETAIL_COLUMNS}
                  rows={chosen.settings}
                  getRowKey={(r) => r.key}
                  initialSort={{ key: "group", dir: "asc" }}
                  filterable
                />
              </div>
            </div>
          )}

          {data.has_default && (
            <div className="card p-4">
              <h2 className="mb-3 text-lg font-semibold">Default policy</h2>
              <DataTable
                columns={DEFAULT_COLUMNS}
                rows={data.default}
                getRowKey={(r) => r.key}
                initialSort={{ key: "group", dir: "asc" }}
                filterable
              />
            </div>
          )}
        </>
      )}
    </div>
  );
}
