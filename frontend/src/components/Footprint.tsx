import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";
import type {
  FootprintColumn,
  FootprintResponse,
  FootprintSection,
  FootprintState,
  FootprintSummary,
  FootprintValues,
  NamedItem,
  PhotoState,
} from "../api/footprint";
import { fmtDate } from "../lib/format";
import DataTable, { type Column } from "./DataTable";
import KpiCard from "./KpiCard";

// Shared pieces of the footprint views (issues #57, #58): My footprint, User 360 and My team all render their
// figures with these, so the same person reads the same everywhere.

const MUTED = "text-slate-500 dark:text-slate-400";

/** Photo state as shape plus word, never colour alone. "Unknown" is not "no photo". */
export const PHOTO: Record<PhotoState, { mark: string; word: string; tone: string; hint: string }> = {
  present: { mark: "●", word: "Has a photo", tone: "text-emerald-700 dark:text-emerald-400", hint: "A profile photo is set." },
  absent: { mark: "○", word: "No photo", tone: "text-amber-700 dark:text-amber-400", hint: "Microsoft 365 reports no photo." },
  unknown: {
    mark: "–",
    word: "Unknown",
    tone: "text-slate-500 dark:text-slate-400",
    hint: "The photo could not be read (permission missing, throttled or failed), so it is not counted as missing.",
  },
};

export function formatValue(column: FootprintColumn, value: FootprintValues[string]): string {
  if (value === null || value === undefined) return "";
  if (typeof value === "string") return PHOTO[value as PhotoState]?.word ?? value;
  if (column.unit === "GB") return `${value.toLocaleString(undefined, { maximumFractionDigits: 2 })} GB`;
  if (column.unit === "percent") return `${value.toLocaleString(undefined, { maximumFractionDigits: 1 })}%`;
  return value.toLocaleString();
}

/** One figure: "Not collected" (with the reason) when the source was never collected, "Not read" when this
 *  person has not been read yet, never a bare zero in place of either. */
export function FootprintCell({
  column,
  value,
  to,
}: {
  column: FootprintColumn;
  value: FootprintValues[string];
  /** Where a count drills to (the list filtered to this person, or their User 360). */
  to?: string | null;
}) {
  if (!column.available) {
    return (
      <span className={`text-xs ${MUTED}`} title={column.reason ?? undefined}>
        Not collected
      </span>
    );
  }
  if (value === null || value === undefined) {
    return (
      <span className={`text-xs ${MUTED}`} title="This person has not been read yet.">
        Not read
      </span>
    );
  }
  if (column.key === "photo" && typeof value === "string") {
    const p = PHOTO[value as PhotoState] ?? PHOTO.unknown;
    return (
      <span className={`inline-flex items-center gap-1 whitespace-nowrap ${p.tone}`} title={p.hint}>
        <span aria-hidden>{p.mark}</span> {p.word}
      </span>
    );
  }
  if (to && typeof value === "number" && value > 0 && column.unit !== "percent") {
    return (
      <Link to={to} className="tabular-nums text-brand-700 hover:underline dark:text-brand-400">
        {formatValue(column, value)}
      </Link>
    );
  }
  return <span className="tabular-nums">{formatValue(column, value)}</span>;
}

/**
 * Where a footprint count drills to (issue #58): the list behind the number, filtered to the person by Entra object
 * ID on the server, so the list's total is the number in the cell. Each list keeps its own role: Groups, OneDrive
 * accounts, Power Platform, Power BI and Bookings are adoption (and admin); Devices, Loop and Whiteboard files and
 * Calendar sharing are admin only. A viewer whose role can't open the list gets the person's User 360 instead,
 * where the same figure is listed. Counts with no list of their own (mailbox, usage-report activity, To Do, Teams
 * apps, external tenants) open User 360 too.
 */
export function drillTarget(
  key: string,
  personId: string,
  role: { isAdoption: boolean; isAdmin?: boolean },
): string | null {
  const id = encodeURIComponent(personId);
  const adoption = role.isAdoption || Boolean(role.isAdmin);
  const admin = Boolean(role.isAdmin);
  switch (key) {
    case "groups_owned":
      if (adoption) return `/groups?owner=${id}`;
      break;
    case "devices":
      if (admin) return `/devices?user_id=${id}`;
      break;
    case "onedrive_gb":
      if (adoption) return `/onedrive-accounts?user_id=${id}`;
      break;
    case "power_apps":
      if (adoption) return `/power-platform?tab=items&kind=app&owner=${id}`;
      break;
    case "power_automate":
      if (adoption) return `/power-platform?tab=items&kind=flow&owner=${id}`;
      break;
    case "pbi_items":
      if (adoption) return `/power-bi?tab=items&owner_object_id=${id}`;
      break;
    case "bookings":
      if (adoption) return `/bookings?user_id=${id}`;
      break;
    case "loop_files":
      if (admin) return `/onedrive-files?owner=${id}&kind=loop`;
      break;
    case "whiteboard_files":
      if (admin) return `/onedrive-files?owner=${id}&kind=whiteboard`;
      break;
    case "onedrive_lists":
      if (admin) return `/onedrive-files?owner=${id}`;
      break;
    case "calendar_shared_with":
      if (admin) return `/calendar-sharing?user_id=${id}`;
      break;
    default:
      break;
  }
  return `/users/${id}`;
}

