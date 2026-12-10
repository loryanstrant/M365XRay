import { fmtDate } from "../lib/format";
import type { GroupActivity, GroupActivitySignals, GroupSurface } from "../api/groups";
import DataTable, { type Column } from "./DataTable";
import EmptyState from "./EmptyState";

interface WorkloadRow {
  workload: string;
  active: boolean;
  detail: string;
}

function n(v: number | null | undefined): string {
  return v === null || v === undefined ? "—" : v.toLocaleString();
}

function bytes(v: number | null | undefined): string {
  if (v === null || v === undefined) return "—";
  if (v < 1024) return `${v} B`;
  const units = ["KB", "MB", "GB", "TB"];
  let x = v / 1024;
  let i = 0;
  while (x >= 1024 && i < units.length - 1) {
    x /= 1024;
    i += 1;
  }
  return `${x.toFixed(x < 10 ? 1 : 0)} ${units[i]}`;
}

function rowsFor(a: GroupActivity): WorkloadRow[] {
  return [
    {
      workload: "Mailbox",
      active: a.mailbox_active,
      detail: `${n(a.mailbox_received_count)} emails received · ${n(a.mailbox_item_count)} items · ${bytes(a.mailbox_storage_bytes)}`,
    },
    {
      workload: "SharePoint files",
      active: a.sharepoint_active,
      detail: `${n(a.sharepoint_active_file_count)} active of ${n(a.sharepoint_total_file_count)} files · ${bytes(a.sharepoint_storage_bytes)}`,
    },
    {
      workload: "Viva Engage",
      active: a.engage_active,
      detail: `${n(a.engage_posted_count)} posted · ${n(a.engage_read_count)} read · ${n(a.engage_liked_count)} liked`,
    },
  ];
}

const SURFACE_STATUS: Record<GroupSurface["status"], string> = {
  dated: "Active",
  active: "Active, date unknown",
  none: "No activity",
  no_data: "No data",
};

const SURFACE_MARK: Record<GroupSurface["status"], string> = {
  dated: "●",
  active: "◐",
  none: "○",
  no_data: "–",
};

/** Per-surface last activity (issue #145): every connected surface, "No data" with the reason when a source can't say. */
function SurfacesTable({ surfaces }: { surfaces: GroupSurface[] }) {
  const columns: Column<GroupSurface>[] = [
    { key: "label", header: "Surface", accessor: (r) => r.label, className: "font-medium" },
    {
      key: "last",
      header: "Last activity",
      type: "date",
      accessor: (r) => r.last_activity_at,
      render: (r) => (r.last_activity_at ? fmtDate(r.last_activity_at) : "—"),
    },
    {
      key: "status",
      header: "Status",
      filter: "select",
      accessor: (r) => SURFACE_STATUS[r.status],
      render: (r) => (
        <span className="inline-flex items-center gap-1 whitespace-nowrap">
          <span aria-hidden>{SURFACE_MARK[r.status]}</span>
          {SURFACE_STATUS[r.status]}
        </span>
      ),
    },
    { key: "detail", header: "Detail", accessor: (r) => r.detail },
  ];
  return (
    <div className="border-t border-slate-100 dark:border-slate-700">
      <h3 className="px-5 pt-4 text-sm font-semibold">Last activity by surface</h3>
      <DataTable columns={columns} rows={surfaces} getRowKey={(r) => r.id} toolbar={false} filterable />
    </div>
  );
}

export default function GroupActivityCard({
  activity,
  signals,
}: {
  activity: GroupActivity | null | undefined;
  signals?: GroupActivitySignals | null;
}) {
  const days = activity?.period_days ?? 180;
  const columns: Column<WorkloadRow>[] = [
    { key: "workload", header: "Workload", accessor: (r) => r.workload, className: "font-medium" },
    {
      key: "active",
      header: `Activity in the last ${days} days`,
      filter: "select",
      accessor: (r) => (r.active ? "Active" : "No activity"),
      render: (r) => (
        <span className="inline-flex items-center gap-1 whitespace-nowrap">
          <span aria-hidden>{r.active ? "●" : "○"}</span>
          {r.active ? "Active" : "No activity"}
        </span>
      ),
    },
    { key: "detail", header: "Over the period", accessor: (r) => r.detail },
  ];

  return (
    <section className="card">
      <div className="p-5 pb-3">
        <h2 className="text-lg font-semibold">Activity</h2>
        {activity && (
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            Last activity: <span className="font-medium">{fmtDate(activity.last_activity_date) || "—"}</span>
            {activity.last_activity_date === null && ` (none in the last ${days} days)`}
            {activity.report_refresh_date && ` · report as of ${fmtDate(activity.report_refresh_date)}`}
          </p>
        )}
      </div>
      {signals && signals.surfaces.length > 0 && <SurfacesTable surfaces={signals.surfaces} />}
      {activity ? (
        <>
          <DataTable columns={columns} rows={rowsFor(activity)} getRowKey={(r) => r.workload} toolbar={false} />
          <p className="px-5 pb-5 pt-3 text-xs text-slate-500 dark:text-slate-400">
            From the Microsoft 365 groups activity report, which gives one last-activity date per group across
            mail, files and Viva Engage, and counts per workload. Microsoft reports it up to a few days late.
          </p>
        </>
      ) : (
        <div className="px-5 pb-5">
          <EmptyState title="No activity data yet">
            Run <strong>Group mailbox activity</strong> to read the groups activity report. Groups the report
            doesn&rsquo;t cover (security and distribution groups, or groups with concealed names that can&rsquo;t be
            matched) have no row.
          </EmptyState>
        </div>
      )}
    </section>
  );
}
