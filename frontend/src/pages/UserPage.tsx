import { useEffect, useState, type ReactNode } from "react";
import { Link, useParams } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type {
  DirectReportsResponse,
  UserChange,
  UserDetailResponse,
  UserLicence,
  UserSummary,
} from "../api/users";
import EmptyState from "../components/EmptyState";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { fmtDate, fmtDateTime } from "../lib/format";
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
  return (
    <Link to="/users" className="text-sm font-medium text-brand-700 hover:underline dark:text-brand-400">
      ‹ Users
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

function LicenceRow({ licence }: { licence: UserLicence }) {
  const failed = !!licence.assignment_error || (licence.assignment_state ?? "").toLowerCase() === "error";
  return (
    <tr className="border-t border-slate-100 dark:border-slate-700">
      <td className="px-5 py-3">
        <div className="font-medium text-slate-800 dark:text-slate-100">{licence.name || licence.sku_id}</div>
        {licence.name && <div className="font-mono text-xs text-slate-500 dark:text-slate-400">{licence.sku_id}</div>}
      </td>
      <td className="px-3 py-3 text-slate-600 dark:text-slate-300">
        <div className="flex flex-col gap-1">
          {licence.assigned_directly && <span>Direct</span>}
          {licence.assigned_by_groups.map((g) => (
            <Link
              key={g}
              to={`/groups/${encodeURIComponent(g)}`}
              className="text-brand-700 hover:underline dark:text-brand-400"
            >
              Through a group
            </Link>
          ))}
          {!licence.assigned_directly && licence.assigned_by_groups.length === 0 && <span>—</span>}
        </div>
      </td>
      <td className="px-3 py-3 text-right tabular-nums text-slate-600 dark:text-slate-300">
        {licence.disabled_plans.length || "—"}
      </td>
      <td className="whitespace-nowrap px-5 py-3">
        {failed ? (
          <span className="inline-flex items-center gap-1 text-red-700 dark:text-red-400" title={licence.assignment_error ?? undefined}>
            <span aria-hidden>✕</span>Error{licence.assignment_error ? `: ${licence.assignment_error}` : ""}
          </span>
        ) : (
          <span className="inline-flex items-center gap-1 text-emerald-700 dark:text-emerald-400">
            <span aria-hidden>✓</span>
            {licence.assignment_state || "Active"}
          </span>
        )}
      </td>
    </tr>
  );
}

export default function UserPage() {
  const { id = "" } = useParams<{ id: string }>();
  const { demoLoaded } = useDemoStatus();
  const [data, setData] = useState<UserDetailResponse | null>(null);
  const [reports, setReports] = useState<DirectReportsResponse | null>(null);
  const [notFound, setNotFound] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    setNotFound(false);
    setError(null);
    setReports(null);
    const path = `/inventory/users/${encodeURIComponent(id)}`;
    api<UserDetailResponse>(path)
      .then((d) => {
        if (!live) return;
        setData(d);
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
  }, [id, demoLoaded]);

  if (notFound) {
    return (
      <div className="space-y-6">
        <BackLink />
        <h1 className="text-2xl font-bold">User not found</h1>
        <EmptyState title="We couldn't find this user">
          They may have been removed before the first collection, or the link is wrong. Search for them on{" "}
          <Link to="/users" className="font-semibold underline">
            Users
          </Link>
          .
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

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
        <section className="card p-5">
          <h2 className="text-lg font-semibold">Identity</h2>
          <dl className="mt-4 grid grid-cols-1 gap-x-6 gap-y-4 sm:grid-cols-2">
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
                <Detail label="Last sign-in">
                  n/a — {signIn.reason ?? "sign-in activity wasn't collected."}
                </Detail>
              </div>
            )}
            <Detail label="Object ID">
              <span className="font-mono text-xs">{u.id}</span>
            </Detail>
          </dl>
        </section>

        <div className="space-y-6">
          <section className="card p-5">
            <h2 className="text-lg font-semibold">Reporting line</h2>
            <div className="mt-4 space-y-4">
              <div>
                <h3 className="text-xs font-medium uppercase tracking-wide text-slate-500 dark:text-slate-400">Manager</h3>
                <div className="mt-2 text-sm">
                  {data.manager ? (
                    <PersonLink person={data.manager} />
                  ) : u.manager_id ? (
                    <span className="text-slate-500 dark:text-slate-400">
                      Not in the collected users (<span className="font-mono text-xs">{u.manager_id}</span>)
                    </span>
                  ) : (
                    <span className="text-slate-500 dark:text-slate-400">No manager set</span>
                  )}
                </div>
              </div>
              <div>
                <h3 className="text-xs font-medium uppercase tracking-wide text-slate-500 dark:text-slate-400">
                  Direct reports ({data.direct_report_count.toLocaleString()})
                </h3>
                {data.direct_report_count === 0 ? (
                  <p className="mt-2 text-sm text-slate-500 dark:text-slate-400">No direct reports</p>
                ) : !reports ? (
                  <p className="mt-2 text-sm text-slate-500 dark:text-slate-400">Loading…</p>
                ) : (
                  <ul className="mt-2 grid grid-cols-1 gap-3 text-sm sm:grid-cols-2">
                    {reports.items.map((r) => (
                      <li key={r.id}>
                        <PersonLink person={r} />
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          </section>

          <section className="card">
            <div className="p-5 pb-3">
              <h2 className="text-lg font-semibold">Licences</h2>
            </div>
            {data.licences.length === 0 ? (
              <p className="px-5 pb-5 text-sm text-slate-500 dark:text-slate-400">No licences assigned.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-left text-xs uppercase tracking-wide text-slate-400 dark:text-slate-500">
                      <th className="px-5 py-2 font-medium">Licence</th>
                      <th className="px-3 py-2 font-medium">Assigned</th>
                      <th className="px-3 py-2 text-right font-medium">Plans off</th>
                      <th className="px-5 py-2 font-medium">State</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.licences.map((l) => (
                      <LicenceRow key={l.sku_id} licence={l} />
                    ))}
                  </tbody>
                </table>
                {data.licences.some((l) => !l.name) && (
                  <p className="px-5 pb-4 pt-2 text-xs text-slate-500 dark:text-slate-400">
                    Licences show their SKU ID until the Licences collector has run.
                  </p>
                )}
              </div>
            )}
          </section>
        </div>
      </div>

      {/* Later sections render only once their data exists (devices, sites, apps … follow). */}
      {owned.length > 0 && (
        <section className="card">
          <div className="p-5 pb-3">
            <h2 className="text-lg font-semibold">Groups owned ({owned.length.toLocaleString()})</h2>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-xs uppercase tracking-wide text-slate-400 dark:text-slate-500">
                  <th className="px-5 py-2 font-medium">Name</th>
                  <th className="px-5 py-2 font-medium">Type</th>
                </tr>
              </thead>
              <tbody>
                {owned.map((g) => (
                  <tr key={g.id} className="border-t border-slate-100 dark:border-slate-700">
                    <td className="px-5 py-3">
                      <Link
                        to={`/groups/${encodeURIComponent(g.id)}`}
                        className="font-medium text-brand-700 hover:underline dark:text-brand-400"
                      >
                        {g.display_name || "(No name)"}
                      </Link>
                      {g.mail && <div className="text-xs text-slate-500 dark:text-slate-400">{g.mail}</div>}
                    </td>
                    <td className="px-5 py-3">
                      <div className="flex flex-wrap items-center gap-2">
                        <GroupTypeBadge type={g.group_type} />
                        {g.is_team && (
                          <span className="text-xs text-emerald-700 dark:text-emerald-400">
                            <span aria-hidden>✓</span> Team
                          </span>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {data.changes.length > 0 && (
        <section className="card p-5">
          <h2 className="text-lg font-semibold">Recent changes</h2>
          <ul className="mt-4 space-y-2 text-sm">
            {data.changes.map((c, i) => (
              <li key={i} className="flex flex-wrap gap-x-3 border-t border-slate-100 pt-2 first:border-0 first:pt-0 dark:border-slate-700">
                <span className="whitespace-nowrap tabular-nums text-slate-500 dark:text-slate-400">
                  {fmtDateTime(c.recorded_at)}
                </span>
                <span className="text-slate-800 dark:text-slate-100">{changeText(c)}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
