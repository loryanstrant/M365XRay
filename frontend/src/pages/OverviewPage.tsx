import { useEffect, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, ApiError } from "../api/client";
import { getConcerns, type ConcernsView } from "../api/concerns";
import type { AccountStateSplit, LicencesView, OverviewCount, OverviewView, TenantDomain, TenantOrganisationView } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { LoadDemoDataButton } from "../components/DemoDataCard";
import DataTable, { type Column } from "../components/DataTable";
import EmptyState from "../components/EmptyState";
import InfoTip from "../components/InfoTip";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { useSetupStatus } from "../hooks/useSetupStatus";
import { fmtBytes } from "../lib/bytes";
import { fmtDate, fmtDateTime, pct } from "../lib/format";
import OverviewHighlights, { Icon, IconTile, type OverviewIconName } from "./OverviewHighlights";
import ServiceInventory, { collectedCount } from "../components/ServiceInventory";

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
  icon,
}: {
  label: string;
  value: number | string | null;
  hint?: ReactNode;
  info: string;
  to?: string;
  icon?: OverviewIconName;
}) {
  const missing = value === null;
  return (
    <div className={`card relative min-w-0 p-3 ${to ? "transition-shadow hover:shadow-md" : ""}`}>
      <div className="flex items-center gap-2 text-sm font-medium">
        {icon && <IconTile name={icon} />}
        <div>
          {to ? (
            <Link to={to} className="after:absolute after:inset-0 after:rounded-xl hover:underline">
              {label}
            </Link>
          ) : label}
          <InfoTip label={`About ${label}`}>{info}</InfoTip>
        </div>
        {to && <Icon name="next" className="muted ml-auto h-4 w-4" />}
      </div>
      <div
        className={`mt-1 break-words font-bold tabular-nums ${
          missing || value === "Loading…" || value === "Unavailable" ? "muted text-base" : "text-xl"}`}
      >
        {missing ? NOT_COLLECTED : typeof value === "number" ? n(value) : value}
      </div>
      <div className="muted mt-1 text-xs leading-4">
        {missing ? "No collection data yet" : hint}
      </div>
    </div>
  );
}

function AccountStates({ kind, split }: { kind: "member" | "guest"; split: AccountStateSplit }) {
  const to = `/users?user_type=${kind}&account_enabled=`;
  return (
    <span className="flex flex-wrap gap-x-3">
      {split.enabled != null && <Link className="relative hover:underline" to={`${to}true`}>{n(split.enabled)} enabled</Link>}
      {split.disabled != null && <Link className="relative hover:underline" to={`${to}false`}>{n(split.disabled)} disabled</Link>}
      {!!split.unknown && <span title="Account state not returned by Microsoft">{n(split.unknown)} unknown</span>}
    </span>
  );
}

