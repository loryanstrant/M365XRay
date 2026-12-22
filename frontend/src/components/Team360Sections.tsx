import { useEffect, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { GroupFreshness } from "../api/groups";
import { APP_KIND, type TeamsAppKind } from "../api/teamsApps";
import CollapsibleCard from "./CollapsibleCard";
import DataTable, { type Column } from "./DataTable";
import EmptyState from "./EmptyState";
import { useAuth } from "../auth/AuthContext";
import { fmtDate } from "../lib/format";

// Types for /inventory/teams/{id}, /inventory/shared-channels/team/{id} and
// /inventory/teams-apps/teams/{id} (api/routers/teams.py, teams_apps.py).
interface TeamInfo {
  id: string;
  is_archived: boolean | null;
  specialization: string | null;
  classification: string | null;
  web_url: string | null;
  owners_count: number | null;
  members_count: number | null;
  guests_count: number | null;
  allow_private_channels: boolean | null;
  is_membership_limited_to_owners: boolean | null;
  member_settings: Record<string, unknown> | null;
  guest_settings: Record<string, unknown> | null;
  messaging_settings: Record<string, unknown> | null;
  fun_settings: Record<string, unknown> | null;
  discovery_settings: Record<string, unknown> | null;
  settings_collected_at: string | null;
  channels_collected_at: string | null;
}
interface ChannelItem {
  id: string;
  display_name: string | null;
  membership_type: string;
  is_incoming: boolean;
  is_archived: boolean | null;
  files_site_url: string | null;
  files_site_id?: string | null;
  files_web_url: string | null;
  web_url: string | null;
  last_message_at: string | null;
  messages_checked_at: string | null;
}
interface TeamResponse {
  team: TeamInfo;
  channels: ChannelItem[];
  freshness: GroupFreshness;
}
interface SharedChannelItem {
  id: string;
  display_name: string | null;
  direction: "hosted" | "incoming";
  host_tenant_name: string | null;
  files_site_url: string | null;
  members_readable: boolean;
}
interface SharedMember {
  user_id: string;
  display_name: string | null;
  email: string | null;
  roles: string[];
  is_external: boolean;
  tenant_name: string | null;
  tenant_id: string | null;
  channel_id: string;
  channel_name: string | null;
}
interface SharedResponse {
  channels: SharedChannelItem[];
  members: SharedMember[];
}
interface InstalledApp {
  kind: TeamsAppKind;
  installation_id: string;
  teams_app_id: string | null;
  display_name: string | null;
  publisher: string | null;
  version: string | null;
  azure_ad_app_id: string | null;
  entra_app_id: string | null;
  requested_rsc_count: number;
  consented_rsc: unknown[];
}
interface RscGrant {
  client_app_id: string | null;
  entra_app_id: string | null;
  permission: string | null;
  type: string | null;
  is_write: boolean;
  description: string | null;
}
interface AppsResponse {
  installed_apps: InstalledApp[];
  grants: RscGrant[];
  note: string;
}

const CHANNEL_TYPE: Record<string, string> = { standard: "Standard", private: "Private", shared: "Shared" };
const PUBLISHER: Record<string, string> = {
  store: "Teams store",
  organization: "Your organisation",
  sideloaded: "Sideloaded",
};

function words(key: string): string {
  const s = key.replace(/([a-z])([A-Z])/g, "$1 $2").replace(/_/g, " ").toLowerCase();
  return s.charAt(0).toUpperCase() + s.slice(1);
}

function Flag({ v }: { v: unknown }) {
  if (typeof v === "boolean") return <>{v ? "✓ Yes" : "✕ No"}</>;
  if (v === null || v === undefined || v === "") return <>—</>;
  return <>{String(v)}</>;
}

function SettingsGroup({ title, values }: { title: string; values: Record<string, unknown> | null }) {
  const entries = Object.entries(values ?? {}).filter(([, v]) => typeof v !== "object" || v === null);
  if (entries.length === 0) return null;
  return (
    <div>
      <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">{title}</h3>
      <dl className="mt-2 space-y-1 text-sm">
        {entries.map(([k, v]) => (
          <div key={k} className="flex justify-between gap-3">
            <dt className="text-slate-600 dark:text-slate-300">{words(k)}</dt>
            <dd className="whitespace-nowrap font-medium">
              <Flag v={v} />
            </dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

function ExtLink({ href, children }: { href: string | null; children: ReactNode }) {
  if (!href) return <>—</>;
  return (
    <a
      href={href}
      target="_blank"
      rel="noreferrer noopener"
      className="break-all font-medium text-brand-700 hover:underline dark:text-brand-400"
    >
      {children} ↗
    </a>
  );
}

function AppLink({ entra, children }: { entra: string | null; children: ReactNode }) {
  if (!entra) return <>{children}</>;
  return (
    <Link to={`/apps/${encodeURIComponent(entra)}`} className="font-medium text-brand-700 hover:underline dark:text-brand-400">
      {children}
    </Link>
  );
}

const CHANNEL_COLUMNS: Column<ChannelItem>[] = [
  { key: "name", header: "Channel", accessor: (c) => c.display_name, render: (c) => <span className="font-medium">{c.display_name || "(No name)"}</span> },
  {
    key: "type",
    header: "Membership",
    filter: "select",
    accessor: (c) => (c.is_incoming ? "Shared (incoming)" : CHANNEL_TYPE[c.membership_type] ?? c.membership_type),
  },
  {
    key: "state",
    header: "State",
    filter: "select",
    accessor: (c) => (c.is_archived ? "Archived" : "Active"),
    render: (c) => (
      <span className="whitespace-nowrap">
        <span aria-hidden>{c.is_archived ? "▲" : "●"}</span> {c.is_archived ? "Archived" : "Active"}
      </span>
    ),
  },
  {
    key: "message",
    header: "Last message",
    type: "date",
    accessor: (c) => c.last_message_at,
    render: (c) => (
      <span className={`whitespace-nowrap ${c.last_message_at ? "" : "text-slate-500 dark:text-slate-400"}`}>
        {c.last_message_at ? fmtDate(c.last_message_at) : c.messages_checked_at ? "No messages" : c.is_incoming ? "Not readable" : "Not collected"}
      </span>
    ),
  },
  {
    key: "files",
    header: "Files site",
    accessor: (c) => c.files_site_url,
    render: (c) => (
      <span className="inline-flex items-center gap-3">
        <ExtLink href={c.files_web_url || c.files_site_url}>Open</ExtLink>
        {c.files_site_id && (
          <Link to={`/sharepoint-sites/${encodeURIComponent(c.files_site_id)}`} className="text-brand-700 hover:underline dark:text-brand-400">
            Site 360
          </Link>
        )}
      </span>
    ),
  },
];

const SHARED_COLUMNS: Column<SharedChannelItem>[] = [
  { key: "name", header: "Channel", accessor: (c) => c.display_name, render: (c) => <span className="font-medium">{c.display_name || "(No name)"}</span> },
  { key: "dir", header: "Direction", filter: "select", accessor: (c) => (c.direction === "hosted" ? "Hosted here" : "Incoming") },
  { key: "host", header: "Host tenant", accessor: (c) => c.host_tenant_name },
  { key: "files", header: "Files site", accessor: (c) => c.files_site_url, render: (c) => <ExtLink href={c.files_site_url}>Open</ExtLink> },
];

const MEMBER_COLUMNS: Column<SharedMember>[] = [
  { key: "name", header: "Member", accessor: (m) => m.display_name || m.email || m.user_id },
  { key: "email", header: "Email", accessor: (m) => m.email },
  { key: "channel", header: "Channel", filter: "select", accessor: (m) => m.channel_name },
  { key: "role", header: "Role", filter: "select", accessor: (m) => (m.roles.length ? m.roles.join(", ") : "member") },
  {
    key: "ext",
    header: "From",
    filter: "select",
    accessor: (m) => (m.is_external ? "External" : "This tenant"),
    render: (m) => (
      <span className="whitespace-nowrap">
        <span aria-hidden>{m.is_external ? "▲" : "●"}</span> {m.is_external ? `External${m.tenant_name ? ` (${m.tenant_name})` : ""}` : "This tenant"}
      </span>
    ),
  },
];

const APP_COLUMNS: Column<InstalledApp>[] = [
  {
    key: "name",
    header: "App",
    accessor: (a) => a.display_name,
    render: (a) => <AppLink entra={a.entra_app_id}>{a.display_name || "(No name)"}</AppLink>,
  },
  { key: "kind", header: "Classification", filter: "select", accessor: (a) => APP_KIND[a.kind] },
  { key: "pub", header: "Source", filter: "select", accessor: (a) => PUBLISHER[a.publisher ?? ""] ?? a.publisher },
  { key: "ver", header: "Version", accessor: (a) => a.version },
  { key: "req", header: "RSC requested", type: "number", align: "right", accessor: (a) => a.requested_rsc_count },
  { key: "cons", header: "RSC consented", type: "number", align: "right", accessor: (a) => a.consented_rsc.length },
];

const GRANT_COLUMNS: Column<RscGrant>[] = [
  { key: "perm", header: "Permission", accessor: (g) => g.permission, render: (g) => <code className="text-xs">{g.permission}</code> },
  {
    key: "app",
    header: "Granted to app",
    accessor: (g) => g.client_app_id,
    render: (g) => <AppLink entra={g.entra_app_id}>{g.client_app_id || "—"}</AppLink>,
  },
  { key: "type", header: "Type", filter: "select", accessor: (g) => (g.type ? words(g.type) : null) },
  {
    key: "write",
    header: "Access",
    filter: "select",
    accessor: (g) => (g.is_write ? "Can change" : "Read only"),
    render: (g) => (
      <span className="whitespace-nowrap">
        <span aria-hidden>{g.is_write ? "▲" : "○"}</span> {g.is_write ? "Can change" : "Read only"}
      </span>
    ),
  },
  { key: "desc", header: "What it allows", accessor: (g) => g.description },
];

function Body({ children }: { children: ReactNode }) {
  return <div className="-mx-6 mt-3">{children}</div>;
}

/**
 * The Team half of the Group / Team 360: team settings, channels, shared
 * channels and external members, installed apps and RSC grants. Each part
 * reads an existing API; a part the signed-in person can't see (apps are
 * admin-only) is left out rather than shown as an error.
 */
export default function Team360Sections({ groupId }: { groupId: string }) {
  const { user } = useAuth();
  const [team, setTeam] = useState<TeamResponse | null | undefined>(undefined);
  const [shared, setShared] = useState<SharedResponse | null>(null);
  const [apps, setApps] = useState<AppsResponse | null>(null);
  const id = encodeURIComponent(groupId);

  useEffect(() => {
    let live = true;
    setTeam(undefined);
    setShared(null);
    setApps(null);
    api<TeamResponse>(`/inventory/teams/${id}`)
      .then((d) => live && setTeam(d))
      .catch((e) => live && setTeam(e instanceof ApiError && e.status === 404 ? null : null));
    api<SharedResponse>(`/inventory/shared-channels/team/${id}`)
      .then((d) => live && setShared(d))
      .catch(() => undefined);
    if (user?.is_admin) {
      api<AppsResponse>(`/inventory/teams-apps/teams/${id}`)
        .then((d) => live && setApps(d))
        .catch(() => undefined);
    }
    return () => {
      live = false;
    };
  }, [id, user?.is_admin]);

  if (team === undefined) return null;
  if (team === null) {
    return (
      <CollapsibleCard id="team-360" title="Team" summary="Not collected yet">
        <p className="mt-3 text-sm text-slate-500 dark:text-slate-400">
          This group's team hasn't been collected yet. Run <strong>Teams</strong> on the Collectors page.
        </p>
      </CollapsibleCard>
    );
  }
  const t = team.team;
  const typeCount = (k: string) => team.channels.filter((c) => c.membership_type === k).length;
  const sharedRows = shared?.channels ?? [];
  const memberRows = shared?.members ?? [];
  const externals = memberRows.filter((m) => m.is_external).length;

  return (
    <>
      <CollapsibleCard
        id="team-settings"
        title="Team settings"
        summary={t.is_archived ? "▲ Archived" : "● Active"}
      >
        <dl className="mt-3 grid grid-cols-1 gap-x-6 gap-y-4 sm:grid-cols-2 lg:grid-cols-4">
          <div>
            <dt className="text-xs font-medium uppercase tracking-wide text-slate-500 dark:text-slate-400">State</dt>
            <dd className="mt-1 text-sm">{t.is_archived ? "▲ Archived (read-only)" : "● Active"}</dd>
          </div>
          <div>
            <dt className="text-xs font-medium uppercase tracking-wide text-slate-500 dark:text-slate-400">Private channels allowed</dt>
            <dd className="mt-1 text-sm"><Flag v={t.allow_private_channels} /></dd>
          </div>
          <div>
            <dt className="text-xs font-medium uppercase tracking-wide text-slate-500 dark:text-slate-400">Membership limited to owners</dt>
            <dd className="mt-1 text-sm"><Flag v={t.is_membership_limited_to_owners} /></dd>
          </div>
          <div>
            <dt className="text-xs font-medium uppercase tracking-wide text-slate-500 dark:text-slate-400">Open in Teams</dt>
            <dd className="mt-1 text-sm"><ExtLink href={t.web_url}>Team</ExtLink></dd>
          </div>
        </dl>
        <div className="mt-5 grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-4">
          <SettingsGroup title="Members" values={t.member_settings} />
          <SettingsGroup title="Guests" values={t.guest_settings} />
          <SettingsGroup title="Messaging" values={t.messaging_settings} />
          <SettingsGroup title="Fun" values={t.fun_settings} />
          <SettingsGroup title="Discovery" values={t.discovery_settings} />
        </div>
        {t.settings_collected_at && (
          <p className="mt-3 text-xs text-slate-500 dark:text-slate-400">As of {fmtDate(t.settings_collected_at)}</p>
        )}
      </CollapsibleCard>

      <CollapsibleCard
        id="team-channels"
        title="Channels"
        summary={`${team.channels.length} (${typeCount("standard")} standard, ${typeCount("private")} private, ${typeCount("shared")} shared)`}
      >
        {team.channels.length === 0 ? (
          <div className="mt-3">
            <EmptyState title="No channels collected">Run <strong>Teams channels</strong> on the Collectors page.</EmptyState>
          </div>
        ) : (
          <Body>
            <DataTable columns={CHANNEL_COLUMNS} rows={team.channels} getRowKey={(c) => c.id} searchPlaceholder="Search channels" />
          </Body>
        )}
      </CollapsibleCard>

      {sharedRows.length > 0 && (
        <CollapsibleCard
          id="team-shared"
          title="Shared channels and external members"
          summary={`${sharedRows.length} channel${sharedRows.length === 1 ? "" : "s"}, ${externals} external member${externals === 1 ? "" : "s"}`}
        >
          <Body>
            <DataTable columns={SHARED_COLUMNS} rows={sharedRows} getRowKey={(c) => c.id} searchPlaceholder="Search shared channels" />
          </Body>
          {memberRows.length > 0 ? (
            <Body>
              <DataTable columns={MEMBER_COLUMNS} rows={memberRows} getRowKey={(m) => `${m.channel_id}/${m.user_id}`} searchPlaceholder="Search members" />
            </Body>
          ) : (
            <p className="mt-3 text-sm text-slate-500 dark:text-slate-400">
              No members collected. Members of channels hosted by another tenant can't be read.
            </p>
          )}
          <p className="mt-3 text-xs text-slate-500 dark:text-slate-400">
            All shared channels and partner tenants: <Link to="/shared-channels" className="underline">Shared channels</Link>.
          </p>
        </CollapsibleCard>
      )}

      {user?.is_admin && apps && (
        <CollapsibleCard
          id="team-apps"
          title="Installed apps and RSC grants"
          summary={`${apps.installed_apps.length} named entries including features, ${apps.grants.length} grant${apps.grants.length === 1 ? "" : "s"}`}
        >
          {apps.installed_apps.length === 0 ? (
            <div className="mt-3">
              <EmptyState title="No named installs recorded">
                This does not rule out store installs.
              </EmptyState>
            </div>
          ) : (
            <Body>
              <DataTable columns={APP_COLUMNS} rows={apps.installed_apps} getRowKey={(a) => a.installation_id} searchPlaceholder="Search apps" />
            </Body>
          )}
          {apps.grants.length > 0 && (
            <Body>
              <DataTable columns={GRANT_COLUMNS} rows={apps.grants} getRowKey={(g) => `${g.client_app_id}/${g.permission}/${g.type}`} searchPlaceholder="Search grants" />
            </Body>
          )}
          <p className="mt-3 text-xs text-slate-500 dark:text-slate-400">
            {apps.note} <Link to="/teams-apps?scope=all" className="underline">All Teams apps and permissions</Link>.
          </p>
        </CollapsibleCard>
      )}
    </>
  );
}
