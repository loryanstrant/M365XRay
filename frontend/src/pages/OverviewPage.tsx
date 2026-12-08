import { useEffect, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type {
  CollectorFreshness,
  FreshnessState,
  OverviewChange,
  OverviewView,
  TenantDomain,
  TenantOrganisationView,
} from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { LoadDemoDataButton } from "../components/DemoDataCard";
import EmptyState from "../components/EmptyState";
import KpiCard from "../components/KpiCard";
import Sparkline from "../components/Sparkline";
import { CHART_COLORS } from "../components/chartTheme";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { useSetupStatus } from "../hooks/useSetupStatus";
import { fmtDate, fmtDateTime } from "../lib/format";

/** Run outcome as shape plus word, never colour alone. */
const RUN_STATE: Record<string, { mark: string; word: string; tone: string }> = {
  succeeded: { mark: "●", word: "Succeeded", tone: "text-emerald-700 dark:text-emerald-400" },
  partial: { mark: "◐", word: "Partly succeeded", tone: "text-amber-700 dark:text-amber-400" },
  running: { mark: "◐", word: "In progress", tone: "text-brand-600 dark:text-brand-400" },
  failed: { mark: "○", word: "Failed", tone: "text-red-700 dark:text-red-400" },
  skipped: { mark: "○", word: "Skipped", tone: "text-slate-600 dark:text-slate-300" },
};

/** Collector freshness as shape plus word (issue #21). */
const FRESH: Record<FreshnessState, { mark: string; word: string; tone: string }> = {
  current: { mark: "●", word: "Current", tone: "text-emerald-700 dark:text-emerald-400" },
  stale: { mark: "◐", word: "Stale", tone: "text-amber-700 dark:text-amber-400" },
  failed: { mark: "○", word: "Last run failed", tone: "text-red-700 dark:text-red-400" },
  skipped: { mark: "○", word: "Last run skipped", tone: "text-amber-700 dark:text-amber-400" },
  never: { mark: "◇", word: "Not collected yet", tone: "text-slate-600 dark:text-slate-300" },
  off: { mark: "–", word: "Turned off", tone: "text-slate-500 dark:text-slate-400" },
};

const SCHEDULE: Record<string, string> = {
  daily: "Daily",
  weekly: "Weekly",
  fortnightly: "Fortnightly",
  monthly: "Monthly",
  off: "Off",
};

const n = (v: number) => v.toLocaleString("en-GB");

const linkClass = "text-sm font-medium text-brand-600 hover:underline dark:text-brand-400";

function FreshBadge({ state }: { state: FreshnessState }) {
  const f = FRESH[state];
  return (
    <span className={`inline-flex items-center gap-1 whitespace-nowrap ${f.tone}`}>
      <span aria-hidden>{f.mark}</span> {f.word}
    </span>
  );
}

function SectionHeading({ title, action }: { title: string; action?: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-3">
      <h2 className="text-lg font-semibold">{title}</h2>
      {action}
    </div>
  );
}

function InventoryKpis({ k }: { k: OverviewView["kpis"] }) {
  const lic = k.licences;
  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
      <KpiCard
        label="Users"
        value={n(k.members.value)}
        hint="Members of your organisation"
        info="Entra ID user accounts that are not guests (userType Member), enabled or disabled. Soft-deleted accounts are left out."
        footer={<Sparkline points={k.members.trend} label="Users" />}
      />
      <KpiCard
        label="Guests"
        value={n(k.guests.value)}
        hint="External people invited in"
        info="Entra ID accounts with userType Guest (B2B collaboration), counted from the Users collector."
        footer={<Sparkline points={k.guests.trend} label="Guests" color={CHART_COLORS[3]} />}
      />
      <KpiCard
        label="Groups"
        value={n(k.groups.value)}
        hint={`${n(k.teams.value)} with a team`}
        info="Every Entra ID group: Microsoft 365, security, mail-enabled security and distribution. Groups by type has the split."
        footer={<Sparkline points={k.groups.trend} label="Groups" color={CHART_COLORS[1]} />}
      />
      <KpiCard
        label="Devices"
        value={n(k.devices.value)}
        hint="Registered or joined in Entra ID"
        info="Devices registered, joined or hybrid joined in Microsoft Entra ID. Only the count is shown here; the Devices page is for administrators."
        footer={<Sparkline points={k.devices.trend} label="Devices" color={CHART_COLORS[5]} />}
      />
      <KpiCard
        label="Licences assigned"
        value={n(lic.assigned)}
        hint={
          lic.enabled
            ? `of ${n(lic.enabled)} · ${n(lic.available)} available · ${Math.round((lic.utilisation ?? 0) * 100)}% used`
            : "No licences collected yet"
        }
        info="Seats assigned across the subscriptions people are given, counted as on the Licences page: ignored, tenant-wide and inactive subscriptions are left out."
        footer={<Sparkline points={lic.trend} label="Licences assigned" color={CHART_COLORS[2]} />}
      />
      <KpiCard
        label="Bookings calendars"
        value={n(k.bookings.value)}
        hint={`${n(k.bookings.published)} published`}
        info="Microsoft Bookings calendars (booking businesses) in the tenant. Published ones take bookings from their public page."
        footer={
          <Sparkline points={k.bookings.trend} label="Bookings calendars" color={CHART_COLORS[6]} />
        }
      />
    </div>
  );
}

