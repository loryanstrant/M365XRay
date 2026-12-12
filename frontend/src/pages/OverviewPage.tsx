import { useEffect, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { OverviewView, TenantDomain, TenantOrganisationView } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { LoadDemoDataButton } from "../components/DemoDataCard";
import DataTable, { type Column } from "../components/DataTable";
import EmptyState from "../components/EmptyState";
import InfoTip from "../components/InfoTip";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { useSetupStatus } from "../hooks/useSetupStatus";
import { fmtBytes } from "../lib/bytes";
import { fmtDate, fmtDateTime } from "../lib/format";

/** Run outcome as shape plus word, never colour alone. */
const RUN_STATE: Record<string, { mark: string; word: string; tone: string }> = {
  succeeded: { mark: "●", word: "Succeeded", tone: "text-emerald-700 dark:text-emerald-400" },
  partial: { mark: "◐", word: "Partly succeeded", tone: "text-amber-700 dark:text-amber-400" },
  running: { mark: "◐", word: "In progress", tone: "text-brand-600 dark:text-brand-400" },
  failed: { mark: "○", word: "Failed", tone: "text-red-700 dark:text-red-400" },
  skipped: { mark: "○", word: "Skipped", tone: "text-slate-600 dark:text-slate-300" },
};

const n = (v: number) => v.toLocaleString("en-GB");

const NOT_COLLECTED = "Not collected";

/**
 * One compact key-figure tile. The whole tile links to the page behind it and carries a
 * tooltip. A null value is a source that was never collected: it says so rather than "0".
 */
function Stat({
  label,
  value,
  hint,
  info,
  to,
}: {
  label: string;
  value: number | string | null;
  hint?: string;
  info: string;
  to?: string;
}) {
  const missing = value === null;
  return (
    <div className="relative rounded-xl border border-slate-200 bg-gradient-to-br from-white to-slate-50 p-3 shadow-sm transition-shadow hover:shadow-md dark:border-slate-700 dark:from-slate-800 dark:to-slate-900/60">
      <div className="text-xs font-medium leading-tight text-slate-500 dark:text-slate-400">
        {to ? (
          <Link to={to} className="hover:underline">
            {label}
          </Link>
        ) : (
          label
        )}
        <InfoTip label={`About ${label}`}>{info}</InfoTip>
      </div>
      <div
        className={`mt-1 font-bold tabular-nums ${
          missing ? "text-base text-slate-400 dark:text-slate-500" : "text-2xl text-slate-900 dark:text-slate-100"
        }`}
      >
        {missing ? NOT_COLLECTED : typeof value === "number" ? n(value) : value}
      </div>
      <div className="mt-0.5 min-h-[1rem] truncate text-xs text-slate-400 dark:text-slate-500">
        {missing ? "Run its collector to fill this in" : hint}
      </div>
    </div>
  );
}

/** A metric-backed count with no trend history was never collected. */
const metric = (c: { value: number; trend: unknown[] }): number | null =>
  c.value === 0 && c.trend.length === 0 ? null : c.value;

function TenantStats({ o, isAdmin }: { o: OverviewView; isAdmin: boolean }) {
  const k = o.kpis;
  const x = o.extras;
  const lic = k.licences;
  const licCollected = lic.enabled > 0;
  const c = x.concerns;
  return (
    <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6" data-testid="tenant-stats">
      <Stat
        label="Members"
        value={metric(k.members)}
        hint={`${k.members.enabled != null ? `${n(k.members.enabled)} enabled · ` : ""}${n(k.licensed_enabled_members.value)} licensed, enabled`}
        info="Entra ID user accounts that are not guests, enabled or disabled. The line below counts members whose account is enabled, then those that are enabled and hold at least one licence."
        to="/users"
      />
      <Stat
        label="Guests"
        value={metric(k.guests)}
        hint={k.guests.enabled != null && k.guests.value ? `${n(k.guests.enabled)} enabled` : "External people invited in"}
        info="Entra ID accounts with userType Guest (B2B collaboration), from the Users collector."
        to="/guests"
      />
      <Stat
        label="Licences assigned"
        value={licCollected ? lic.assigned : null}
        hint={`of ${n(lic.enabled)} · ${Math.round((lic.utilisation ?? 0) * 100)}% used`}
        info="Seats assigned across the subscriptions people are given, counted as on the Licences page: ignored, tenant-wide and inactive subscriptions are left out."
        to="/licences"
      />
      <Stat
        label="Licences available"
        value={licCollected ? lic.available : null}
        hint="Enabled seats not yet assigned"
        info="Enabled seats minus assigned seats, never below zero, across the same subscriptions as Licences assigned."
        to="/licences"
      />
      <Stat
        label="Groups"
        value={metric(k.groups)}
        hint="All group types"
        info="Every Entra ID group: Microsoft 365, security, mail-enabled security and distribution."
        to="/groups"
      />
      <Stat
        label="Teams"
        value={metric(k.teams)}
        hint="Groups with a team"
        info="Microsoft 365 groups that have a Microsoft Teams team."
        to="/teams-overview"
      />
      <Stat
        label="SharePoint sites"
        value={x.sharepoint.sites}
        hint="Excludes OneDrive personal sites"
        info="SharePoint sites in the tenant, not counting deleted sites or OneDrive personal sites."
        to="/sharepoint-sites"
      />
      <Stat
        label="SharePoint storage"
        value={x.sharepoint.storage_bytes === null ? null : fmtBytes(x.sharepoint.storage_bytes)}
        hint="Used across site collections"
        info="Storage used by SharePoint site collections, summed from the site usage report."
        to="/sharepoint-storage"
      />
      <Stat
        label="OneDrive accounts"
        value={x.onedrive.accounts}
        hint={x.onedrive.storage_bytes === null ? undefined : `${fmtBytes(x.onedrive.storage_bytes)} used`}
        info="OneDrive accounts from the OneDrive usage report, not counting deleted accounts, with the storage they use."
        to="/onedrive-accounts"
      />
      <Stat
        label="Devices"
        value={metric(k.devices)}
        hint="Registered or joined in Entra ID"
        info="Devices registered, joined or hybrid joined in Microsoft Entra ID."
        to={isAdmin ? "/devices" : undefined}
      />
      <Stat
        label="App registrations"
        value={x.apps.registrations}
        hint="Apps your tenant owns"
        info="Application registrations in Entra ID."
        to="/apps"
      />
      <Stat
        label="Service principals"
        value={x.apps.service_principals}
        hint="Enterprise apps and identities"
        info="Service principals in Entra ID: enterprise applications, managed identities and Microsoft first-party apps."
        to="/service-principals"
      />
      <Stat
        label="Power Platform environments"
        value={x.power_platform.environments}
        hint={
          x.power_platform.apps === null && x.power_platform.flows === null
            ? undefined
            : `${n(x.power_platform.apps ?? 0)} apps · ${n(x.power_platform.flows ?? 0)} flows`
        }
        info="Power Platform environments, with the canvas and model-driven apps and flows found in them. Needs the optional Power Platform source."
        to="/power-platform"
      />
      <Stat
        label="Power BI workspaces"
        value={x.power_bi.workspaces}
        hint={x.power_bi.items === null ? undefined : `${n(x.power_bi.items)} items`}
        info="Power BI workspaces and the reports, dashboards and datasets in them. Needs the optional Power BI source."
        to="/power-bi"
      />
      <Stat
        label="Bookings calendars"
        value={metric(k.bookings)}
        hint={`${n(k.bookings.published)} published`}
        info="Microsoft Bookings calendars (booking businesses) in the tenant. Published ones take bookings from their public page."
        to="/bookings"
      />
      {c && (
        <>
          <Stat
            label="▲ High concerns"
            value={c.collected ? c.high : null}
            hint="Objects at high severity"
            info="Objects failing a high-severity check on the Concerns page, such as expired credentials or unused admin roles."
            to="/concerns"
          />
          <Stat
            label="◆ Medium concerns"
            value={c.collected ? c.medium : null}
            hint="Objects at medium severity"
            info="Objects failing a medium-severity check on the Concerns page."
            to="/concerns"
          />
          <Stat
            label="● Low concerns"
            value={c.collected ? c.low : null}
            hint="Objects at low severity"
            info="Objects failing a low-severity check on the Concerns page."
            to="/concerns"
          />
        </>
      )}
    </div>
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

const DOMAIN_COLUMNS: Column<TenantDomain>[] = [
  { key: "domain", header: "Domain", accessor: (d) => d.name },
  {
    key: "role",
    header: "Role",
    filter: "select",
    accessor: (d) => (d.is_default ? "Default" : d.is_initial ? "Initial" : "Other"),
    render: (d) => <DomainRole domain={d} />,
  },
  { key: "auth", header: "Authentication", filter: "select", accessor: (d) => d.type },
  {
    key: "capabilities",
    header: "Capabilities",
    accessor: (d) => d.capabilities.join(", "),
  },
];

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
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h1 className="text-2xl font-bold">Overview</h1>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            Key figures for your Microsoft 365 organisation. Select a figure to open its page.
          </p>
        </div>
        <div className="text-sm text-slate-500 dark:text-slate-400">
          {fresh?.collected_at && <span className="mr-3">Data as of {fmtDate(fresh.collected_at)}</span>}
          <Link to="/data-freshness" className="font-medium text-brand-600 hover:underline dark:text-brand-400">
            Data freshness and changes
          </Link>
          {isAdmin && (
            <>
              {" · "}
              <Link to="/run-history" className="font-medium text-brand-600 hover:underline dark:text-brand-400">
                Run history
              </Link>
            </>
          )}
        </div>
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

      {overview && <TenantStats o={overview} isAdmin={isAdmin} />}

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

      {org && fresh && (
        <>
          {lastRunNotOk && lastRun && (
            <EmptyState title={`The last Organisation run: ${lastRun.mark} ${lastRun.word}`}>
              {fresh.last_run_reason ?? "See Run history for details."} The figures above are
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

          <section className="card p-5">
            <h2 className="text-lg font-semibold">Organisation</h2>
            <dl className="mt-4 grid grid-cols-1 gap-x-6 gap-y-4 sm:grid-cols-2 xl:grid-cols-4">
              <Detail label="Name">{org.display_name || "—"}</Detail>
              <Detail label="Tenant ID">
                <span className="font-mono text-[13px]">{org.tenant_id}</span>
              </Detail>
              <Detail label="Tenant type">
                {org.tenant_type === "AAD" ? "Workforce (Entra ID)" : org.tenant_type || "—"}
              </Detail>
              <Detail label="Default domain">{org.default_domain || "—"}</Detail>
              <Detail label="Initial domain">{org.initial_domain || "—"}</Detail>
              <Detail label="Country or region">{countryName(org.country_letter_code, org.country)}</Detail>
              <Detail label="Tenant created">{fmtDate(org.created_date_time)}</Detail>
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
              <div className="mt-4">
                <DataTable
                  columns={DOMAIN_COLUMNS}
                  rows={data.domains}
                  getRowKey={(d) => d.name}
                  searchPlaceholder="Search domains"
                />
              </div>
            )}
          </section>
        </>
      )}
    </div>
  );
}
