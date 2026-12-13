import { useState } from "react";
import type { Column } from "../../../../components/DataTable";
import ClassicPage from "../../components/ClassicPage";
import ClassicTable from "../../components/ClassicTable";
import DrillLink from "../../components/DrillLink";
import KpiCard from "../../components/KpiCard";
import NotAvailable from "../../components/NotAvailable";
import { useSlicer } from "../../components/useSlicer";
import { BASE, daysSince, type Measure, num, PageState, type UnavailableMeasure, useApi } from "./lib";

interface Detail {
  user: {
    id: string; display_name: string | null; user_principal_name: string | null; job_title: string | null;
    department: string | null; company_name: string | null; country: string | null; user_type: string | null;
    account_enabled: boolean | null;
  };
  photo_status: string | null;
  measures: (Measure & { value: number | null })[];
  unavailable: UnavailableMeasure[];
  devices: { id: string; name: string | null; operating_system: string | null; last_sign_in: string | null; state: string }[] | null;
  power_platform: { kind: string; name: string | null; environment: string | null }[];
  power_bi: { name: string | null; type: string; workspace: string | null }[];
  bookings: { id: string; name: string | null; created: string | null; appointments_past_90_days: number | null }[];
  onedrive: { used_gb: number | null; allocated_gb: number | null; used_percent: number | null; files: number | null; active_files: number | null } | null;
  teams_apps: {
    total: number; builtin: number; other: number; collected_at: string | null;
    apps: { id: string; name: string; type: string; version: string | null }[];
  } | null;
}

interface UserHit {
  id: string;
  display_name: string | null;
  user_principal_name: string | null;
  department: string | null;
}

const PHOTO: Record<string, string> = {
  present: "◆ Has a photo", none: "◇ No photo", skipped: "○ Not checked", error: "○ Not checked",
};

