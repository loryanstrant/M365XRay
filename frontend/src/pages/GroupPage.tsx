import { useEffect, useState, type ReactNode } from "react";
import { Link, useParams } from "react-router-dom";
import AskAboutButton from "../components/AskAboutButton";
import { api, ApiError } from "../api/client";
import {
  OWNERS_NOT_SUPPORTED_NOTE,
  type GroupDetailResponse,
  type GroupOwner,
  type GroupSettings,
} from "../api/groups";
import DataTable, { type Column } from "../components/DataTable";
import EmptyState from "../components/EmptyState";
import GroupActivityCard from "../components/GroupActivityCard";
import CollapsibleCard from "../components/CollapsibleCard";
import KpiCard from "../components/KpiCard";
import Team360Sections from "../components/Team360Sections";
import type { GroupPlansResponse, PlannerPlanItem } from "../api/planner";
import { LastTaskCell, TasksCell } from "./PlannerPage";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { fmtDate, fmtDateTime } from "../lib/format";
import { FreshnessLine, GroupTypeBadge, LastRunWarning, visibilityLabel } from "./GroupsPage";

const PRINCIPAL_LABEL: Record<string, string> = {
  user: "User",
  service_principal: "Service principal",
  group: "Group",
  other: "Other",
};

function Chip({ mark, children }: { mark: string; children: ReactNode }) {
  return (
    <span className="inline-flex items-center gap-1 whitespace-nowrap rounded-full bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-700 dark:bg-slate-700 dark:text-slate-200">
      <span aria-hidden>{mark}</span>
      {children}
    </span>
  );
}

/** Activity state (issue #39): shape plus word, never colour alone. Tolerates states it doesn't know. */
function activityLabel(state: string): string {
  const s = state.replace(/_/g, " ").toLowerCase();
  return s.charAt(0).toUpperCase() + s.slice(1);
}

function activityMark(state: string): string {
  const s = state.toLowerCase();
  if (s.includes("inactive") || s.includes("stale") || s.includes("dormant")) return "▲";
  if (s.includes("active")) return "●";
  return "○";
}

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

function count(n: number | null | undefined): string {
  return n === null || n === undefined ? "—" : n.toLocaleString();
}

function settingFlag(v: boolean | null | undefined): ReactNode {
  if (v === null || v === undefined) return "—";
  return v ? "✓ Yes" : "✕ No";
}

function SettingsSection({ group, details }: { group: { group_type: string }; details: GroupSettings | null }) {
  if (group.group_type !== "m365") return null;
  const refused = details?.settings_status === "forbidden";
  return (
    <CollapsibleCard id="group-settings" title="Settings">
      {!details ? (
        <p className="mt-3 text-sm text-slate-500 dark:text-slate-400">
          Not collected yet. Run <strong>Group details</strong> on the Collectors page.
        </p>
      ) : (
        <>
          {refused && (
            <p className="mt-3 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-800 dark:bg-amber-900/20 dark:text-amber-200">
              ▲ These settings couldn't be read: Microsoft Graph refused the request. They need the{" "}
              <code>Group.Read.All</code> permission itself; <code>Directory.Read.All</code> isn't enough.
            </p>
          )}
          <dl className="mt-4 grid grid-cols-1 gap-x-6 gap-y-4 sm:grid-cols-2">
            <Detail label="Hidden from address lists">{settingFlag(details.hide_from_address_lists)}</Detail>
            <Detail label="Hidden from Outlook">{settingFlag(details.hide_from_outlook_clients)}</Detail>
            <Detail label="Allows external senders">{settingFlag(details.allow_external_senders)}</Detail>
            <Detail label="Auto-subscribes new members">{settingFlag(details.auto_subscribe_new_members)}</Detail>
            <div className="sm:col-span-2">
              <Detail label="SharePoint site">
                {details.site_web_url ? (
                  <>
                    <a
                      href={details.site_web_url}
                      target="_blank"
                      rel="noreferrer noopener"
                      className="break-all font-medium text-brand-700 hover:underline dark:text-brand-400"
                    >
                      {details.site_display_name || details.site_web_url} ↗
                    </a>
                    {details.site_id && (
                      <Link
                        to={`/sharepoint-sites/${encodeURIComponent(details.site_id)}`}
                        className="ml-3 whitespace-nowrap text-sm font-medium text-brand-700 hover:underline dark:text-brand-400"
                      >
                        Open Site 360
                      </Link>
                    )}
                  </>
                ) : details.site_status === "none" ? (
                  "No site has been created for this group"
                ) : details.site_status === "error" ? (
                  "▲ Couldn't be read"
                ) : (
                  "—"
                )}
              </Detail>
            </div>
          </dl>
          {details.settings_collected_at && (
            <p className="mt-3 text-xs text-slate-500 dark:text-slate-400">
              As of {fmtDate(details.settings_collected_at)}
            </p>
          )}
        </>
      )}
    </CollapsibleCard>
  );
}

