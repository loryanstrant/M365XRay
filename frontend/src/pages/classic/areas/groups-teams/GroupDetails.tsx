import { useMemo } from "react";
import { APP_KIND } from "../../../../api/teamsApps";
import { Link } from "react-router-dom";
import type { Column } from "../../../../components/DataTable";
import ChartCard from "../../../../components/ChartCard";
import ClassicPage from "../../components/ClassicPage";
import ClassicTable from "../../components/ClassicTable";
import KpiCard from "../../components/KpiCard";
import NotAvailable from "../../components/NotAvailable";
import Slicer from "../../components/Slicer";
import { useSlicer } from "../../components/useSlicer";
import {
  BASE,
  groupName,
  num,
  shortDate,
  useLoad,
  type GroupSurfaces,
  type GroupsView,
} from "./shared";

type Plan = GroupSurfaces["plans"][number];
type Chan = GroupSurfaces["shared_channels"][number];
type Lst = GroupSurfaces["lists"][number];
type Surf = GroupSurfaces["surfaces"][number];

const PLAN_COLS: Column<Plan>[] = [
  { key: "name", header: "Board", accessor: (p) => p.name ?? "" },
  { key: "buckets", header: "Buckets", type: "number", align: "right", accessor: (p) => p.buckets },
  { key: "tasks", header: "Tasks", type: "number", align: "right", accessor: (p) => p.tasks },
  { key: "last", header: "Last task created", type: "date", accessor: (p) => p.last_task_created, render: (p) => shortDate(p.last_task_created) || "—" },
];
const CHAN_COLS: Column<Chan>[] = [
  { key: "name", header: "Channel", accessor: (c) => c.name ?? "" },
  { key: "dir", header: "Direction", filter: "select", accessor: (c) => (c.incoming ? "Incoming" : "Hosted here") },
  {
    key: "url",
    header: "Link",
    render: (c) =>
      c.url ? (
        <a className="text-brand-600 hover:underline dark:text-brand-400" href={c.url} target="_blank" rel="noreferrer">
          Open
        </a>
      ) : (
        "—"
      ),
  },
];
const LIST_COLS: Column<Lst>[] = [
  { key: "name", header: "List", accessor: (l) => l.name ?? "" },
  { key: "items", header: "Items", type: "number", align: "right", accessor: (l) => l.items, render: (l) => (l.items == null ? "Not counted" : `${l.items.toLocaleString()}${l.capped ? "+" : ""}`) },
  { key: "mod", header: "Last item modified", type: "date", accessor: (l) => l.last_item_modified, render: (l) => shortDate(l.last_item_modified) || "—" },
];
const SURF_COLS: Column<Surf>[] = [
  { key: "label", header: "Surface", accessor: (s) => s.label },
  {
    key: "last",
    header: "Last activity",
    type: "date",
    accessor: (s) => s.last_activity_at,
    render: (s) => shortDate(s.last_activity_at) || { dated: "—", active: "Active, date unknown", none: "None", no_data: "No data" }[s.status],
  },
  { key: "detail", header: "Detail", fill: true, accessor: (s) => s.detail, render: (s) => <span className="block truncate" title={s.detail}>{s.detail}</span> },
];