/** DataTable columns for the footprint figures: every one sortable and filterable. */
export function footprintTableColumns<Row>(
  columns: FootprintColumn[],
  get: (row: Row) => FootprintValues | undefined,
  skip: string[] = [],
): Column<Row>[] {
  return columns
    .filter((c) => !skip.includes(c.key))
    .map((c) => ({
      key: `fp_${c.key}`,
      header: c.label,
      type: c.unit === "state" ? ("text" as const) : ("number" as const),
      align: c.unit === "state" ? ("left" as const) : ("right" as const),
      filter: c.unit === "state" ? ("select" as const) : ("text" as const),
      accessor: (r: Row) => {
        if (!c.available) return null;
        const v = get(r)?.[c.key];
        if (v === null || v === undefined) return null;
        return typeof v === "string" ? (PHOTO[v as PhotoState]?.word ?? v) : v;
      },
      render: (r: Row) => <FootprintCell column={c} value={get(r)?.[c.key]} />,
    }));
}

/** Says when the stored figures were built, or why there are none yet. Never silent about an empty table. */
export function FootprintNotice({ state }: { state: FootprintState | undefined }) {
  if (!state) return null;
  if (!state.computed) {
    return (
      <p role="status" className="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-800 dark:bg-amber-950 dark:text-amber-200">
        <span aria-hidden>◔ </span>Not computed yet. {state.message}
      </p>
    );
  }
  return (
    <p className={`text-xs ${MUTED}`}>
      Footprint figures were built {state.computed_at ? fmtDate(state.computed_at) : "after the last collection"} and are
      rebuilt after every collection run, so they can trail the lists below until then.
    </p>
  );
}

/** The KPI strip: the figures that agree with the team table. */
export function FootprintKpis({
  columns,
  values,
  keys,
  state,
}: {
  columns: FootprintColumn[];
  values: FootprintValues;
  keys: string[];
  state?: FootprintState;
}) {
  const by = new Map(columns.map((c) => [c.key, c]));
  return (
    <div className="space-y-3">
      <FootprintNotice state={state} />
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
      {keys.map((k) => {
        const c = by.get(k);
        if (!c) return null;
        const v = values[k];
        const text = !c.available ? "Not collected" : v === null || v === undefined ? "Not read" : formatValue(c, v);
        return (
          <KpiCard
            key={k}
            label={c.label}
            value={text}
            hint={!c.available ? (c.reason ?? undefined) : undefined}
          />
        );
      })}
    </div>
    </div>
  );
}

/** Adoption-gap cards for a team: how many of the licensed, enabled members have none of the thing. */
export function GapCards({ summary }: { summary: FootprintSummary | undefined }) {
  if (!summary) return null;
  if (!summary.gaps) {
    return <p className={`text-sm ${MUTED}`}>{summary.note ?? "Adoption gaps are not available for this line."}</p>;
  }
  return (
    <section aria-label="Adoption gaps" className="space-y-2">
      <h2 className="text-lg font-semibold">Where adoption is thin</h2>
      <p className={`text-sm ${MUTED}`}>
        Enabled, licensed members in the line{summary.population !== undefined ? ` (${summary.population.toLocaleString()})` : ""}
        . People whose figure was not read are shown as unknown and never counted as a gap.
      </p>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
        {summary.gaps.map((g) => (
          <KpiCard
            key={g.key}
            label={g.label}
            value={g.available && g.count !== null ? g.count.toLocaleString() : "Not collected"}
            hint={
              g.available
                ? `of ${g.base.toLocaleString()} checked${g.unknown ? ` · ${g.unknown.toLocaleString()} unknown` : ""}`
                : (g.reason ?? undefined)
            }
          />
        ))}
      </div>
    </section>
  );
}