function BackLink() {
  return (
    <Link to="/groups" className="text-sm font-medium text-brand-700 hover:underline dark:text-brand-400">
      ‹ Groups &amp; Teams
    </Link>
  );
}

function OwnerName({ owner }: { owner: GroupOwner }) {
  const name = owner.display_name || owner.user_principal_name || owner.id;
  if (owner.principal_type === "user") {
    return (
      <Link
        to={`/users/${encodeURIComponent(owner.id)}`}
        className="font-medium text-brand-700 hover:underline dark:text-brand-400"
      >
        {name}
      </Link>
    );
  }
  if (owner.principal_type === "group") {
    return (
      <Link
        to={`/groups/${encodeURIComponent(owner.id)}`}
        className="font-medium text-brand-700 hover:underline dark:text-brand-400"
      >
        {name}
      </Link>
    );
  }
  return <span className="font-medium text-slate-800 dark:text-slate-100">{name}</span>;
}

const OWNER_COLUMNS: Column<GroupOwner>[] = [
  {
    key: "name",
    header: "Name",
    accessor: (o) => o.display_name || o.user_principal_name || o.id,
    render: (o) => <OwnerName owner={o} />,
  },
  {
    key: "upn",
    header: "User principal name",
    accessor: (o) => o.user_principal_name,
    render: (o) => <span className="break-all">{o.user_principal_name || "—"}</span>,
  },
  {
    key: "type",
    header: "Type",
    filter: "select",
    accessor: (o) => PRINCIPAL_LABEL[o.principal_type] ?? o.principal_type,
    className: "whitespace-nowrap",
  },
];

const PLAN_COLUMNS: Column<PlannerPlanItem>[] = [
  { key: "title", header: "Plan", accessor: (p) => p.title, render: (p) => <span className="font-medium">{p.title || "(No title)"}</span> },
  { key: "buckets", header: "Buckets", type: "number", align: "right", accessor: (p) => p.bucket_count },
  { key: "tasks", header: "Tasks", type: "number", align: "right", accessor: (p) => p.task_count, render: (p) => <TasksCell plan={p} /> },
  { key: "open", header: "Open", type: "number", align: "right", accessor: (p) => p.open_task_count },
  {
    key: "last",
    header: "Last task created",
    type: "date",
    accessor: (p) => p.last_task_created,
    render: (p) => <LastTaskCell plan={p} recentDays={90} />,
  },
];

