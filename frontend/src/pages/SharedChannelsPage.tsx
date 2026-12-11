import { useEffect, useMemo, useState } from "react";
import { api } from "../api/client";
import ConcernFilterBanner, { useConcernParam } from "../components/ConcernFilterBanner";
import DataTable, { type Column } from "../components/DataTable";
import { LoadDemoDataButton } from "../components/DemoDataCard";
import EmptyState from "../components/EmptyState";
import KpiCard from "../components/KpiCard";
import TenantName from "../components/TenantName";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { fmtDate, fmtDateTime } from "../lib/format";

// Types for /inventory/shared-channels (api/routers/teams.py).
interface ChannelRow {
  id: string;
  team_id: string;
  team_name: string | null;
  display_name: string | null;
  direction: "hosted" | "incoming";
  host_tenant_id: string | null;
  host_tenant_name: string | null;
  is_archived: boolean | null;
  created_date_time: string | null;
  files_site_url: string | null;
  members_readable: boolean;
  internal_members: number | null;
  external_members: number | null;
  shared_with_teams: number;
  partner_tenants: string[];
}

interface TenantRow {
  tenant_id: string;
  display_name: string | null;
  default_domain_name: string | null;
  name_status: string | null;
  /** Best name across Graph, partner configuration and member domains (null: nothing names it). */
  name: string | null;
  name_label: string;
  name_source: "graph" | "partner" | "member_domain" | "none";
  not_found: boolean;
  inferred_domains: string[];
  is_configured_partner: boolean | null;
  hosted_channel_count: number;
  incoming_channel_count: number;
  external_member_count: number;
  inbound_profile_count: number | null;
  outbound_user_count: number | null;
}

interface MemberRow {
  user_id: string;
  display_name: string | null;
  email: string | null;
  roles: string[];
  is_external: boolean;
  tenant_id: string | null;
  tenant_name: string | null;
  channel_id: string;
  team_id: string;
  channel_name: string | null;
}

interface Freshness {
  collected_at: string | null;
  last_run_at: string | null;
  last_run_status: string | null;
  last_run_reason: string | null;
  detail: { profile_sharing?: string };
}

interface SharedView {
  channels: ChannelRow[];
  tenants: TenantRow[];
  members: MemberRow[];
  members_truncated: boolean;
  summary: {
    hosted_channels: number;
    incoming_channels: number;
    external_tenants: number;
    internal_members: number;
    external_members: number;
    channels_with_external_members: number;
    inbound_profiles: number | null;
    outbound_profiles: number | null;
  };
  freshness: { channels: Freshness; tenants: Freshness };
}

const tenantName = (name: string | null, id: string | null) => name ?? id ?? "Unknown tenant";
const dash = (n: number | null) => (n === null ? "Not readable" : n);

/** Shape plus word, never colour alone. */
function Mark({ external, ext, int }: { external: boolean; ext: string; int: string }) {
  return external ? (
    <span className="inline-flex items-center gap-1 whitespace-nowrap text-amber-700 dark:text-amber-300">
      <span aria-hidden>◆</span> {ext}
    </span>
  ) : (
    <span className="inline-flex items-center gap-1 whitespace-nowrap text-slate-600 dark:text-slate-300">
      <span aria-hidden>●</span> {int}
    </span>
  );
}

const nameCell = (primary: string, secondary: string | null) => (
  <span className="block min-w-0">
    <span className="block truncate font-medium text-slate-900 dark:text-slate-100">{primary}</span>
    {secondary && (
      <span className="block truncate text-xs text-slate-500 dark:text-slate-400">{secondary}</span>
    )}
  </span>
);

