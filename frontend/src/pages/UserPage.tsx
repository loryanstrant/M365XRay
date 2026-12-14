import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { Link, useParams } from "react-router-dom";
import AskAboutButton from "../components/AskAboutButton";
import { api, ApiError } from "../api/client";
import type {
  DirectReportsResponse,
  OwnedGroup,
  UserChange,
  UserDevice,
  UserDevicesResponse,
  UserDetailResponse,
  UserLicence,
  UserSummary,
} from "../api/users";
import type { FootprintResponse } from "../api/footprint";
import { useAuth } from "../auth/AuthContext";
import { FootprintCell, FootprintKpis, FootprintSections, Section } from "../components/Footprint";
import { AssetCard } from "../components/PersonalOverview";
import DataTable, { type Column } from "../components/DataTable";
import EmptyState from "../components/EmptyState";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { fmtDate, fmtDateTime } from "../lib/format";
import { osLabel, StateBadge, trustLabel, YesNo } from "./DevicesPage";
import { GROUP_TYPE_LABEL } from "../api/groups";
import { GroupTypeBadge } from "./GroupsPage";
import { AccountBadge, UserTypeBadge, UsersFreshnessLine } from "./UsersPage";

function Detail({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs font-medium uppercase tracking-wide text-slate-500 dark:text-slate-400">{label}</dt>
      <dd className="mt-1 break-words text-sm text-slate-900 dark:text-slate-100">{children}</dd>
    </div>
  );
}

function yesNo(v: boolean | null | undefined): string {
  if (v === null || v === undefined) return "—";
  return v ? "Yes" : "No";
}

function BackLink() {
  const { user } = useAuth();
  const [to, label] = user?.is_adoption ? ["/users", "Users"] : user?.is_manager ? ["/my-team", "My team"] : ["/me", "My M365"];
  return (
    <Link to={to} className="text-sm font-medium text-brand-700 hover:underline dark:text-brand-400">
      ‹ {label}
    </Link>
  );
}

function PersonLink({ person }: { person: UserSummary }) {
  return (
    <div className="min-w-0">
      <Link
        to={`/users/${encodeURIComponent(person.id)}`}
        className="block truncate font-medium text-brand-700 hover:underline dark:text-brand-400"
      >
        {person.display_name || person.user_principal_name || person.id}
      </Link>
      <div className="truncate text-xs text-slate-500 dark:text-slate-400">
        {[person.job_title, person.department].filter(Boolean).join(" · ") || person.user_principal_name}
      </div>
    </div>
  );
}

const FIELD_LABEL: Record<string, string> = {
  account_enabled: "Account enabled",
  department: "Department",
  job_title: "Job title",
  manager_id: "Manager",
  assigned_sku_ids: "Licences",
  user_type: "User type",
  company_name: "Company",
  office_location: "Office",
  country: "Country",
  display_name: "Display name",
};

function showValue(v: unknown): string {
  if (v === null || v === undefined || v === "") return "—";
  if (typeof v === "boolean") return v ? "Yes" : "No";
  if (Array.isArray(v)) return v.length ? v.join(", ") : "—";
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}

function changeText(c: UserChange): string {
  if (c.change === "added") return "First collected";
  if (c.change === "removed" || c.change === "deleted") return "Removed from the tenant";
  if (c.change === "restored") return "Restored";
  const field = c.field ? FIELD_LABEL[c.field] ?? c.field : "Changed";
  return `${field}: ${showValue(c.old)} → ${showValue(c.new)}`;
}

/** Sections with this many rows or more start collapsed. */
const COLLAPSE_AT = 8;

const inventory = [
  ["onedrive_gb", "onedrive", "OneDrive"],
  ["power_apps", "power-apps", "Power Platform"],
  ["power_automate", "power-automate", "Power Platform"],
  ["pbi_items", "power-bi", "Power BI"],
];

