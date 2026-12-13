import { useEffect, useState, type ReactNode, type RefObject } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { GroupActivityFields, GroupActivityState } from "../api/groupActivity";
import { groupTypeLabel, OWNERS_NOT_SUPPORTED_NOTE, type GroupDetailResponse, type GroupListItem, type GroupOwner } from "../api/groups";
import type { GroupPlansResponse } from "../api/planner";
import { fmtDateTime } from "../lib/format";
import GroupActivityStateMark, { ACTIVITY_SOURCE_LABEL, ACTIVITY_STATE_LOOK } from "./GroupActivityState";
import InventoryPreview from "./InventoryPreview";
import AskAboutButton from "./AskAboutButton";

// The inventory endpoint includes activity_fields in its paged response, even before a group is opened.
export type PreviewGroup = GroupListItem & Partial<GroupActivityFields>;
export const groupPath = (id: string) => `/groups/${encodeURIComponent(id)}`;
const link = "font-medium text-brand-700 hover:underline dark:text-brand-300";
const sourceLabels: Record<string, string> = {
  ...ACTIVITY_SOURCE_LABEL,
  teams_usage: "Teams activity",
  files: "SharePoint site files and pages",
  lists: "SharePoint lists",
  mailbox: "Group mailbox and calendar",
  engage: "Viva Engage",
};

export function activityDate(value?: string | null, compact = false) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.valueOf())) return "—";
  return date.toLocaleDateString("en-AU", {
    day: "2-digit", month: "short", year: compact && date.getFullYear() === new Date().getFullYear() ? undefined : "numeric",
    timeZone: value.length === 10 ? "UTC" : undefined,
  });
}

function Owner({ owner }: { owner: GroupOwner }) {
  const name = owner.display_name || owner.user_principal_name || owner.id;
  if (owner.principal_type === "user") return <Link className={link} to={`/users/${encodeURIComponent(owner.id)}`}>{name}</Link>;
  if (owner.principal_type === "group") return <Link className={link} to={groupPath(owner.id)}>{name}</Link>;
  return <>{name}</>;
}

function Ownership({ group, owners }: { group: GroupListItem; owners?: GroupOwner[] }) {
  const { owner_count: count, member_count: members, guest_count: guests } = group;
  const missing = group.owners_supported && count === 0;
  return (
    <section className={`space-y-2 rounded-lg p-4 ${missing
      ? "bg-rose-50 text-rose-950 dark:bg-rose-900/40 dark:text-rose-50"
      : "bg-slate-50 dark:bg-slate-900/50"}`}>
      <h4 className={`font-semibold ${missing ? "text-rose-700 dark:text-rose-200" : ""}`}>
        {!group.owners_supported ? "Owners managed in Exchange" : missing ? (
          <><span aria-hidden>⚠</span> No recorded owner</>
        ) : count == null ? "Owners not collected" : `${count.toLocaleString()} ${count === 1 ? "owner" : "owners"}`}
      </h4>
      {!group.owners_supported ? (
        <p className="muted text-xs">{OWNERS_NOT_SUPPORTED_NOTE}</p>
      ) : !missing && owners && owners.length > 0 && (
        <ul>
          {owners.slice(0, 3).map((owner) => <li key={owner.id}><Owner owner={owner} /></li>)}
          {owners.length > 3 && <li><Link className={link} to={groupPath(group.id)}>View all owners ›</Link></li>}
        </ul>
      )}
      <p>
        {members == null ? "Members not collected" : `${members.toLocaleString()} ${members === 1 ? "member" : "members"}`}
        {guests == null ? " · Guests not collected" : `${members == null ? " · " : ", including "}${guests.toLocaleString()} ${guests === 1 ? "guest" : "guests"}`}
        {group.is_dynamic && " · Dynamic membership"}
      </p>
    </section>
  );
}

function Property({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-3 border-b border-slate-200 py-3 dark:border-slate-700">
      <dt className="muted shrink-0">{label}</dt>
      <dd className="min-w-0 text-right font-medium">{children}</dd>
    </div>
  );
}

function Activity({ row, data }: { row: PreviewGroup; data: GroupDetailResponse }) {
  const signals = data.activity_state;
  const date = signals?.last_activity_at ?? row.last_activity_at ?? data.activity?.last_activity_date;
  const source = signals?.last_activity_source ?? row.last_activity_source;
  const state = signals?.activity_state ?? data.group.activity_state ?? row.activity_state;
  return (
    <section>
      <h4 className="text-base font-semibold">Activity</h4>
      <dl className="mt-1">
        <Property label="Last active">
          {date ? activityDate(date) : "No date recorded"}
          {source && <span className="muted block text-xs font-normal">{sourceLabels[source] ?? source}</span>}
        </Property>
        {state && Object.prototype.hasOwnProperty.call(ACTIVITY_STATE_LOOK, state) && (
          <Property label="State">
            <GroupActivityStateMark state={state as GroupActivityState} reason={signals?.activity_reason ?? row.activity_reason} />
          </Property>
        )}
      </dl>
    </section>
  );
}