/** Groups by type as labelled bars: the number is always printed; the bar only helps. */
function GroupsByType({ data }: { data: OverviewView["kpis"]["groups"] }) {
  const max = Math.max(1, ...data.by_type.map((t) => t.count));
  return (
    <section className="card p-5">
      <SectionHeading
        title="Groups by type"
        action={
          <Link to="/groups" className={linkClass}>
            View groups
          </Link>
        }
      />
      {data.value === 0 ? (
        <p className="mt-3 text-sm text-slate-500 dark:text-slate-400">
          No groups collected yet. They appear after Groups (
          <code className="font-mono text-xs">entra.groups</code>) has run.
        </p>
      ) : (
        <ul className="mt-4 space-y-3">
          {data.by_type.map((t, i) => (
            <li key={t.group_type}>
              <div className="flex justify-between text-sm">
                <span className="text-slate-700 dark:text-slate-200">{t.label}</span>
                <span className="font-semibold tabular-nums text-slate-900 dark:text-slate-100">
                  {n(t.count)}
                </span>
              </div>
              <div className="mt-1 h-2 rounded-full bg-slate-100 dark:bg-slate-700" aria-hidden>
                <div
                  className="h-2 rounded-full"
                  style={{
                    width: `${(100 * t.count) / max}%`,
                    background: CHART_COLORS[i % CHART_COLORS.length],
                  }}
                />
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function changeWords(c: OverviewChange): string {
  const parts: string[] = [];
  if (c.added) parts.push(`${n(c.added)} added`);
  if (c.removed) parts.push(`${n(c.removed)} removed`);
  if (c.changed) parts.push(`${n(c.changed)} changed`);
  return parts.join(" · ");
}

const CHANGE_MARK: Record<string, { mark: string; word: string }> = {
  added: { mark: "+", word: "Added" },
  removed: { mark: "−", word: "Removed" },
  changed: { mark: "~", word: "Changed" },
};

function ChangesSince({ changes }: { changes: OverviewChange[] }) {
  return (
    <section className="card p-5">
      <SectionHeading title="Changed since last run" />
      <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
        What the latest run of each collector added, removed or changed, from the change log.
      </p>
      {changes.length === 0 ? (
        <p className="mt-4 text-sm text-slate-500 dark:text-slate-400">
          No changes recorded yet. A collector's first run records what it found; later runs
          record what changed.
        </p>
      ) : (
        <ul className="mt-4 divide-y divide-slate-100 dark:divide-slate-700">
          {changes.map((c) => (
            <li key={c.object_type} className="py-3 first:pt-0 last:pb-0">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <span className="font-medium text-slate-900 dark:text-slate-100">{c.label}</span>
                <span className="text-xs text-slate-500 dark:text-slate-400">
                  Run {c.run_id} · {fmtDateTime(c.at)}
                </span>
              </div>
              <div className="mt-0.5 text-sm text-slate-700 dark:text-slate-200">
                {changeWords(c)}
              </div>
              {c.fields.length > 0 && (
                <div className="mt-1 flex flex-wrap gap-1.5">
                  {c.fields.map((f) => (
                    <span
                      key={f.field}
                      className="rounded-full bg-slate-100 px-2 py-0.5 text-xs text-slate-700 dark:bg-slate-700 dark:text-slate-200"
                    >
                      {f.label}: {n(f.count)}
                    </span>
                  ))}
                </div>
              )}
              {c.examples.length > 0 && (
                <ul className="mt-2 space-y-0.5 text-sm">
                  {c.examples.map((e) => {
                    const m = CHANGE_MARK[e.change] ?? CHANGE_MARK.changed;
                    const name = e.name || e.object_id;
                    return (
                      <li key={`${e.object_id}-${e.change}`} className="flex min-w-0 gap-2">
                        <span className="w-24 shrink-0 text-xs leading-5 text-slate-500 dark:text-slate-400">
                          <span aria-hidden>{m.mark}</span> {m.word}
                        </span>
                        {e.link ? (
                          <Link
                            to={e.link}
                            className="truncate text-brand-600 hover:underline dark:text-brand-400"
                          >
                            {name}
                          </Link>
                        ) : (
                          <span className="truncate text-slate-700 dark:text-slate-200">{name}</span>
                        )}
                      </li>
                    );
                  })}
                </ul>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function FreshnessTable({ rows, isAdmin }: { rows: CollectorFreshness[]; isAdmin: boolean }) {
  return (
    <section className="card overflow-hidden">
      <div className="px-5 pt-5">
        <SectionHeading
          title="Data freshness"
          action={
            isAdmin ? (
              <Link to="/run-history" className={linkClass}>
                Run history
              </Link>
            ) : undefined
          }
        />
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          When each collector last brought data in. Stale means older than its schedule allows.
        </p>
      </div>
      <div className="mt-4 overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead className="border-y border-slate-200 bg-slate-50 text-xs uppercase tracking-wide text-slate-500 dark:border-slate-700 dark:bg-slate-900/40 dark:text-slate-400">
            <tr>
              <th className="px-5 py-2 font-medium">Collector</th>
              <th className="px-5 py-2 font-medium">State</th>
              <th className="px-5 py-2 font-medium">Data as of</th>
              <th className="px-5 py-2 font-medium">Last run</th>
              <th className="px-5 py-2 font-medium">Schedule</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 dark:divide-slate-700">
            {rows.map((r) => (
              <tr key={r.collector_id}>
                <td className="px-5 py-2.5">
                  <div className="font-medium text-slate-900 dark:text-slate-100">{r.title}</div>
                  <div className="font-mono text-xs text-slate-500 dark:text-slate-400">
                    {r.collector_id}
                  </div>
                </td>
                <td className="px-5 py-2.5">
                  <FreshBadge state={r.state} />
                  {r.reason && (
                    <div className="mt-0.5 max-w-md text-xs text-slate-500 dark:text-slate-400">
                      {r.reason}
                      {r.setup_link && (
                        <>
                          {" "}
                          <a href={r.setup_link} className="font-semibold underline">
                            How to fix it
                          </a>
                        </>
                      )}
                    </div>
                  )}
                </td>
                <td className="px-5 py-2.5 text-slate-700 dark:text-slate-200">
                  {r.collected_at ? fmtDateTime(r.collected_at) : "—"}
                </td>
                <td className="px-5 py-2.5 text-slate-700 dark:text-slate-200">
                  {r.last_run_at ? fmtDateTime(r.last_run_at) : "—"}
                </td>
                <td className="px-5 py-2.5 text-slate-600 dark:text-slate-300">
                  {SCHEDULE[r.schedule] ?? r.schedule}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function countryName(code: string | null, fallback: string | null): string {
  if (!code) return fallback || "—";
  try {
    const names = new Intl.DisplayNames(["en-GB"], { type: "region" });
    return names.of(code.toUpperCase()) ?? code;
  } catch {
    return fallback || code;
  }
}

/** Default and initial domains carry a shape and a word. */
function DomainRole({ domain }: { domain: TenantDomain }) {
  return (
    <span className="flex flex-wrap gap-1.5">
      {domain.is_default && (
        <span className="inline-flex items-center gap-1 rounded-full bg-brand-50 px-2 py-0.5 text-xs font-medium text-brand-700 dark:bg-brand-900/40 dark:text-brand-300">
          <span aria-hidden>★</span> Default
        </span>
      )}
      {domain.is_initial && (
        <span className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-700 dark:bg-slate-700 dark:text-slate-200">
          <span aria-hidden>◆</span> Initial
        </span>
      )}
      {!domain.is_default && !domain.is_initial && (
        <span className="text-xs text-slate-400 dark:text-slate-500">—</span>
      )}
    </span>
  );
}

function Detail({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs font-medium uppercase tracking-wide text-slate-500 dark:text-slate-400">
        {label}
      </dt>
      <dd className="mt-1 break-words text-sm text-slate-900 dark:text-slate-100">{children}</dd>
    </div>
  );
}

export default function OverviewPage() {
  const { user } = useAuth();
  const { demoLoaded } = useDemoStatus();
  // `is_admin` arrives with issue #4; until then the role decides.
  const isAdmin =
    Boolean((user as { is_admin?: boolean } | null)?.is_admin) || user?.role === "admin";
  const setup = useSetupStatus(isAdmin);

  const [data, setData] = useState<TenantOrganisationView | null>(null);
  const [overview, setOverview] = useState<OverviewView | null>(null);
  const [forbidden, setForbidden] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    api<TenantOrganisationView>("/tenant/organisation")
      .then((d) => live && setData(d))
      .catch((e) => {
        if (!live) return;
        if (e instanceof ApiError && e.status === 403) setForbidden(true);
        else setError(e instanceof Error ? e.message : "Couldn't load the organisation");
      });
    api<OverviewView>("/metrics/overview")
      .then((d) => live && setOverview(d))
      .catch((e) => {
        if (!live) return;
        if (e instanceof ApiError && e.status === 403) setForbidden(true);
        else setError(e instanceof Error ? e.message : "Couldn't load the overview");
      });
    return () => {
      live = false;
    };
  }, [demoLoaded]);

  const org = data?.organisation ?? null;
  const fresh = data?.freshness;
  const lastRun = fresh?.last_run_status ? RUN_STATE[fresh.last_run_status] : null;
  const lastRunNotOk =
    fresh?.last_run_status === "failed" ||
    fresh?.last_run_status === "skipped" ||
    fresh?.last_run_status === "partial";

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Overview</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Your Microsoft 365 organisation at a glance: what's in it, how it's trending, what
          changed in the last run and how fresh the data is.
        </p>
      </div>

      {error && (
        <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">
          {error}
        </div>
      )}

      {forbidden && (
        <EmptyState title="Organisation-wide views aren't included in your access">
          You can see your own footprint once it arrives. Ask your administrator if you need
          the organisation view.
        </EmptyState>
      )}

      {data && !org && (
        <>
          <EmptyState title="Nothing collected yet">
            The overview fills in once the Organisation collector has run. An administrator
            can connect Microsoft 365 in Settings, check it with Test connection, then run
            Organisation (<code className="font-mono text-xs">tenant.organisation</code>)
            {demoLoaded === false ? ", or load fictional demo data to look around." : "."}
            {lastRun && fresh?.last_run_reason && (
              <span className="mt-2 block">
                Last run: <span aria-hidden>{lastRun.mark}</span> {lastRun.word} —{" "}
                {fresh.last_run_reason}
              </span>
            )}
          </EmptyState>
          {isAdmin && demoLoaded === false && (
            <div className="flex flex-wrap items-start gap-3">
              {setup.checked && !setup.configured && (
                <Link to="/settings" className="btn-primary">
                  Complete setup
                </Link>
              )}
              <LoadDemoDataButton />
            </div>
          )}
        </>
      )}

      {overview && (
        <>
          <InventoryKpis k={overview.kpis} />
          <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
            <GroupsByType data={overview.kpis.groups} />
            <ChangesSince changes={overview.changes} />
          </div>
          <FreshnessTable rows={overview.freshness} isAdmin={isAdmin} />
        </>
      )}

      {org && fresh && (
        <>
          {lastRunNotOk && lastRun && (
            <EmptyState title={`The last Organisation run: ${lastRun.mark} ${lastRun.word}`}>
              {fresh.last_run_reason ?? "See Run history for details."} The figures below are
              from the last successful collection.
              {fresh.setup_link && (
                <>
                  {" "}
                  <a href={fresh.setup_link} className="font-semibold underline">
                    How to fix it
                  </a>
                </>
              )}
            </EmptyState>
          )}

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <KpiCard
              label="Verified domains"
              value={data.domains.length}
              hint={org.default_domain ? `Default: ${org.default_domain}` : undefined}
              info="Domains verified in Microsoft Entra ID for this tenant, including the initial onmicrosoft.com domain."
            />
            <KpiCard
              label="Country or region"
              value={countryName(org.country_letter_code, org.country)}
              hint={org.country_letter_code ?? undefined}
              info="The country or region set on the organisation in Microsoft Entra ID."
            />
            <KpiCard
              label="Tenant created"
              value={fmtDate(org.created_date_time)}
              info="When the Microsoft Entra tenant was created."
            />
            <KpiCard
              label="Data as of"
              value={fmtDate(fresh.collected_at)}
              hint={
                lastRun
                  ? `${lastRun.mark} Last run ${lastRun.word.toLowerCase()} · ${fmtDateTime(fresh.last_run_at)}`
                  : org.demo
                    ? "◐ Demo data"
                    : undefined
              }
              info="When the Organisation collector last wrote these details. Collection runs weekly by default; see Run history for every run."
            />
          </div>

          <section className="card p-5">
            <h2 className="text-lg font-semibold">Organisation</h2>
            <dl className="mt-4 grid grid-cols-1 gap-x-6 gap-y-4 sm:grid-cols-2 xl:grid-cols-3">
              <Detail label="Name">{org.display_name || "—"}</Detail>
              <Detail label="Tenant ID">
                <span className="font-mono text-[13px]">{org.tenant_id}</span>
              </Detail>
              <Detail label="Tenant type">
                {org.tenant_type === "AAD" ? "Workforce (Entra ID)" : org.tenant_type || "—"}
              </Detail>
              <Detail label="Default domain">{org.default_domain || "—"}</Detail>
              <Detail label="Initial domain">{org.initial_domain || "—"}</Detail>
              <Detail label="Directory sync">
                {org.on_premises_sync_enabled
                  ? `● On · last sync ${fmtDateTime(org.on_premises_last_sync_date_time)}`
                  : "○ Cloud only"}
              </Detail>
            </dl>
          </section>

          <section className="card overflow-hidden">
            <div className="px-5 pt-5">
              <h2 className="text-lg font-semibold">Verified domains</h2>
              <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
                <span aria-hidden>★</span> Default is the domain new users get;{" "}
                <span aria-hidden>◆</span> Initial is the onmicrosoft domain the tenant was
                created with.
              </p>
            </div>
            {data.domains.length === 0 ? (
              <div className="p-5">
                <EmptyState title="No verified domains">
                  The last run didn't return any verified domains.
                </EmptyState>
              </div>
            ) : (
              <div className="mt-4 overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="border-y border-slate-200 bg-slate-50 text-xs uppercase tracking-wide text-slate-500 dark:border-slate-700 dark:bg-slate-900/40 dark:text-slate-400">
                    <tr>
                      <th className="px-5 py-2 font-medium">Domain</th>
                      <th className="px-5 py-2 font-medium">Role</th>
                      <th className="px-5 py-2 font-medium">Authentication</th>
                      <th className="px-5 py-2 font-medium">Capabilities</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-700">
                    {data.domains.map((d) => (
                      <tr key={d.name}>
                        <td className="px-5 py-2.5 font-medium text-slate-900 dark:text-slate-100">
                          {d.name}
                        </td>
                        <td className="px-5 py-2.5">
                          <DomainRole domain={d} />
                        </td>
                        <td className="px-5 py-2.5 text-slate-600 dark:text-slate-300">
                          {d.type || "—"}
                        </td>
                        <td className="px-5 py-2.5 text-slate-600 dark:text-slate-300">
                          {d.capabilities.length ? d.capabilities.join(", ") : "—"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </>
      )}
    </div>
  );
}