function UserInventory({ fp }: { fp: FootprintResponse | null }) {
  const nav = useRef<HTMLElement>(null);
  const [targets, setTargets] = useState(new Map<string, HTMLButtonElement>());

  // Index the sections actually rendered, including optional and role-specific cards.
  useLayoutEffect(() => {
    const buttons = nav.current?.parentElement?.querySelectorAll<HTMLButtonElement>("button[data-detail-section]");
    const next = new Map(Array.from(buttons ?? [], (button) => [button.dataset.detailSection!, button] as const));
    if (next.size !== targets.size || Array.from(next).some(([title, button]) => targets.get(title) !== button)) {
      setTargets(next);
    }
  });

  function jump(title: string) {
    const button = targets.get(title);
    if (!button) return;
    if (button.getAttribute("aria-expanded") === "false") button.click();
    button.focus({ preventScroll: true });
    requestAnimationFrame(() => button.scrollIntoView({ block: "start" }));
  }

  return (
    <nav ref={nav} aria-label="User inventory" className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-xl font-semibold">Inventory</h2>
        <select className="input max-w-full sm:w-auto" aria-label="Jump to section" value=""
          onChange={(e) => jump(e.target.value)}>
          <option value="" disabled>Jump to section…</option>
          {Array.from(targets.keys(), (title) => <option key={title}>{title}</option>)}
        </select>
      </div>
      {fp && (
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          {inventory.map(([key, slug, title]) => {
            const column = fp.columns.find((c) => c.key === key);
            return column && <AssetCard key={key} slug={slug} label={column.label}
              value={<FootprintCell column={column} value={fp.footprint[key]} />} onClick={() => jump(title)} />;
          })}
        </div>
      )}
    </nav>
  );
}

const muted = "px-5 py-4 text-sm text-slate-500 dark:text-slate-400";

function licenceFailed(l: UserLicence): boolean {
  return !!l.assignment_error || (l.assignment_state ?? "").toLowerCase() === "error";
}

function GroupLink({ id, children }: { id: string; children: ReactNode }) {
  const { user } = useAuth();
  return user?.is_adoption ? (
    <Link className="font-medium text-brand-700 hover:underline dark:text-brand-400" to={`/groups/${encodeURIComponent(id)}`}>
      {children}
    </Link>
  ) : <span>{children}</span>;
}

const licenceColumns: Column<UserLicence>[] = [
  {
    key: "name",
    header: "Licence",
    accessor: (l) => l.name || l.sku_id,
    render: (l) => (
      <div>
        <div className="font-medium text-slate-800 dark:text-slate-100">{l.name || l.sku_id}</div>
        {l.name && <div className="font-mono text-xs text-slate-500 dark:text-slate-400">{l.sku_id}</div>}
      </div>
    ),
  },
  {
    key: "assigned",
    header: "Assigned",
    filter: "select",
    accessor: (l) => (l.assigned_directly ? "Direct" : l.assigned_by_groups.length ? "Through a group" : ""),
    render: (l) => (
      <div className="flex flex-col gap-1 text-slate-600 dark:text-slate-300">
        {l.assigned_directly && <span>Direct</span>}
        {l.assigned_by_groups.map((g) => (
          <GroupLink key={g} id={g}>Through a group</GroupLink>
        ))}
        {!l.assigned_directly && l.assigned_by_groups.length === 0 && <span>—</span>}
      </div>
    ),
  },
  { key: "plans", header: "Plans off", type: "number", align: "right", accessor: (l) => l.disabled_plans.length },
  {
    key: "state",
    header: "State",
    filter: "select",
    accessor: (l) => (licenceFailed(l) ? "Error" : l.assignment_state || "Active"),
    render: (l) =>
      licenceFailed(l) ? (
        <span className="inline-flex items-center gap-1 text-red-700 dark:text-red-400" title={l.assignment_error ?? undefined}>
          <span aria-hidden>✕</span>Error{l.assignment_error ? `: ${l.assignment_error}` : ""}
        </span>
      ) : (
        <span className="inline-flex items-center gap-1 text-emerald-700 dark:text-emerald-400">
          <span aria-hidden>✓</span>
          {l.assignment_state || "Active"}
        </span>
      ),
  },
];