/** A collapsible section with its count, as on User 360. */
export function Section({
  title,
  count,
  defaultOpen = true,
  children,
}: {
  title: string;
  count?: number;
  defaultOpen?: boolean;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <section className="card">
      <button
        type="button"
        data-detail-section={title}
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        className="flex w-full items-center justify-between gap-3 rounded-xl p-5 text-left"
      >
        <h2 className="text-lg font-semibold">
          {title}
          {count !== undefined && <span className={`ml-2 text-sm font-normal ${MUTED}`}>({count.toLocaleString()})</span>}
        </h2>
        <span className={`flex items-center gap-1 text-xs font-medium ${MUTED}`}>
          <span aria-hidden>{open ? "▾" : "▸"}</span>
          {open ? "Collapse" : "Expand"}
        </span>
      </button>
      {open && <div className="border-t border-slate-100 dark:border-slate-700">{children}</div>}
    </section>
  );
}

const note = `px-5 py-4 text-sm ${MUTED}`;

function link(to: string, label: string | null | undefined) {
  return (
    <Link to={to} className="font-medium text-brand-700 hover:underline dark:text-brand-400">
      {label || "(No name)"}
    </Link>
  );
}

function text(key: string, header: string, filter?: "select"): Column<NamedItem> {
  return { key, header, filter, accessor: (r) => (r[key] as string | null | undefined) ?? null };
}

const nameColumn = (render?: (r: NamedItem) => ReactNode): Column<NamedItem> => ({
  key: "name",
  header: "Name",
  accessor: (r) => r.name ?? "(No name)",
  render,
});

/** A section whose rows are a DataTable, with the explanation when the source was not collected or is empty. */
function ListSection({
  title,
  section,
  columns,
  empty,
}: {
  title: string;
  section: FootprintSection<NamedItem>;
  columns: Column<NamedItem>[];
  empty: string;
}) {
  return (
    <Section title={title} count={section.available ? section.items.length : undefined} defaultOpen={section.items.length < 8}>
      {!section.available ? (
        <p className={note}>
          <span aria-hidden>– </span>Not collected. {section.reason}
        </p>
      ) : section.items.length === 0 ? (
        <p className={note}>{empty}</p>
      ) : (
        <DataTable
          columns={columns}
          rows={section.items}
          getRowKey={(r, i) => `${r.id}-${i}`}
          initialSort={{ key: columns[0].key, dir: "asc" }}
          filterable
        />
      )}
    </Section>
  );
}

function dateColumn(key: string, header: string): Column<NamedItem> {
  return {
    key,
    header,
    type: "date",
    accessor: (r) => (r[key] as string | null | undefined) ?? null,
    render: (r) => fmtDate(r[key] as string | null | undefined),
  };
}

/**
 * The sections of a footprint: what a person owns or belongs to. `ownView` switches the wording and the links
 * (a person's own page links to the groups, devices and so on; User 360 for someone else does too, where the
 * viewer's role allows it).
 */