const CHANNEL_COLUMNS: Column<ChannelRow>[] = [
  {
    key: "name",
    header: "Channel",
    accessor: (r) => r.display_name,
    fill: true,
    render: (r) => nameCell(r.display_name ?? "Unnamed channel", r.team_name),
  },
  {
    key: "direction",
    header: "Direction",
    accessor: (r) => (r.direction === "hosted" ? "Hosted here" : "Hosted by a partner"),
    filter: "select",
    render: (r) => (
      <Mark external={r.direction === "incoming"} ext="Hosted by a partner" int="Hosted here" />
    ),
  },
  {
    key: "tenants",
    header: "Partner tenants",
    accessor: (r) => r.partner_tenants.join(", "),
    render: (r) => r.partner_tenants.join(", ") || "—",
  },
  {
    key: "internal",
    header: "Internal members",
    type: "number",
    align: "right",
    accessor: (r) => r.internal_members,
    render: (r) => dash(r.internal_members),
    filterable: false,
  },
  {
    key: "external",
    header: "External members",
    type: "number",
    align: "right",
    accessor: (r) => r.external_members,
    render: (r) => dash(r.external_members),
    filterable: false,
  },
  {
    key: "sharedWith",
    header: "Shared with teams",
    type: "number",
    align: "right",
    accessor: (r) => r.shared_with_teams,
    filterable: false,
  },
  {
    key: "state",
    header: "State",
    accessor: (r) => (r.is_archived ? "Archived" : "Active"),
    filter: "select",
  },
  {
    key: "site",
    header: "Files site",
    accessor: (r) => r.files_site_url,
    render: (r) =>
      r.files_site_url ? (
        <a
          href={r.files_site_url}
          target="_blank"
          rel="noreferrer"
          className="text-brand-600 hover:underline dark:text-brand-300"
        >
          Open site
        </a>
      ) : (
        "—"
      ),
    filterable: false,
  },
];

const TENANT_COLUMNS: Column<TenantRow>[] = [
  {
    key: "name",
    header: "Tenant",
    accessor: (r) => r.name_label,
    fill: true,
    render: (r) => (
      <TenantName
        name={r.name}
        domain={r.default_domain_name ?? r.inferred_domains[0] ?? null}
        tenantId={r.tenant_id}
        notFound={r.not_found}
        source={r.name_source}
      />
    ),
  },
  {
    key: "partner",
    header: "Cross-tenant settings",
    accessor: (r) => (r.is_configured_partner ? "Configured partner" : "Default policy only"),
    filter: "select",
    render: (r) => (
      <Mark external={!r.is_configured_partner} ext="Default policy only" int="Configured partner" />
    ),
  },
  { key: "hosted", header: "Our channels shared with them", type: "number", align: "right",
    accessor: (r) => r.hosted_channel_count, filterable: false },
  { key: "incoming", header: "Their channels shared with us", type: "number", align: "right",
    accessor: (r) => r.incoming_channel_count, filterable: false },
  { key: "members", header: "Their people in our channels", type: "number", align: "right",
    accessor: (r) => r.external_member_count, filterable: false },
  { key: "inbound", header: "Shared profiles in", type: "number", align: "right",
    accessor: (r) => r.inbound_profile_count, render: (r) => dash(r.inbound_profile_count),
    filterable: false },
  { key: "outbound", header: "Our people shared out", type: "number", align: "right",
    accessor: (r) => r.outbound_user_count, render: (r) => dash(r.outbound_user_count),
    filterable: false },
];

const MEMBER_COLUMNS: Column<MemberRow>[] = [
  {
    key: "name",
    header: "Member",
    accessor: (r) => r.display_name ?? r.email,
    fill: true,
    render: (r) => nameCell(r.display_name ?? r.email ?? r.user_id, r.display_name ? r.email : null),
  },
  {
    key: "kind",
    header: "Origin",
    accessor: (r) => (r.is_external ? "External" : "Internal"),
    filter: "select",
    render: (r) => <Mark external={r.is_external} ext="External" int="Internal" />,
  },
  {
    key: "tenant",
    header: "Home tenant",
    accessor: (r) => tenantName(r.tenant_name, r.tenant_id),
    filter: "select",
  },
  { key: "channel", header: "Channel", accessor: (r) => r.channel_name, fill: true },
  {
    key: "role",
    header: "Role",
    accessor: (r) => (r.roles.includes("owner") ? "Owner" : "Member"),
    filter: "select",
  },
];