const groupColumns: Column<OwnedGroup>[] = [
  {
    key: "name",
    header: "Name",
    accessor: (g) => g.display_name || "(No name)",
    render: (g) => (
      <div>
        <GroupLink id={g.id}>{g.display_name || "(No name)"}</GroupLink>
        {g.mail && <div className="text-xs text-slate-500 dark:text-slate-400">{g.mail}</div>}
      </div>
    ),
  },
  {
    key: "type",
    header: "Type",
    filter: "select",
    accessor: (g) => (g.group_type ? GROUP_TYPE_LABEL[g.group_type as keyof typeof GROUP_TYPE_LABEL] ?? g.group_type : ""),
    render: (g) => <GroupTypeBadge type={g.group_type} />,
  },
  {
    key: "team",
    header: "Team",
    filter: "select",
    accessor: (g) => (g.is_team ? "Team" : "Not a team"),
    render: (g) =>
      g.is_team ? (
        <span className="text-xs text-emerald-700 dark:text-emerald-400">
          <span aria-hidden>✓</span> Team
        </span>
      ) : (
        <span className="text-xs text-slate-500 dark:text-slate-400">
          <span aria-hidden>✕</span> Not a team
        </span>
      ),
  },
];

const deviceColumns: Column<UserDevice>[] = [
  {
    key: "name",
    header: "Device",
    accessor: (d) => d.display_name || "(No name)",
    render: (d) => (
      <Link
        to={`/devices?q=${encodeURIComponent(d.display_name ?? "")}`}
        className="font-medium text-brand-700 hover:underline dark:text-brand-400"
        title="Open on the Devices page"
      >
        {d.display_name || "(No name)"}
      </Link>
    ),
  },
  {
    key: "relationship",
    header: "Relationship",
    filter: "select",
    accessor: (d) => d.relationships.map((r) => (r === "owner" ? "Registered owner" : "Registered user")).join(" and "),
  },
  { key: "os", header: "Operating system", filter: "select", accessor: (d) => osLabel(d.operating_system) },
  { key: "trust", header: "Join type", filter: "select", accessor: (d) => trustLabel(d.trust_type) },
  {
    key: "managed",
    header: "Managed",
    filter: "select",
    accessor: (d) => (d.is_managed === null ? "Not reported" : d.is_managed ? "Yes" : "No"),
    render: (d) => <YesNo value={d.is_managed} />,
  },
  {
    key: "compliant",
    header: "Compliant",
    filter: "select",
    accessor: (d) => (d.is_compliant === null ? "Not reported" : d.is_compliant ? "Yes" : "No"),
    render: (d) => <YesNo value={d.is_compliant} />,
  },
  {
    key: "state",
    header: "Last sign-in",
    type: "date",
    accessor: (d) => d.last_sign_in,
    render: (d) => (
      <div>
        <StateBadge state={d.state} />
        {d.last_sign_in && <div className="text-xs text-slate-500 dark:text-slate-400">{fmtDate(d.last_sign_in)}</div>}
      </div>
    ),
  },
];

const reportColumns: Column<UserSummary>[] = [
  {
    key: "name",
    header: "Name",
    accessor: (p) => p.display_name || p.user_principal_name || p.id,
    render: (p) => <PersonLink person={p} />,
  },
  { key: "title", header: "Job title", filter: "select", accessor: (p) => p.job_title },
  { key: "dept", header: "Department", filter: "select", accessor: (p) => p.department },
];

const changeColumns: Column<UserChange>[] = [
  { key: "when", header: "When", type: "date", accessor: (c) => c.recorded_at, render: (c) => <span className="whitespace-nowrap tabular-nums">{fmtDateTime(c.recorded_at)}</span> },
  { key: "text", header: "Change", accessor: (c) => changeText(c) },
];

const roleColumns: Column<NonNullable<FootprintResponse["admin"]>["roles"]["items"][number]>[] = [
  { key: "name", header: "Role", accessor: (r) => r.name },
  { key: "kind", header: "Assignment", filter: "select", accessor: (r) => (r.kind === "active" ? "Active" : "Eligible") },
  {
    key: "permanence",
    header: "Duration",
    filter: "select",
    accessor: (r) => (r.permanent ? "Permanent" : "Time-bound"),
  },
  { key: "end", header: "Ends", type: "date", accessor: (r) => r.end_at, render: (r) => (r.end_at ? fmtDate(r.end_at) : "—") },
  { key: "member", header: "Through", filter: "select", accessor: (r) => r.member_type },
];