function Resources({ data, plans, teamUrl }: {
  data: GroupDetailResponse;
  plans: GroupPlansResponse | null | undefined;
  teamUrl: string | null;
}) {
  const { group, details, hub } = data;
  if (group.group_type !== "m365" && !group.is_team && !details && !hub) return null;
  const site = details?.site_display_name || details?.site_web_url || "Open site";
  return (
    <section>
      <h4 className="text-base font-semibold">Connected resources</h4>
      <dl className="mt-1">
        {group.is_team && (
          <Property label="Team">
            {teamUrl && /^https:\/\//i.test(teamUrl) ? (
              <a className={link} href={teamUrl} target="_blank" rel="noopener noreferrer">{group.display_name || "Open team"} ↗</a>
            ) : (
              <Link to={groupPath(group.id)} className={link}>{group.display_name || "Team details"} ›</Link>
            )}
          </Property>
        )}
        {group.is_viva_engage && <Property label="Viva Engage">Community</Property>}
        <Property label="SharePoint site">
          {details?.site_id ? (
            <Link className={link} to={`/sharepoint-sites/${encodeURIComponent(details.site_id)}`}>{site} ›</Link>
          ) : details?.site_web_url && /^https:\/\//i.test(details.site_web_url) ? (
            <a className={link} href={details.site_web_url} target="_blank" rel="noopener noreferrer">{site} ↗</a>
          ) : details?.site_status === "none" ? "No site" : details?.site_status === "error" ? "Couldn’t be read" : "Not collected"}
        </Property>
        {hub && <Property label="Hub">{hub.name}</Property>}
        {group.group_type === "m365" && (
          <Property label="Planner">
            {plans === undefined ? "Loading…" : !plans ? "Unavailable" : plans.items.length ? (
              <details>
                <summary className={`cursor-pointer ${link}`}>
                  {plans.items.length.toLocaleString()} {plans.items.length === 1 ? "plan" : "plans"}
                </summary>
                <ul className="mt-2 max-h-36 overflow-y-auto text-left font-normal">
                  {plans.items.map((plan) => <li key={plan.id}>{plan.title || "(No title)"}</li>)}
                </ul>
              </details>
            ) : plans.freshness.collected_at ? "No basic plans" : "Not collected"}
          </Property>
        )}
      </dl>
    </section>
  );
}

interface Props {
  row: PreviewGroup;
  visibility: string;
  returnFocus: RefObject<HTMLButtonElement>;
  onClose: () => void;
}

/** Keyed by selection in GroupsPage so a late response never describes the next group. */
export default function GroupPreview({ row, visibility, returnFocus, onClose }: Props) {
  const [data, setData] = useState<GroupDetailResponse | null>(null);
  const [plans, setPlans] = useState<GroupPlansResponse | null>();
  const [teamUrl, setTeamUrl] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    const id = encodeURIComponent(row.id);
    api<GroupDetailResponse>(`/inventory/groups/${id}`, { signal })
      .then((result) => { if (!signal.aborted) setData(result); })
      .catch((e) => {
        if (!signal.aborted) setError(e instanceof ApiError && e.status === 403
          ? "You don’t have access to this group’s details."
          : e instanceof ApiError && e.status === 404 ? "Group not found." : "Couldn’t load group details.");
      });
    if (row.group_type === "m365") {
      api<GroupPlansResponse>(`/inventory/planner/group/${id}`, { signal })
        .then((result) => { if (!signal.aborted) setPlans(result); })
        .catch(() => { if (!signal.aborted) setPlans(null); });
    }
    if (row.is_team) {
      api<{ team: { web_url: string | null } }>(`/inventory/teams/${id}`, { signal })
        .then((result) => { if (!signal.aborted) setTeamUrl(result.team.web_url); })
        .catch(() => { /* Team 360 is still available through the group route. */ });
    }
    return () => controller.abort();
  }, [row.id, row.group_type, row.is_team]);

  const group = data?.group ?? row;
  const name = group.display_name || group.mail || "(No name)";
  return (
    <InventoryPreview
      id="group-preview"
      title="Group preview"
      selection={name}
      returnFocus={returnFocus}
      onClose={onClose}
      detailPath={groupPath(row.id)}
      detailLabel="Open full group details"
      footer={data && (
        <>
          <AskAboutButton type="group" id={row.id} />
          {data.freshness.collected_at && <p className="muted text-xs">Collected {fmtDateTime(data.freshness.collected_at)}</p>}
        </>
      )}
    >
      <div className="flex items-center gap-3">
        <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-brand-100 text-brand-700 dark:bg-brand-900/70 dark:text-brand-300">
          <svg aria-hidden width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round">
            <circle cx="12" cy="7" r="3" />
            <path d="M7 20v-2a5 5 0 0 1 10 0v2H7ZM5 6a3 3 0 0 0 0 6m14-6a3 3 0 0 1 0 6M4 15q-3 0-3 4h3m16-4q3 0 3 4h-3" />
          </svg>
        </span>
        <div className="min-w-0">
          <h3 className="text-xl font-bold">{name}</h3>
          <p className="muted mt-1">{groupTypeLabel(group.group_type)} group · {visibility}</p>
        </div>
      </div>
      <Ownership group={group} owners={data?.owners} />
      {error ? <p role="alert" className="text-rose-700 dark:text-rose-300">{error}</p> : data ? (
        <>
          <Activity row={row} data={data} />
          <Resources data={data} plans={plans} teamUrl={teamUrl} />
        </>
      ) : <p role="status" className="muted">Loading group details…</p>}
    </InventoryPreview>
  );
}