function TenantStats({ o, isAdmin, paid, licenceError, concerns }: {
  o: OverviewView;
  isAdmin: boolean;
  paid: LicencesView | null;
  licenceError: boolean;
  concerns: ConcernsView | null;
}) {
  const [expanded, setExpanded] = useState(false);
  const k = o.kpis;
  const x = o.extras;
  const metric = (c: OverviewCount, id: string) => collectedCount(o, c, id);
  const lic = paid?.totals;
  const licCollected = paid && Boolean(paid.freshness.collected_at || paid.freshness.last_success_at ||
    paid.totals.skus || paid.totals.ignored || paid.totals.hidden_free || paid.totals.hidden_trial);
  const licenceState = licenceError ? "Unavailable" : paid ? null : "Loading…";
  const teams = metric(k.teams, "entra.groups");
  return (
    <section data-testid="tenant-stats">
      <div className="mb-4 flex items-center justify-between">
        <h2 className="text-lg font-bold">Inventory</h2>
        <button type="button" aria-expanded={expanded} aria-controls="more-figures"
          onClick={() => setExpanded(!expanded)}
          className="text-sm font-medium text-brand-600 hover:underline dark:text-brand-400">
          {expanded ? "Fewer figures ↑" : "All figures →"}
        </button>
      </div>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
      <Stat
        icon="user"
        label="Members"
        value={metric(k.members, "entra.users")}
        hint={<AccountStates kind="member" split={k.members} />}
        info="Entra ID accounts that are not guests. Unknown means Microsoft did not return the account state."
        to="/users?user_type=member"
      />
      <Stat
        icon="group"
        label="Groups"
        value={metric(k.groups, "entra.groups")}
        hint={teams !== null && <Link className="relative hover:underline" to="/teams-overview">{n(teams)} with a team</Link>}
        info="Every Entra ID group: Microsoft 365, security, mail-enabled security and distribution."
        to="/groups"
      />
      <Stat
        icon="site"
        label="SharePoint sites"
        value={x.sharepoint.sites}
        hint="Excludes OneDrive"
        info="SharePoint sites in the tenant, not counting deleted sites or OneDrive personal sites."
        to="/sharepoint-sites"
      />
      <Stat
        icon="licence_sku"
        label="Paid licences"
        value={lic && licCollected ? pct(lic.utilisation) : licenceState}
        hint={licenceError ? "Couldn’t load paid seats" : lic && `${n(lic.assigned)} of ${n(lic.enabled)} seats assigned`}
        info="Assigned seats as a percentage of enabled seats. Excludes free, trial, ignored, tenant-wide and inactive subscriptions, as on the Licences page."
        to="/licences"
      />
      </div>
      <div id="more-figures" hidden={!expanded}>
      {expanded && <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
      <Stat
        label="Guests"
        value={metric(k.guests, "entra.users")}
        hint={<AccountStates kind="guest" split={k.guests} />}
        info="Entra ID accounts with userType Guest (B2B collaboration). Unknown means Microsoft did not return the account state."
        to="/guests"
      />
      <Stat
        label="Licensed, enabled members"
        value={metric(k.members, "entra.users") === null ? null : k.licensed_enabled_members.value}
        hint="At least one licence"
        info="Enabled member accounts with at least one licence assigned directly or through a group."
        to="/users?user_type=member&account_enabled=true&licensed=true"
      />
      <Stat
        label="Licences assigned"
        value={lic && licCollected ? lic.assigned : licenceState}
        hint={lic && `Of ${n(lic.enabled)} paid seats`}
        info="Paid seats assigned, using the same exclusions as Paid licences."
        to="/licences"
      />
      <Stat
        label="Licences available"
        value={lic && licCollected ? lic.available : licenceState}
        hint="Paid seats not yet assigned"
        info="Enabled paid seats minus assigned seats, never below zero."
        to="/licences"
      />
      <Stat
        label="Teams"
        value={teams}
        hint="Groups with a team"
        info="Microsoft 365 groups that have a Microsoft Teams team."
        to="/teams-overview"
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
        value={metric(k.devices, "entra.devices")}
        hint="Registered or joined in Entra ID"
        info="Devices registered, joined or hybrid joined in Microsoft Entra ID."
        to={isAdmin ? "/devices" : undefined}
      />
      <Stat
        label="App registrations"
        value={x.apps.registrations}
        hint="Apps your tenant owns"
        info="Application registrations in Entra ID."
        to={isAdmin ? "/apps" : undefined}
      />
      <Stat
        label="Service principals"
        value={x.apps.service_principals}
        hint="Enterprise apps and identities"
        info="Service principals in Entra ID: enterprise applications, managed identities and Microsoft first-party apps."
        to={isAdmin ? "/service-principals" : undefined}
      />
      <Stat
        label="Power Platform environments"
        value={x.power_platform.environments}
        hint={
          [x.power_platform.apps !== null && `${n(x.power_platform.apps)} apps`,
           x.power_platform.flows !== null && `${n(x.power_platform.flows)} flows`].filter(Boolean).join(" · ")
        }
        info="Power Platform environments, with the canvas and model-driven apps and flows found in them. Needs the Power Platform setup in the Setup guide."
        to="/power-platform"
      />
      <Stat
        label="Power BI workspaces"
        value={x.power_bi.workspaces}
        hint={x.power_bi.items === null ? undefined : `${n(x.power_bi.items)} items`}
        info="Power BI workspaces and the reports, dashboards and datasets in them. Needs the Power BI setup (see the Setup guide)."
        to="/power-bi"
      />
      <Stat
        label="Bookings calendars"
        value={metric(k.bookings, "bookings.businesses")}
        hint={`${n(k.bookings.published)} published`}
        info="Microsoft Bookings calendars (booking businesses) in the tenant. Published ones take bookings from their public page."
        to="/bookings"
      />
      {isAdmin && concerns && (["high", "medium", "low"] as const).map((severity, i) => (
        <Stat key={severity}
          label={["▲ High concerns", "◆ Medium concerns", "● Low concerns"][i]}
          value={concerns.checks.some(c => c.collected && c.severity === severity) && (concerns.derived_at || concerns.totals[severity])
            ? concerns.totals[severity] : null}
          hint="Findings across collected checks"
          info={`Findings from ${severity}-severity checks. An object may appear more than once.`}
          to="/concerns"
        />
      ))}
      </div>}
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
  if (demoLoaded === null) return <p className="muted" role="status">Loading overview…</p>;
  return <Overview key={`${user?.username}-${user?.is_admin}-${demoLoaded}`} isAdmin={!!user?.is_admin} demoLoaded={demoLoaded} />;
}

function Overview({ isAdmin, demoLoaded }: { isAdmin: boolean; demoLoaded: boolean }) {
  const [params] = useSearchParams();
  const inventory = params.get("tab") === "inventory";
  const [data, setData] = useState<TenantOrganisationView | null>(null);
  const [overview, setOverview] = useState<OverviewView | null>(null);
  const [concerns, setConcerns] = useState<ConcernsView | null>(null);
  const [paid, setPaid] = useState<LicencesView | null>(null);
  const [forbidden, setForbidden] = useState(false);
  const [orgError, setOrgError] = useState<string | null>(null);
  const [overviewError, setOverviewError] = useState<string | null>(null);
  const [concernError, setConcernError] = useState(false);
  const [licenceError, setLicenceError] = useState(false);
  const setup = useSetupStatus(isAdmin && !!data && !data.organisation && !demoLoaded);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    api<TenantOrganisationView>("/tenant/organisation", { signal })
      .then((d) => !signal.aborted && setData(d))
      .catch((e) => {
        if (signal.aborted) return;
        if (e instanceof ApiError && e.status === 403) setForbidden(true);
        else setOrgError(e instanceof Error ? e.message : "Couldn't load the organisation");
      });
    api<OverviewView>("/metrics/overview", { signal })
      .then((d) => !signal.aborted && setOverview(d))
      .catch((e) => {
        if (signal.aborted) return;
        if (e instanceof ApiError && e.status === 403) setForbidden(true);
        else setOverviewError(e instanceof Error ? e.message : "Couldn't load the overview");
      });
    // The overview SKU metric includes free and trial products. Use the same
    // product-level totals as Licences, never individual users or assignments.
    api<LicencesView>("/inventory/licences?exclude_free=true&exclude_trial=true", { signal })
      .then((d) => !signal.aborted && setPaid(d))
      .catch(() => !signal.aborted && setLicenceError(true));
    if (isAdmin) {
      getConcerns()
        .then((d) => !signal.aborted && setConcerns(d))
        .catch(() => !signal.aborted && setConcernError(true));
    }
    return () => controller.abort();
  }, [isAdmin]);

  const org = data?.organisation ?? null;
  const fresh = data?.freshness;
  const lastRun = fresh?.last_run_status ? RUN_STATE[fresh.last_run_status] : null;
  const lastRunNotOk =
    fresh?.last_run_status === "failed" ||
    fresh?.last_run_status === "skipped" ||
    fresh?.last_run_status === "partial";

  if (forbidden) return (
    <EmptyState title="Organisation-wide views aren't included in your access">
      Ask your administrator if you need the organisation view.
    </EmptyState>
  );
  return (
    <div className="space-y-6">
      {inventory && <header>
        <h1 className="text-3xl font-semibold">Overview</h1>
        <p className="muted mt-3">Explore your Microsoft 365 inventory by service.</p>
      </header>}
      <nav aria-label="Overview sections" className="flex flex-wrap gap-x-6 border-b border-slate-200 dark:border-slate-700">
        {[
          { label: "Highlights", to: "/overview", active: !inventory },
          { label: "Inventory", to: "/overview?tab=inventory", active: inventory },
          { label: "Trends", to: "/trends", active: false },
        ].map(({ label, to, active }) => (
          <Link key={label} to={to} aria-current={active ? "page" : undefined}
            className={`border-b-[3px] py-3 font-medium hover:underline focus-visible:outline-2 ${
              active ? "border-blue-600 text-blue-700 dark:border-blue-400 dark:text-blue-300" : "muted border-transparent"}`}>
            {label}
          </Link>
        ))}
      </nav>
      {!inventory && <OverviewHighlights isAdmin={isAdmin} concerns={concerns} concernError={concernError}
        changes={overview?.changes} overviewError={!!overviewError} />}
      {inventory && overview && <ServiceInventory overview={overview} isAdmin={isAdmin} />}
      {overview ? (
        <TenantStats o={overview} isAdmin={isAdmin} paid={paid} licenceError={licenceError} concerns={concerns} />
      ) : overviewError ? (
        <EmptyState title="Couldn’t load the inventory">{overviewError}</EmptyState>
      ) : <p className="muted text-sm" role="status">Loading inventory…</p>}

      {orgError && <EmptyState title="Couldn’t load the organisation">{orgError}</EmptyState>}
      {!data && !orgError && <p className="muted text-sm" role="status">Loading organisation…</p>}

      {data && !org && (
        <>
          <EmptyState title="Organisation not collected yet">
            Organisation details appear once the Organisation collector has run. An administrator
            can connect Microsoft 365 in Settings, check it with Test connection, then run
            Organisation (<code className="font-mono text-xs">tenant.organisation</code>)
            {demoLoaded === false ? ", or load fictional demo data to look around." : "."}
            {isAdmin && lastRun && fresh?.last_run_reason && (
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
              {isAdmin && (fresh.last_run_reason ?? "See Run history for details.")} Organisation details are
              from the last successful collection.
              {isAdmin && fresh.setup_link && (
                <>
                  {" "}
                  <a href={fresh.setup_link} className="font-semibold underline">
                    How to fix it
                  </a>
                </>
              )}
            </EmptyState>
          )}

          <details className="card group overflow-hidden">
            <summary className="flex cursor-pointer list-none items-center gap-4 p-5 [&::-webkit-details-marker]:hidden">
              <IconTile name="organisation" />
              <span className="min-w-0 flex-1 break-words">
                <span className="block font-bold">Organisation &amp; verified domains</span>
                <span className="muted mt-1 block text-sm">
                  {[org.display_name, org.default_domain,
                    `${n(data.domains.length)} verified domain${data.domains.length === 1 ? "" : "s"}`].filter(Boolean).join(" · ")}
                </span>
              </span>
              <Icon name="next" className="muted h-4 w-4 rotate-90 group-open:-rotate-90" />
            </summary>
          <section className="border-t border-slate-200 p-5 dark:border-slate-700">
            <h2 className="text-lg font-semibold">Organisation</h2>
            {fresh.collected_at && <p className="muted text-sm">Data as of {fmtDateTime(fresh.collected_at)}</p>}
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

          <section>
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
          </details>
        </>
      )}
    </div>
  );
}