/** Admin only (issue #157): admin roles active or eligible, permanent or time-bound, and the last sign-in. */
function AdminDetailSection({ admin }: { admin: NonNullable<FootprintResponse["admin"]> }) {
  const roles = admin.roles;
  return (
    <Section title="Admin detail" defaultOpen>
      <dl className="grid grid-cols-2 gap-4 p-5 text-sm sm:grid-cols-4">
        <Detail label="Last sign-in">{admin.last_sign_in ? fmtDateTime(admin.last_sign_in) : "Never or not collected"}</Detail>
        <Detail label="Last successful sign-in">
          {admin.last_successful_sign_in ? fmtDateTime(admin.last_successful_sign_in) : "Never or not collected"}
        </Detail>
        <Detail label="Active roles">{roles.available ? roles.active : "Not collected"}</Detail>
        <Detail label="Eligible roles">{roles.available ? roles.eligible : "Not collected"}</Detail>
      </dl>
      {!roles.available ? (
        <p className={muted}>Not collected. {roles.reason}</p>
      ) : roles.items.length === 0 ? (
        <p className={muted}>No admin roles are assigned to this person.</p>
      ) : (
        <DataTable
          columns={roleColumns}
          rows={roles.items}
          getRowKey={(r) => r.id}
          initialSort={{ key: "name", dir: "asc" }}
          filterable
        />
      )}
      <h3 className="px-5 pt-4 text-sm font-semibold">Apps this person consented to ({admin.delegated_grants.items.length})</h3>
      {!admin.delegated_grants.available ? (
        <p className={muted}>Not collected. {admin.delegated_grants.reason}</p>
      ) : admin.delegated_grants.items.length === 0 ? (
        <p className={muted}>No delegated consents.</p>
      ) : (
        <DataTable
          columns={[
            { key: "name", header: "App", accessor: (g) => g.name },
            { key: "scope", header: "Scopes", accessor: (g) => g.scope },
            { key: "write", header: "Write access", filter: "select", accessor: (g) => (g.write ? "Yes" : "No") },
          ]}
          rows={admin.delegated_grants.items}
          getRowKey={(g) => g.id}
          initialSort={{ key: "name", dir: "asc" }}
          filterable
        />
      )}
      <h3 className="px-5 pt-4 text-sm font-semibold">Concerns about this person ({admin.concerns.items.length})</h3>
      {admin.concerns.items.length === 0 ? (
        <p className={muted}>No open findings.</p>
      ) : (
        <DataTable
          columns={[
            { key: "check", header: "Check", accessor: (c) => c.check_id },
            { key: "severity", header: "Severity", filter: "select", accessor: (c) => c.severity },
          ]}
          rows={admin.concerns.items}
          getRowKey={(c) => c.id}
          initialSort={{ key: "check", dir: "asc" }}
          filterable
        />
      )}
    </Section>
  );
}