export function FootprintSections({
  data,
  ownView = false,
  hideGroups = false,
}: {
  data: FootprintResponse;
  ownView?: boolean;
  /** User 360 already lists the groups the person owns. */
  hideGroups?: boolean;
}) {
  const s = data.sections;
  const { user } = useAuth();
  const who = ownView ? "You" : "This person";
  const todo = s.todo_photo;
  const od = s.onedrive.account;
  return (
    <div className="space-y-6">
      {!hideGroups && (
      <ListSection
        title="Groups owned"
        section={s.groups_owned}
        empty={`${who} ${ownView ? "own" : "owns"} no groups.`}
        columns={[
          user?.is_adoption ? nameColumn((r) => link(`/groups/${encodeURIComponent(r.id)}`, r.name)) : nameColumn(),
          text("group_type", "Type", "select"),
        ]}
      />
      )}

      <ListSection
        title="Guests sponsored"
        section={s.guests_sponsored}
        empty={`${who} ${ownView ? "sponsor" : "sponsors"} no guests.`}
        columns={[
          user?.is_adoption ? nameColumn((r) => link(`/users/${encodeURIComponent(r.id)}`, r.name)) : nameColumn(),
          text("user_principal_name", "User principal name"),
          text("invitation_state", "Invitation", "select"),
          dateColumn("last_successful_sign_in", "Last sign-in"),
        ]}
      />

      <ListSection
        title="Apps owned"
        section={s.apps_owned}
        empty={`${who} ${ownView ? "own" : "owns"} no app registrations or service principals.`}
        columns={[nameColumn(), text("kind", "Kind", "select"), dateColumn("credentials_next_expiry", "Next credential expiry")]}
      />

      <Section title="OneDrive" defaultOpen>
        {!s.onedrive.available ? (
          <p className={note}>
            <span aria-hidden>– </span>Not collected. {s.onedrive.reason}
          </p>
        ) : !od ? (
          <p className={note}>No OneDrive account was found for {ownView ? "you" : "this person"} in the usage report.</p>
        ) : (
          <dl className="grid grid-cols-2 gap-4 p-5 text-sm sm:grid-cols-4">
            <Fact label="Used" value={od.used_gb === null ? null : `${od.used_gb.toLocaleString()} GB`} />
            <Fact label="Allocated" value={od.allocated_gb === null ? null : `${od.allocated_gb.toLocaleString()} GB`} />
            <Fact label="Used of allocation" value={od.used_percent === null ? null : `${od.used_percent}%`} />
            <Fact label="Files (active)" value={od.files === null ? null : `${od.files.toLocaleString()} (${(od.active_files ?? 0).toLocaleString()})`} />
            <Fact label="Last activity" value={od.last_activity ? fmtDate(od.last_activity) : null} />
          </dl>
        )}
      </Section>

      <Section title="Loop, Whiteboard and Lists" count={s.files.available ? s.files.items.length : undefined} defaultOpen={s.files.items.length < 8}>
        {!s.files.available ? (
          <p className={note}>
            <span aria-hidden>– </span>Not collected. {s.files.reason}
          </p>
        ) : (
          <>
            <dl className="grid grid-cols-3 gap-4 p-5 text-sm">
              <Fact label="Loop files" value={s.files.loop.toLocaleString()} />
              <Fact label="Whiteboard files" value={s.files.whiteboard.toLocaleString()} />
              <Fact label="Lists in OneDrive" value={s.files.lists.toLocaleString()} />
            </dl>
            {s.files.items.length > 0 && (
              <DataTable
                columns={[
                  nameColumn((r) => (r.web_url ? link(String(r.web_url), r.name) : <span>{r.name ?? "(No name)"}</span>)),
                  text("kind", "Kind", "select"),
                  dateColumn("modified_at", "Modified"),
                ]}
                rows={s.files.items}
                getRowKey={(r, i) => `${r.id}-${i}`}
                initialSort={{ key: "name", dir: "asc" }}
                filterable
              />
            )}
          </>
        )}
      </Section>

      <Section title="Calendar sharing" defaultOpen={s.calendar_sharing.items.length < 8}>
        {!s.calendar_sharing.available ? (
          <p className={note}>
            <span aria-hidden>– </span>Not collected. {s.calendar_sharing.reason}
          </p>
        ) : !s.calendar_sharing.checked ? (
          <p className={note}>This calendar has not been checked yet.</p>
        ) : (
          <>
            <dl className="grid grid-cols-2 gap-4 p-5 text-sm">
              <Fact label="Shared with" value={String(s.calendar_sharing.permission_count ?? 0)} />
              <Fact label="Outside the organisation" value={String(s.calendar_sharing.external_count ?? 0)} />
            </dl>
            {s.calendar_sharing.withheld ? (
              <p className={note}>Who the calendar is shared with is visible to the person and to administrators.</p>
            ) : (
              s.calendar_sharing.items.length > 0 && (
                <DataTable
                  columns={[
                    nameColumn(),
                    text("role", "Role", "select"),
                    {
                      key: "external",
                      header: "Outside the organisation",
                      filter: "select",
                      accessor: (r) => (r.external ? "External" : "Inside"),
                      render: (r) => (r.external ? <span className="text-amber-700 dark:text-amber-400">◆ External</span> : <span>○ Inside</span>),
                    },
                  ]}
                  rows={s.calendar_sharing.items}
                  getRowKey={(r, i) => `${r.id}-${i}`}
                  initialSort={{ key: "name", dir: "asc" }}
                  filterable
                />
              )
            )}
          </>
        )}
      </Section>

      <ListSection
        title="Bookings"
        section={s.bookings}
        empty={`${who} ${ownView ? "are" : "is"} not on any Bookings calendar.`}
        columns={[nameColumn(), text("role", "Role", "select"), { key: "appointments_past_90_days", header: "Appointments (90 days)", type: "number", align: "right", accessor: (r) => (r.appointments_past_90_days as number | null) ?? null }]}
      />

      <ListSection
        title="Power Platform"
        section={s.power_platform}
        empty={`${who} ${ownView ? "own" : "owns"} no Power Apps, flows or connections.`}
        columns={[nameColumn(), text("kind", "Kind", "select"), text("environment", "Environment", "select")]}
      />

      <ListSection
        title="Power BI"
        section={s.power_bi}
        empty={`${who} ${ownView ? "own" : "owns"} no Power BI items.`}
        columns={[
          nameColumn(),
          text("type", "Type", "select"),
          {
            ...text("workspace", "Workspace", "select"),
            render: (r) =>
              user?.is_adoption && r.workspace_id ? (
                <Link to={`/power-bi/workspaces/${r.workspace_id}`} className="text-brand-700 hover:underline dark:text-brand-300">
                  {(r.workspace as string | null) ?? String(r.workspace_id)}
                </Link>
              ) : (
                ((r.workspace as string | null) ?? "—")
              ),
          },
        ]}
      />
      {s.power_bi.available && s.power_bi.widely_shared.length > 0 && (
        <Section title="Power BI items shared widely" count={s.power_bi.widely_shared.length}>
          <DataTable
            columns={[nameColumn(), text("type", "Type", "select"), text("share_kind", "Shared with", "select"), text("access_right", "Access", "select")]}
            rows={s.power_bi.widely_shared}
            getRowKey={(r, i) => `${r.id}-${i}`}
            initialSort={{ key: "name", dir: "asc" }}
            filterable
          />
        </Section>
      )}

      <Section title="Teams and external tenants" defaultOpen>
        {!s.teams_external.available ? (
          <p className={note}>
            <span aria-hidden>– </span>Not collected. {s.teams_external.reason}
          </p>
        ) : s.teams_external.shared_channels.length === 0 && s.teams_external.external_tenants.length === 0 ? (
          <p className={note}>No shared channels or shared profiles with other tenants.</p>
        ) : (
          <div className="space-y-4">
            {s.teams_external.shared_channels.length > 0 && (
              <DataTable
                columns={[nameColumn(), text("team", "Team", "select"), text("origin", "Member through", "select")]}
                rows={s.teams_external.shared_channels}
                getRowKey={(r, i) => `${r.id}-${i}`}
                initialSort={{ key: "name", dir: "asc" }}
                filterable
              />
            )}
            {s.teams_external.external_tenants.length > 0 && (
              <DataTable
                columns={[nameColumn(), text("domain", "Domain"), text("id", "Tenant ID")]}
                rows={s.teams_external.external_tenants}
                getRowKey={(r, i) => `${r.id}-${i}`}
                initialSort={{ key: "name", dir: "asc" }}
                filterable
              />
            )}
          </div>
        )}
      </Section>

      <ListSection
        title="Activity"
        section={s.activity}
        empty="No usage-report rows for this person."
        columns={[
          { ...nameColumn(), header: "Report" },
          dateColumn("last_activity", "Last activity"),
          {
            key: "numbers",
            header: "Counts",
            accessor: (r) => Object.keys((r.numbers as Record<string, number>) ?? {}).length,
            render: (r) => (
              <span className={`text-xs ${MUTED}`}>
                {Object.entries((r.numbers as Record<string, number>) ?? {})
                  .slice(0, 6)
                  .map(([k, v]) => `${k.replace(/_/g, " ")}: ${v.toLocaleString()}`)
                  .join(" · ")}
              </span>
            ),
          },
        ]}
      />

      <Section title="To Do and photo" defaultOpen>
        {!todo.available ? (
          <p className={note}>
            <span aria-hidden>– </span>Not collected. {todo.reason}
          </p>
        ) : (
          <dl className="grid grid-cols-2 gap-4 p-5 text-sm sm:grid-cols-4">
            <Fact label="Profile photo" value={todo.photo ? PHOTO[todo.photo].word : null} />
            <Fact label="Open tasks" value={todo.todo_open === null ? null : todo.todo_open.toLocaleString()} />
            <Fact label="Task lists" value={todo.todo_lists === null ? null : todo.todo_lists.toLocaleString()} />
            <Fact label="To Do status" value={todo.todo_status === "no_mailbox" ? "No mailbox" : todo.todo_status} />
          </dl>
        )}
      </Section>

      <ListSection
        title="Teams apps outside the store"
        section={s.teams_apps}
        empty="No non-store apps listed. Store entries, including Teams features, are counted separately."
        columns={[nameColumn(), text("distribution", "Type", "select")]}
      />
    </div>
  );
}

function Fact({ label, value }: { label: string; value: string | null | undefined }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs font-medium uppercase tracking-wide text-slate-500 dark:text-slate-400">{label}</dt>
      <dd className="mt-1 break-words text-slate-900 dark:text-slate-100">
        {value === null || value === undefined || value === "" ? <span className={MUTED}>Not read</span> : value}
      </dd>
    </div>
  );
}