export default function GroupDetails() {
  const [picked, setPicked] = useSlicer("group");
  const id = picked[0] ?? "";
  const list = useLoad<GroupsView>(`${BASE}/groups`);
  const one = useLoad<GroupSurfaces>(id ? `${BASE}/group/${encodeURIComponent(id)}` : "");
  const options = useMemo(
    () =>
      (list.data?.items ?? [])
        .filter((g) => g.group_type === "m365")
        .map((g) => ({ value: g.id, label: groupName(g) })),
    [list.data],
  );
  const d = one.data;

  return (
    <ClassicPage
      title="Microsoft 365 group details"
      subtitle="One group across every place it lives: Planner, channels, SharePoint, lists, mailbox and apps."
      slicers={
        <>
          <Slicer param="group" label="Group" options={options} allLabel="Pick a group" />
          {picked.length > 1 && (
            <button type="button" className="btn-secondary" onClick={() => setPicked(picked.slice(0, 1))}>
              Show only the first group picked
            </button>
          )}
        </>
      }
    >
      {!id && (
        <p className="col-span-12 text-sm text-slate-600 dark:text-slate-300">
          Pick a group above, or open one from the Group listing.
        </p>
      )}
      {id && one.error && <p className="col-span-12 text-sm text-red-700 dark:text-red-300">{one.error}</p>}
      {id && !one.error && !d && <p className="muted col-span-12 text-sm">Loading…</p>}
      {d && (
        <>
          <ChartCard title={groupName(d.group)} subtitle={d.group.mail ?? undefined} className="col-span-12 lg:col-span-6">
            <p className="text-sm text-slate-700 dark:text-slate-200">
              {d.group.description?.trim() || "This group has no description."}
            </p>
            <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-1 text-xs text-slate-500 dark:text-slate-400">
              <dt>Group ID</dt>
              <dd className="break-all">{d.group.id}</dd>
              <dt>Visibility</dt>
              <dd>{d.group.visibility ?? "Not set"}</dd>
              <dt>Created</dt>
              <dd>{shortDate(d.group.created_date_time) || "Not known"}</dd>
              <dt>Owners</dt>
              <dd>{d.owners.length ? d.owners.map((o) => o.display_name ?? o.id).join(", ") : "None found"}</dd>
            </dl>
          </ChartCard>
          <KpiCard className="col-span-6 lg:col-span-2" label="Members" value={num(d.group.member_count)} />
          <KpiCard className="col-span-6 lg:col-span-2" label="Guests" value={num(d.group.guest_count)} />
          <KpiCard
            className="col-span-6 lg:col-span-2"
            label="Last activity"
            value={shortDate(d.last_activity_at) || "None"}
            hint={d.activity_state ?? undefined}
          />
          <ClassicTable title="Activity by surface" subtitle="Each connected place with its own last activity date" columns={SURF_COLS} rows={d.surfaces} getRowKey={(s) => s.id} initialSort={undefined} className="col-span-12" maxBodyHeight="20rem" />
          <ClassicTable title="Planner boards" columns={PLAN_COLS} rows={d.plans} getRowKey={(p) => p.id} className="col-span-12 lg:col-span-6" emptyMessage="This group has no Planner boards." />
          <ClassicTable title="Team shared channels" columns={CHAN_COLS} rows={d.shared_channels} getRowKey={(c) => c.id} className="col-span-12 lg:col-span-6" emptyMessage={d.group.is_team ? "This team has no shared channels." : "This group is not a team."} />
          <ChartCard title="SharePoint site" className="col-span-12 lg:col-span-6">
            {d.site ? (
              <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-sm">
                <dt className="text-slate-500 dark:text-slate-400">Site</dt>
                <dd>
                  {d.site.url ? (
                    <a className="text-brand-600 hover:underline dark:text-brand-400" href={d.site.url} target="_blank" rel="noreferrer">
                      {d.site.title || d.site.url}
                    </a>
                  ) : (
                    d.site.title || "Not known"
                  )}
                </dd>
                {d.site.id && (
                  <>
                    <dt className="text-slate-500 dark:text-slate-400">Site 360</dt>
                    <dd>
                      <Link className="text-brand-600 hover:underline dark:text-brand-400" to={`/sharepoint-sites/${encodeURIComponent(d.site.id)}`}>
                        Open the site&apos;s 360 page
                      </Link>
                    </dd>
                  </>
                )}
                <dt className="text-slate-500 dark:text-slate-400">Files</dt>
                <dd>{num(d.site.file_count)}</dd>
                <dt className="text-slate-500 dark:text-slate-400">Storage used</dt>
                <dd>{d.site.storage_gb == null ? "Not collected" : `${d.site.storage_gb.toLocaleString()} GB`}</dd>
                <dt className="text-slate-500 dark:text-slate-400">Last activity</dt>
                <dd>{shortDate(d.site.last_activity) || "None reported"}</dd>
              </dl>
            ) : (
              <p className="text-sm text-slate-600 dark:text-slate-300">No SharePoint site is linked to this group.</p>
            )}
          </ChartCard>
          <ChartCard title="Mailbox statistics" className="col-span-12 lg:col-span-6">
            {d.mailbox ? (
              <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-sm">
                <dt className="text-slate-500 dark:text-slate-400">Mail received ({d.mailbox.period_days ?? "?"} days)</dt>
                <dd>{num(d.mailbox.received)}</dd>
                <dt className="text-slate-500 dark:text-slate-400">Items in mailbox</dt>
                <dd>{num(d.mailbox.items)}</dd>
                <dt className="text-slate-500 dark:text-slate-400">Most recent activity (mail, files or Viva Engage)</dt>
                <dd>{shortDate(d.mailbox.last_activity) || "None reported"}</dd>
              </dl>
            ) : (
              <p className="text-sm text-slate-600 dark:text-slate-300">
                The groups activity report has no row for this group, or has not been collected.
              </p>
            )}
          </ChartCard>
          <ClassicTable title="SharePoint lists" columns={LIST_COLS} rows={d.lists} getRowKey={(l) => l.id} className="col-span-12 lg:col-span-6" emptyMessage="No lists read for this group's site." />
          <ChartCard title="Teams installs" subtitle={d.installed_apps.total == null ? "Count not collected" : `${d.installed_apps.total.toLocaleString()} raw entries including features · Install origin unknown`} className="col-span-12 lg:col-span-6">
            {d.installed_apps.listed.length ? (
              <ul className="list-inside list-disc text-sm text-slate-700 dark:text-slate-200">
                {d.installed_apps.listed.map((a, i) => (
                  <li key={i}>
                    {a.name ?? "Unnamed app"} <span className="muted">({APP_KIND[a.kind]}{a.publisher && ` · ${a.publisher}`})</span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-sm text-slate-600 dark:text-slate-300">
                Only organisation, sideloaded and permission-requesting apps are listed by name. Store apps with no consent are counted, not listed.
              </p>
            )}
          </ChartCard>
          <NotAvailable
            title="OneNote notebooks"
            missing="Notebooks, sections and pages for the group"
            why="Microsoft dropped app-only access to OneNote, so X-Ray cannot read notebooks."
            className="col-span-12"
          />
        </>
      )}
    </ClassicPage>
  );
}