export default function GroupPage() {
  const { id = "" } = useParams<{ id: string }>();
  const { demoLoaded } = useDemoStatus();
  const [data, setData] = useState<GroupDetailResponse | null>(null);
  const [notFound, setNotFound] = useState(false);
  const [forbidden, setForbidden] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [plans, setPlans] = useState<GroupPlansResponse | null>(null);

  useEffect(() => {
    let live = true;
    setPlans(null);
    api<GroupPlansResponse>(`/inventory/planner/group/${encodeURIComponent(id)}`)
      .then((d) => live && setPlans(d))
      .catch(() => live && setPlans(null));
    return () => {
      live = false;
    };
  }, [id, demoLoaded]);

  useEffect(() => {
    let live = true;
    setNotFound(false);
    setError(null);
    api<GroupDetailResponse>(`/inventory/groups/${encodeURIComponent(id)}`)
      .then((d) => live && setData(d))
      .catch((e) => {
        if (!live) return;
        if (e instanceof ApiError && e.status === 404) setNotFound(true);
        else if (e instanceof ApiError && e.status === 403) setForbidden(true);
        else setError(e instanceof Error ? e.message : "Couldn't load the group");
      });
    return () => {
      live = false;
    };
  }, [id, demoLoaded]);

  if (notFound) {
    return (
      <div className="space-y-6">
        <BackLink />
        <h1 className="text-2xl font-bold">Group not found</h1>
        <EmptyState title="We couldn't find this group">
          It may have been removed before the first collection, or the link is wrong. Search for it on{" "}
          <Link to="/groups" className="font-semibold underline">
            Groups &amp; Teams
          </Link>
          .
        </EmptyState>
      </div>
    );
  }

  if (forbidden) {
    return (
      <div className="space-y-6">
        <BackLink />
        <EmptyState title="Organisation-wide views aren't included in your access">
          Ask your administrator if you need the groups inventory.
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

  if (!data || data.group.id !== id) {
    return (
      <div className="space-y-6">
        <BackLink />
        <div className="text-sm text-slate-500 dark:text-slate-400">Loading…</div>
      </div>
    );
  }

  const g = data.group;
  const ownersSupported = data.owners_supported;
  const needsOwner = ownersSupported && data.owners.length === 0;

  return (
    <div className="space-y-6">
      <BackLink />

      <div>
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-2xl font-bold">{g.display_name || "(No name)"}</h1>
          <AskAboutButton type="group" id={g.id} />
          {g.deleted_at && (
            <span className="inline-flex items-center gap-1 rounded-full bg-red-50 px-2 py-0.5 text-xs font-semibold text-red-700 dark:bg-red-900/30 dark:text-red-300">
              <span aria-hidden>✕</span> Deleted {fmtDate(g.deleted_at)}
            </span>
          )}
        </div>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <GroupTypeBadge type={g.group_type} />
          {g.is_team && <Chip mark="✓">Team</Chip>}
          {g.is_viva_engage && <Chip mark="✓">Viva Engage</Chip>}
          {g.is_dynamic && <Chip mark="⟳">Dynamic</Chip>}
          {g.activity_state && (
            <span title={g.activity_reason ?? undefined}>
              <Chip mark={activityMark(g.activity_state)}>{activityLabel(g.activity_state)}</Chip>
            </span>
          )}
          {g.visibility && <Chip mark={g.visibility === "Public" ? "○" : "●"}>{visibilityLabel(g.visibility)}</Chip>}
        </div>
        {g.activity_state && g.activity_reason && (
          <p className="mt-2 text-sm text-slate-500 dark:text-slate-400">
            Activity: {activityLabel(g.activity_state)}. {g.activity_reason}
          </p>
        )}
        {g.mail && <p className="mt-2 text-sm text-slate-500 dark:text-slate-400">{g.mail}</p>}
        <div className="mt-2">
          <FreshnessLine freshness={data.freshness} what="Groups" />
        </div>
      </div>

      <LastRunWarning freshness={data.freshness} what="Groups" />

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <KpiCard
          label="Owners"
          value={ownersSupported ? count(g.owner_count ?? data.owners.length) : "n/a"}
          hint={!ownersSupported ? "Managed in Exchange" : needsOwner ? "▲ No owner" : undefined}
          info={ownersSupported ? "People and apps that can manage this group." : OWNERS_NOT_SUPPORTED_NOTE}
        />
        <KpiCard
          label="Members"
          value={count(g.member_count)}
          hint={g.counts_collected_at ? `As of ${fmtDate(g.counts_collected_at)}` : undefined}
          info="Direct members of the group. Members of nested groups aren't counted."
        />
        <KpiCard
          label="Guests"
          value={count(g.guest_count)}
          hint={g.counts_collected_at ? `As of ${fmtDate(g.counts_collected_at)}` : undefined}
          info="Direct members who are guest (external) users."
        />
      </div>

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
        <CollapsibleCard id="group-properties" title="Properties">
          <dl className="mt-4 grid grid-cols-1 gap-x-6 gap-y-4 sm:grid-cols-2">
            <div className="sm:col-span-2">
              <Detail label="Description">{g.description || "—"}</Detail>
            </div>
            <Detail label="Email address">{g.mail || "—"}</Detail>
            <Detail label="Mail nickname">{g.mail_nickname || "—"}</Detail>
            <Detail label="Group types">{g.group_types.length ? g.group_types.join(", ") : "—"}</Detail>
            <Detail label="Visibility">{visibilityLabel(g.visibility)}</Detail>
            <Detail label="Hub">
              {data.hub ? (
                data.hub.name
              ) : data.hub_filter && !data.hub_filter.available ? (
                <span className="text-slate-500 dark:text-slate-400" title={data.hub_filter.reason ?? undefined}>
                  Not collected
                </span>
              ) : (
                "No hub"
              )}
            </Detail>
            <Detail label="Security enabled">{yesNo(g.security_enabled)}</Detail>
            <Detail label="Mail enabled">{yesNo(g.mail_enabled)}</Detail>
            {g.is_dynamic && (
              <>
                <div className="sm:col-span-2">
                  <Detail label="Membership rule">
                    {g.membership_rule ? (
                      <code className="font-mono text-xs">{g.membership_rule}</code>
                    ) : (
                      "—"
                    )}
                  </Detail>
                </div>
                <Detail label="Rule processing">{g.membership_rule_processing_state || "—"}</Detail>
              </>
            )}
            <Detail label="Created">{fmtDate(g.created_date_time)}</Detail>
            <Detail label="Expires">{fmtDate(g.expiration_date_time)}</Detail>
            <Detail label="Renewed">{fmtDate(g.renewed_date_time)}</Detail>
            <Detail label="Sensitivity labels">
              {g.sensitivity_labels.length ? g.sensitivity_labels.join(", ") : "—"}
            </Detail>
            {g.classification && <Detail label="Classification">{g.classification}</Detail>}
            <Detail label="Role-assignable">{yesNo(g.is_assignable_to_role)}</Detail>
            <Detail label="Synced from on-premises">{yesNo(g.on_premises_sync_enabled)}</Detail>
            {g.resource_provisioning_options.length > 0 && (
              <Detail label="Provisioned resources">{g.resource_provisioning_options.join(", ")}</Detail>
            )}
            <Detail label="First seen run">{g.first_seen_run_id ?? "—"}</Detail>
            <Detail label="Last seen run">{g.last_seen_run_id ?? "—"}</Detail>
            {g.deleted_at && <Detail label="Deleted">{fmtDateTime(g.deleted_at)}</Detail>}
          </dl>
        </CollapsibleCard>

        <SettingsSection group={g} details={data.details} />

        <CollapsibleCard
          id="group-owners"
          title="Owners"
          summary={ownersSupported ? `${count(g.owner_count ?? data.owners.length)}` : "Managed in Exchange"}
        >
          {!ownersSupported ? (
            <div className="pb-2">
              <p className="text-sm text-slate-500 dark:text-slate-400">{OWNERS_NOT_SUPPORTED_NOTE}</p>
            </div>
          ) : data.owners.length === 0 ? (
            <div className="pb-2">
              <EmptyState title="▲ No owners">
                Nobody is accountable for this group. Add at least one owner (two is better) in the Microsoft
                Entra or Microsoft 365 admin centre.
              </EmptyState>
            </div>
          ) : (
            <div className="-mx-6">
              <DataTable
                columns={OWNER_COLUMNS}
                rows={data.owners}
                getRowKey={(o) => o.id}
                searchPlaceholder="Search owners"
              />
            </div>
          )}
        </CollapsibleCard>
      </div>

      {g.group_type === "m365" && plans && (
        <CollapsibleCard
          id="group-planner"
          title="Planner plans"
          summary={`${plans.items.length} basic plan${plans.items.length === 1 ? "" : "s"}`}
        >
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            Basic plans only; <Link to="/planner" className="underline">all plans</Link>.
          </p>
          {plans.items.length === 0 ? (
            <div className="mt-3">
              <EmptyState title="No Planner plans">
                {plans.freshness.collected_at || plans.freshness.last_success_at
                  ? "This group has no basic Planner plans."
                  : "Planner plans haven't been collected yet."}
              </EmptyState>
            </div>
          ) : (
            <div className="-mx-6 mt-3">
              <DataTable
                columns={PLAN_COLUMNS}
                rows={plans.items}
                getRowKey={(p) => p.id}
                searchPlaceholder="Search plans"
              />
            </div>
          )}
        </CollapsibleCard>
      )}
      {g.is_team && <Team360Sections groupId={g.id} />}
      {g.group_type === "m365" && <GroupActivityCard activity={data.activity} signals={data.activity_state} />}
    </div>
  );
}