export default function SharedChannelsPage() {
  const { demoLoaded } = useDemoStatus();
  const concern = useConcernParam();
  const [data, setData] = useState<SharedView | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    api<SharedView>(`/inventory/shared-channels${concern ? `?concern=${encodeURIComponent(concern)}` : ""}`)
      .then((d) => live && setData(d))
      .catch((e) => live && setError(e instanceof Error ? e.message : "Couldn't load shared channels"));
    return () => {
      live = false;
    };
  }, [demoLoaded, concern]);

  const s = data?.summary;
  const empty = data && data.channels.length === 0 && data.tenants.length === 0 && !concern;
  const profileNote = data?.freshness.tenants.detail.profile_sharing;
  const shown = useMemo(() => data?.members ?? [], [data]);

  return (
    <div className="mx-auto max-w-[1600px] space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Shared channels</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Teams channels shared across tenants: the channels hosted here and the ones partners share
          with you, the partner tenants, and who is in them (people from this tenant against people
          from other tenants).
        </p>
        {data?.freshness.channels.collected_at && (
          <p className="mt-1 text-xs text-slate-400 dark:text-slate-500">
            Collected {fmtDateTime(data.freshness.channels.collected_at)}
          </p>
        )}
      </div>

      <ConcernFilterBanner />

      {error && (
        <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">
          {error}
        </div>
      )}

      {empty && (
        <>
          <EmptyState title="No shared channel data yet">
            This page fills in once the Channels (<code className="font-mono text-xs">teams.channels</code>),
            Shared channels (<code className="font-mono text-xs">teams.shared_channels</code>) and External
            tenants (<code className="font-mono text-xs">teams.external_tenants</code>) collectors have run.
            They need the <code className="font-mono text-xs">Channel.ReadBasic.All</code>,{" "}
            <code className="font-mono text-xs">ChannelMember.Read.All</code> and{" "}
            <code className="font-mono text-xs">CrossTenantUserProfileSharing.Read.All</code> permissions.
            {data.freshness.channels.last_run_reason && (
              <span className="mt-2 block">Last run: {data.freshness.channels.last_run_reason}</span>
            )}
          </EmptyState>
          {demoLoaded === false && (
            <div className="flex flex-wrap gap-3">
              <LoadDemoDataButton />
            </div>
          )}
        </>
      )}

      {data && s && !empty && (
        <>
          <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">
            <KpiCard label="Shared channels hosted here" value={s.hosted_channels}
              hint={`${s.channels_with_external_members} with external members`} />
            <KpiCard label="Channels shared with you" value={s.incoming_channels}
              hint="Hosted by partner tenants"
              info="Members of these channels belong to the host tenant, so they can't be listed here." />
            <KpiCard label="Partner tenants" value={s.external_tenants}
              hint="Channels or shared profiles" />
            <KpiCard label="Internal members" value={s.internal_members} hint="In channels hosted here" />
            <KpiCard label="External members" value={s.external_members}
              hint="From other tenants, in channels hosted here" />
            <KpiCard label="Profiles shared" value={`${s.inbound_profiles ?? "—"} in · ${s.outbound_profiles ?? "—"} out`}
              hint="B2B direct connect"
              info="People from other tenants who shared their profile with this tenant (in) and this tenant's people who shared theirs with another tenant (out). Beta API." />
          </div>

          {profileNote && profileNote !== "collected" && (
            <p className="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-800 dark:bg-amber-950 dark:text-amber-200">
              <span aria-hidden>◆</span> Profile sharing is {profileNote}.
            </p>
          )}

          <div className="card p-4">
            <h2 className="mb-3 text-lg font-semibold">Channels</h2>
            <DataTable
              columns={CHANNEL_COLUMNS}
              rows={data.channels}
              getRowKey={(r) => `${r.team_id}|${r.id}`}
              initialSort={{ key: "name", dir: "asc" }}
              filterable
              emptyMessage="No shared channels."
              maxBodyHeight="max(20rem, calc(100vh - 26rem))"
            />
            <p className="mt-3 text-xs text-slate-500 dark:text-slate-400">
              ◆ hosted by a partner · ● hosted here. Private and shared channels created here have
              their own SharePoint site.
            </p>
          </div>

          <div className="card p-4">
            <h2 className="mb-3 text-lg font-semibold">Partner tenants</h2>
            <DataTable
              columns={TENANT_COLUMNS}
              rows={data.tenants}
              getRowKey={(r) => r.tenant_id}
              initialSort={{ key: "name", dir: "asc" }}
              filterable
              emptyMessage="No partner tenants."
            />
          </div>

          <div className="card p-4">
            <h2 className="mb-3 text-lg font-semibold">Members of channels hosted here</h2>
            <DataTable
              columns={MEMBER_COLUMNS}
              rows={shown}
              getRowKey={(r) => `${r.team_id}|${r.channel_id}|${r.user_id}`}
              initialSort={{ key: "name", dir: "asc" }}
              filterable
              emptyMessage="No members."
              maxBodyHeight="max(20rem, calc(100vh - 26rem))"
            />
            {data.members_truncated && (
              <p className="mt-3 text-xs text-slate-500 dark:text-slate-400">
                Showing the first {shown.length} members; the figures above count everyone.
              </p>
            )}
            <p className="mt-3 text-xs text-slate-500 dark:text-slate-400">
              ◆ from another tenant · ● from this tenant. Last shared with partners: {" "}
              {fmtDate(data.freshness.tenants.collected_at)}.
            </p>
          </div>
        </>
      )}
    </div>
  );
}