export default function UserPage() {
  const { id = "" } = useParams<{ id: string }>();
  const { demoLoaded } = useDemoStatus();
  const [data, setData] = useState<UserDetailResponse | null>(null);
  const [reports, setReports] = useState<DirectReportsResponse | null>(null);
  // Devices are admin-only on the server (the Devices page is); others never ask.
  const { user: me } = useAuth();
  const isAdmin = !!me?.is_admin;
  const [devices, setDevices] = useState<UserDevicesResponse | null>(null);
  const [fp, setFp] = useState<FootprintResponse | null>(null);
  const [notFound, setNotFound] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    setNotFound(false);
    setError(null);
    setReports(null);
    setDevices(null);
    setFp(null);
    const path = `/inventory/users/${encodeURIComponent(id)}`;
    api<UserDetailResponse>(path)
      .then((d) => {
        if (!live) return;
        setData(d);
        api<FootprintResponse>(`${path}/footprint`)
          .then((r) => live && setFp(r))
          .catch(() => live && setFp(null));
        if (isAdmin) {
          api<UserDevicesResponse>(`${path}/devices`)
            .then((r) => live && setDevices(r))
            .catch(() => live && setDevices({ items: [], total: 0 }));
        }
        if (d.direct_report_count > 0) {
          api<DirectReportsResponse>(`${path}/direct-reports`)
            .then((r) => live && setReports(r))
            .catch(() => live && setReports({ items: [], total: 0 }));
        }
      })
      .catch((e) => {
        if (!live) return;
        // Out of scope is 404 on the server, exactly like a user that doesn't exist.
        if (e instanceof ApiError && e.status === 404) setNotFound(true);
        else setError(e instanceof Error ? e.message : "Couldn't load the user");
      });
    return () => {
      live = false;
    };
  }, [id, demoLoaded, isAdmin]);

  if (notFound) {
    return (
      <div className="space-y-6">
        <BackLink />
        <h1 className="text-2xl font-bold">User not found</h1>
        <EmptyState title="We couldn't find this user">
          This account is no longer available in your reporting scope.
        </EmptyState>
      </div>
    );
  }

  if (error) {
    return (
      <div className="space-y-6">
        <BackLink />
        <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">
          {error}
        </div>
      </div>
    );
  }

  if (!data || data.user.id !== id.toLowerCase()) {
    return (
      <div className="space-y-6">
        <BackLink />
        <div className="text-sm text-slate-500 dark:text-slate-400">Loading…</div>
      </div>
    );
  }

  const u = data.user;
  const signIn = data.sign_in_activity;
  const owned = data.owned_groups ?? [];
  const isGuest = (u.user_type ?? "").toLowerCase() === "guest";

  return (
    <div className="space-y-6">
      <BackLink />

      <div>
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-2xl font-bold">{u.display_name || "(No name)"}</h1>
          {me?.is_adoption && <AskAboutButton type="user" id={u.id} />}
          {u.deleted_at && (
            <span className="inline-flex items-center gap-1 rounded-full bg-red-50 px-2 py-0.5 text-xs font-semibold text-red-700 dark:bg-red-900/30 dark:text-red-300">
              <span aria-hidden>✕</span> Deleted {fmtDate(u.deleted_at)}
            </span>
          )}
        </div>
        <div className="mt-2 flex flex-wrap items-center gap-3 text-sm">
          <UserTypeBadge type={u.user_type} />
          <AccountBadge enabled={u.account_enabled} />
          {u.job_title && <span className="text-slate-600 dark:text-slate-300">{u.job_title}</span>}
        </div>
        <p className="mt-2 text-sm text-slate-500 dark:text-slate-400">{u.user_principal_name}</p>
        <div className="mt-2">
          <UsersFreshnessLine freshness={data.freshness} />
        </div>
      </div>

      <UserInventory fp={fp} />

      <div className="grid grid-cols-1 items-start gap-6 xl:grid-cols-2">
        <Section title="Identity">
          <dl className="grid grid-cols-1 gap-x-6 gap-y-4 p-5 sm:grid-cols-2">
            <Detail label="Display name">{u.display_name || "—"}</Detail>
            <Detail label="User principal name">{u.user_principal_name || "—"}</Detail>
            <Detail label="Given name">{u.given_name || "—"}</Detail>
            <Detail label="Surname">{u.surname || "—"}</Detail>
            <Detail label="Email address">{u.mail || "—"}</Detail>
            <Detail label="Job title">{u.job_title || "—"}</Detail>
            <Detail label="Department">{u.department || "—"}</Detail>
            <Detail label="Company">{u.company_name || "—"}</Detail>
            <Detail label="Office">{u.office_location || "—"}</Detail>
            <Detail label="City">{u.city || "—"}</Detail>
            <Detail label="Country">{u.country || "—"}</Detail>
            <Detail label="Usage location">{u.usage_location || "—"}</Detail>
            {u.employee_type && <Detail label="Employee type">{u.employee_type}</Detail>}
            <Detail label="Synced from on-premises">{yesNo(u.on_premises_sync_enabled)}</Detail>
            <Detail label="Created">{fmtDate(u.created_date_time)}</Detail>
            {isGuest && (
              <>
                <Detail label="Invitation state">{u.external_user_state || "—"}</Detail>
                <Detail label="Invitation state changed">{fmtDate(u.external_user_state_change_date_time)}</Detail>
              </>
            )}
            <Detail label="Object ID">
              <span className="font-mono text-xs">{u.id}</span>
            </Detail>
          </dl>
        </Section>

        <div className="space-y-6">
          <Section title="Sign-in activity">
            <dl className="grid grid-cols-1 gap-x-6 gap-y-4 p-5 sm:grid-cols-2">
              {signIn.available ? (
                <>
                  <Detail label="Last sign-in (any)">{u.last_sign_in ? fmtDateTime(u.last_sign_in) : "Never"}</Detail>
                  <Detail label="Last interactive sign-in">{fmtDateTime(u.last_sign_in_date_time)}</Detail>
                  <Detail label="Last non-interactive sign-in">
                    {fmtDateTime(u.last_non_interactive_sign_in_date_time)}
                  </Detail>
                  <Detail label="Last successful sign-in">{fmtDateTime(u.last_successful_sign_in_date_time)}</Detail>
                </>
              ) : (
                <div className="sm:col-span-2">
                  <Detail label="Last sign-in">n/a — {signIn.reason ?? "sign-in activity wasn't collected."}</Detail>
                </div>
              )}
            </dl>
          </Section>

          <Section title="Manager">
            <div className="p-5 text-sm">
              {data.manager ? (
                me?.is_adoption ? <PersonLink person={data.manager} /> :
                  <span>{data.manager.display_name || data.manager.user_principal_name}</span>
              ) : u.manager_id ? (
                <span className="text-slate-500 dark:text-slate-400">
                  Not in the collected users (<span className="font-mono text-xs">{u.manager_id}</span>)
                </span>
              ) : (
                <span className="text-slate-500 dark:text-slate-400">No manager set</span>
              )}
            </div>
          </Section>
        </div>
      </div>

      <Section
        title="Licences"
        count={data.licences.length}
        defaultOpen={data.licences.length < COLLAPSE_AT}
      >
        {data.licences.length === 0 ? (
          <p className={muted}>No licences assigned.</p>
        ) : (
          <>
            <DataTable
              columns={licenceColumns}
              rows={data.licences}
              getRowKey={(l) => l.sku_id}
              initialSort={{ key: "name", dir: "asc" }}
              filterable
            />
            {data.licences.some((l) => !l.name) && (
              <p className="px-5 pb-4 pt-2 text-xs text-slate-500 dark:text-slate-400">
                Licences show their SKU ID until the Licences collector has run.
              </p>
            )}
          </>
        )}
      </Section>

      <Section
        title="Direct reports"
        count={data.direct_report_count}
        defaultOpen={data.direct_report_count < COLLAPSE_AT}
      >
        {data.direct_report_count === 0 ? (
          <p className={muted}>No direct reports</p>
        ) : !reports ? (
          <p className={muted}>Loading…</p>
        ) : (
          <DataTable
            columns={reportColumns}
            rows={reports.items}
            getRowKey={(p) => p.id}
            initialSort={{ key: "name", dir: "asc" }}
            filterable
          />
        )}
      </Section>

      {isAdmin && (
        <Section
          key={devices ? "loaded" : "loading"}
          title="Devices"
          count={devices?.total}
          defaultOpen={(devices?.total ?? 0) < COLLAPSE_AT}
        >
          {!devices ? (
            <p className={muted}>Loading…</p>
          ) : devices.items.length === 0 ? (
            <p className={muted}>
              Not a registered owner or user of any device. Devices come from the{" "}
              <Link to="/devices" className="font-semibold underline">
                Devices
              </Link>{" "}
              collector.
            </p>
          ) : (
            <DataTable
              columns={deviceColumns}
              rows={devices.items}
              getRowKey={(d) => d.id}
              initialSort={{ key: "name", dir: "asc" }}
              filterable
            />
          )}
        </Section>
      )}

      {/* Later sections render only once their data exists (sites, apps … follow). */}
      {owned.length > 0 && (
        <Section title="Groups owned" count={owned.length} defaultOpen={owned.length < COLLAPSE_AT}>
          <DataTable
            columns={groupColumns}
            rows={owned}
            getRowKey={(g) => g.id}
            initialSort={{ key: "name", dir: "asc" }}
            filterable
          />
        </Section>
      )}

      {fp && (
        <>
          <FootprintKpis
            columns={fp.columns}
            values={fp.footprint}
            state={fp.footprint_state}
            keys={["groups_owned", "mailbox_percent", "devices", "photo"]}
          />
          <FootprintSections data={fp} ownView={fp.is_self} hideGroups />
          {fp.admin && <AdminDetailSection admin={fp.admin} />}
        </>
      )}

      {data.changes.length > 0 && (
        <Section title="Recent changes" count={data.changes.length} defaultOpen={data.changes.length < COLLAPSE_AT}>
          {/* A change log is read newest first, so it sorts by date rather than A to Z. */}
          <DataTable
            columns={changeColumns}
            rows={data.changes}
            getRowKey={(c, i) => i}
            initialSort={{ key: "when", dir: "desc" }}
            filterable
          />
        </Section>
      )}
    </div>
  );
}