/** Search for a person, then open them. The choice lives in the URL as ?user=. */
function Finder() {
  const [q, setQ] = useState("");
  const [term, setTerm] = useState<string | null>(null);
  const hits = useApi<{ items: UserHit[] }>(term ? `/inventory/users?q=${encodeURIComponent(term)}&page_size=25` : null);
  return (
    <div className="col-span-12 card space-y-3 p-5">
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          setTerm(q.trim() || null);
        }}
      >
        <label className="text-sm">
          <span className="mb-1 block font-medium">Find a person</span>
          <input className="input w-72" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Name or user principal name" />
        </label>
        <button type="submit" className="btn-secondary">Search</button>
      </form>
      {hits.loading && <p className="muted text-sm">Searching…</p>}
      {hits.error && <p className="text-sm text-red-700 dark:text-red-300">{hits.error}</p>}
      {hits.data && hits.data.items.length === 0 && <p className="muted text-sm">Nobody matches that.</p>}
      {hits.data && hits.data.items.length > 0 && (
        <ul className="grid gap-1 sm:grid-cols-2">
          {hits.data.items.map((u) => (
            <li key={u.id}>
              <DrillLink slug="user-details" params={{ user: u.id }} carry={false}>
                {u.display_name ?? u.user_principal_name ?? u.id}
              </DrillLink>
              <span className="muted ml-2 text-xs">{u.department ?? u.user_principal_name}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

const DEVICE_COLUMNS: Column<NonNullable<Detail["devices"]>[number]>[] = [
  { key: "name", header: "Device", accessor: (d) => d.name },
  { key: "os", header: "Operating system", filter: "select", accessor: (d) => d.operating_system },
  { key: "last", header: "Last signed in", type: "date", accessor: (d) => d.last_sign_in, render: (d) => d.last_sign_in?.slice(0, 10) ?? "Never" },
  { key: "days", header: "Days since sign-in", type: "number", align: "right", accessor: (d) => daysSince(d.last_sign_in) },
];

export default function UserDetails() {
  const [selected] = useSlicer("user");
  const uid = selected[0] ?? null;
  const { data, loading, error, status } = useApi<Detail>(uid ? `${BASE}/people/${encodeURIComponent(uid)}` : null);

  return (
    <ClassicPage
      title="User details"
      subtitle="One person: profile, what they own and how much they use."
    >
      <Finder />
      {uid && status === 404 && <p className="col-span-12 text-sm text-red-700 dark:text-red-300">That person was not found.</p>}
      {uid && status !== 404 && !data && <div className="col-span-12"><PageState loading={loading} error={error} /></div>}
      {data && <Body d={data} />}
    </ClassicPage>
  );
}

function Body({ d }: { d: Detail }) {
  const u = d.user;
  const by = Object.fromEntries(d.measures.map((m) => [m.key, m]));
  const od = d.onedrive;
  const profile: [string, string | null][] = [
    ["User principal name", u.user_principal_name], ["Job title", u.job_title], ["Department", u.department],
    ["Company", u.company_name], ["Country", u.country], ["Type", u.user_type],
    ["Account", u.account_enabled == null ? null : u.account_enabled ? "◆ Enabled" : "◇ Disabled"],
    ["Profile photo", d.photo_status ? PHOTO[d.photo_status] ?? d.photo_status : "○ Not checked"],
  ];
  const value = (k: string) => (by[k]?.available ? num(by[k].value) : "Not collected");

  return (
    <>
      <section className="card col-span-12 p-5 lg:col-span-4">
        <h2 className="text-lg font-semibold">{u.display_name ?? u.id}</h2>
        <dl className="mt-3 space-y-1 text-sm">
          {profile.map(([k, v]) => (
            <div key={k} className="flex gap-2">
              <dt className="muted w-40 shrink-0">{k}</dt>
              <dd className="min-w-0 break-words">{v || "—"}</dd>
            </div>
          ))}
        </dl>
      </section>
      <div className="col-span-12 grid grid-cols-2 gap-4 sm:grid-cols-3 lg:col-span-8 xl:grid-cols-4">
        {od ? (
          <>
            <KpiCard className="" label="OneDrive used" value={od.used_percent == null ? "—" : `${od.used_percent}%`} hint={od.allocated_gb ? `Of ${od.allocated_gb} GB` : undefined} />
            <KpiCard className="" label="OneDrive used (GB)" value={od.used_gb ?? "—"} />
            <KpiCard className="" label="Files in OneDrive" value={num(od.files)} hint={`${num(od.active_files)} active`} />
          </>
        ) : (
          <div className="col-span-2 sm:col-span-3">
            <NotAvailable title="OneDrive" className="" missing="This person's OneDrive storage" why="No OneDrive account matched this person in the accounts report." />
          </div>
        )}
        <KpiCard className="" label="Mailbox size (GB)" value={value("mailbox_gb")} />
        <KpiCard className="" label="Open tasks in To Do" value={value("todo_tasks")} />
        <KpiCard
          className="" label="Raw Teams installs (including features)" value={value("teams_apps")}
          hint={d.teams_apps ? `${num(d.teams_apps.other)} non-store` : undefined}
        />
        <KpiCard className="" label="Groups owned" value={value("groups_owned")} />
        <KpiCard className="" label="Lists in OneDrive" value={value("onedrive_lists")} />
        <KpiCard className="" label="Loop files" value={value("loop_files")} />
        <KpiCard className="" label="Whiteboard files" value={value("whiteboard_files")} />
        <KpiCard className="" label="Power BI reports" value={value("power_bi_reports")} />
      </div>
      {d.devices ? (
        <ClassicTable
          title="Devices" className="col-span-12 lg:col-span-6" columns={DEVICE_COLUMNS} rows={d.devices}
          getRowKey={(r) => r.id} emptyMessage="No devices are registered to this person."
        />
      ) : (
        <NotAvailable title="Devices" className="col-span-12 lg:col-span-6" missing="This person's devices" why="Device data is for administrators." />
      )}
      <ClassicTable
        title="Power Apps and flows" className="col-span-12 lg:col-span-6"
        columns={[
          { key: "name", header: "Name", accessor: (r) => r.name },
          { key: "kind", header: "Type", filter: "select", accessor: (r) => r.kind },
          { key: "env", header: "Environment", filter: "select", accessor: (r) => r.environment },
        ]}
        rows={d.power_platform} getRowKey={(r, i) => `${r.kind}-${r.name}-${i}`}
        emptyMessage={by.power_apps?.available ? "This person owns no apps or flows." : "Power Platform has not been collected."}
      />
      <ClassicTable
        title="Power BI reports and semantic models" className="col-span-12 lg:col-span-6"
        columns={[
          { key: "name", header: "Name", accessor: (r) => r.name },
          { key: "type", header: "Type", filter: "select", accessor: (r) => r.type },
          { key: "ws", header: "Workspace", accessor: (r) => r.workspace },
        ]}
        rows={d.power_bi} getRowKey={(r, i) => `${r.name}-${i}`}
        emptyMessage={by.power_bi_reports?.available ? "This person owns no Power BI items." : "Power BI has not been collected."}
      />
      <ClassicTable
        title="Non-store Teams apps" className="col-span-12 lg:col-span-6"
        subtitle={d.teams_apps ? `${num(d.teams_apps.builtin)} store entries, including features, are counted, not listed. Install origin is unknown.` : undefined}
        columns={[
          { key: "name", header: "App", accessor: (r) => r.name },
          { key: "type", header: "Type", filter: "select", accessor: (r) => r.type },
          { key: "version", header: "Version", accessor: (r) => r.version },
        ]}
        rows={d.teams_apps?.apps ?? []} getRowKey={(r) => r.id}
        emptyMessage={by.teams_apps?.available ? "No non-store Teams installs recorded." : "Teams apps per person have not been collected."}
      />
      <ClassicTable
        title="Bookings calendars" className="col-span-12 lg:col-span-6"
        columns={[
          { key: "name", header: "Calendar", accessor: (r) => r.name },
          { key: "created", header: "Created", type: "date", accessor: (r) => r.created, render: (r) => r.created?.slice(0, 10) ?? "—" },
          { key: "appts", header: "Appointments, last 90 days", type: "number", align: "right", accessor: (r) => r.appointments_past_90_days },
        ]}
        rows={d.bookings} getRowKey={(r) => r.id} emptyMessage="This person is not on a Bookings calendar."
      />
      <NotAvailable
        title="OneNote notebooks" className="col-span-12 md:col-span-6"
        missing="This person's notebooks" why="Microsoft removed app-only access to OneNote, so X-Ray cannot read notebooks."
      />
      {d.unavailable.map((x) => (
        <NotAvailable key={x.key} title={x.label} className="col-span-12 md:col-span-6" missing={x.missing} why={x.why} />
      ))}
    </>
  );
}
