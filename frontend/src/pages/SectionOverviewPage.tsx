import { useEffect, useState, type ReactNode } from "react";
import { Link, useLocation } from "react-router-dom";
import type { RegistrationsSummary, ServicePrincipalsSummary } from "../api/apps";
import type { CalendarSharingSummary } from "../api/calendarSharing";
import { api, ApiError } from "../api/client";
import type { PbiSummary } from "../api/powerBi";
import type { PpSummary } from "../api/powerPlatform";
import type { DeviceSummary, LicencesView, OverviewView, TrendPoint } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { CREDENTIAL_WORDS, PUBLISHER_WORDS, RUN_STATE } from "../components/AppBits";
import ChartCard from "../components/ChartCard";
import { Donut, Gauge, topSlices, type Slice } from "../components/Charts";
import EmptyState from "../components/EmptyState";
import { humanise } from "../components/InventoryBits";
import Sparkline from "../components/Sparkline";
import { DEMO_CHANGED_EVENT } from "../hooks/useDemoStatus";
import { fmtDate } from "../lib/format";
import { navSections } from "../lib/navSections";

type Area = "people" | "apps-access" | "calendars-bookings" | "devices-licences" | "power-platform-bi";

const link = "font-medium text-brand-700 hover:underline dark:text-brand-300";
const muted = "text-sm text-slate-500 dark:text-slate-400";
const n = (value: number) => value.toLocaleString();

// Each source settles independently, so a missing optional source never hides its neighbour.
function Summary<T>({ path, label, children }: {
  path: string;
  label: string;
  children: (data: T) => ReactNode;
}) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string>();
  const [revision, setRevision] = useState(0);
  const refresh = () => setRevision((r) => r + 1);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    window.addEventListener(DEMO_CHANGED_EVENT, refresh);
    setData(null);
    setError(undefined);
    api<T>(path, { signal })
      .then((result) => {
        if (signal.aborted) return;
        if (result == null) setError("No summary returned.");
        else setData(result);
      })
      .catch((e) => {
        if (!signal.aborted) setError(e instanceof ApiError && e.status === 403
          ? "Your access doesn’t include this summary." : "Couldn’t load this summary.");
      });
    return () => {
      controller.abort();
      window.removeEventListener(DEMO_CHANGED_EVENT, refresh);
    };
  }, [path, revision]);

  if (data) return <>{children(data)}</>;
  return (
    <ChartCard title={label} size="section">
      {error ? (
        <p role="alert" className="text-sm text-red-700 dark:text-red-300">
          {error} <button type="button" className={link} onClick={refresh}>Try again</button>
        </p>
      ) : <p className={muted} role="status">Loading {label}…</p>}
    </ChartCard>
  );
}

type Source = {
  collected_at?: string | null;
  last_success_at?: string | null;
  last_run_status?: string | null;
  state?: string;
};

function collected(source?: Source) {
  return !!(source?.collected_at || source?.last_success_at || source?.last_run_status === "succeeded");
}

function Freshness({ source }: { source?: Source }) {
  const date = source?.collected_at ?? source?.last_success_at;
  const status = source?.last_run_status;
  const run = status && status !== "succeeded" ? RUN_STATE[status] : null;
  const warning = run ? `${run.mark} Last run: ${run.word}` :
    source?.state === "stale" ? "◐ Stale" : source?.state === "off" ? "○ Collection off" : null;
  return (
    <span className="muted text-xs">
      {warning && <span className="text-amber-700 dark:text-amber-400">{warning} · </span>}
      {date ? `Collected ${fmtDate(date)}` : "Collection date unavailable"}
    </span>
  );
}

function Breakdown({ title, subtitle, source, total, unit, slices, to, children, trend, trendLabel = unit,
  visual, hasRecords = false }: {
  title: string;
  subtitle: string;
  source?: Source;
  total: number;
  unit: string;
  slices?: Slice[];
  to: string;
  children?: ReactNode;
  trend?: TrendPoint[];
  trendLabel?: string;
  visual?: ReactNode;
  hasRecords?: boolean;
}) {
  const missing = total == null || (total === 0 && !hasRecords && !collected(source));
  const parts = slices && slices.length > 6 ? topSlices(slices) : slices?.filter((s) => s.value > 0) ?? [];
  const complete = parts.reduce((sum, part) => sum + part.value, 0) === total;
  return (
    <ChartCard title={title} size="section" className="flex min-w-0 flex-col">
      {missing ? (
        <EmptyState title="Not collected">No inventory is available for this source yet.</EmptyState>
      ) : (
        <>
          <p className="mb-3 flex flex-wrap items-baseline gap-x-2">
            <span className="text-3xl font-bold tabular-nums">{n(total)}</span>
            <span className={muted}>{unit}</span>
          </p>
          <p className={muted}>{subtitle}</p>
          {visual ?? (total > 0 && (complete ? (
            <Donut height={160} slices={parts.map((part) => ({ ...part, name: `${part.name} · ${n(part.value)}` }))} />
          ) : <p className={`${muted} mt-3`}>A complete breakdown isn’t available.</p>))}
          {trend && trend.length > 1 && (
            <div className="mt-3">
              <div className={muted}>{trendLabel} · last {trend.length} runs</div>
              <Sparkline points={trend} label={trendLabel} />
            </div>
          )}
          {children && <div className={`mt-3 ${muted}`}>{children}</div>}
        </>
      )}
      <div className="mt-auto pt-5">
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 pt-3 text-sm dark:border-slate-700">
          <Link className={link} to={to}>{title} <span aria-hidden>→</span></Link>
          <Freshness source={source} />
        </div>
      </div>
    </ChartCard>
  );
}

function People({ data }: { data: OverviewView }) {
  const source = data.freshness?.find((f) => f.collector_id === "entra.users");
  return (
    <>
      {(["member", "guest"] as const).map((kind) => {
        const member = kind === "member";
        const count = member ? data.kpis.members : data.kpis.guests;
        const users = `/users?user_type=${kind}`;
        return (
          <Breakdown key={kind} title={member ? "Members" : "Guests"} source={source}
            total={count.value} unit={member ? "Member accounts" : "Guest accounts"}
            subtitle="Account status in Microsoft Entra ID" to={member ? users : "/guests"}
            trend={count.trend} hasRecords={data.kpis.members.value > 0 || data.kpis.guests.value > 0}
            slices={[
              { name: "Enabled", value: count.enabled ?? 0, to: `${users}&account_enabled=true` },
              { name: "Disabled", value: count.disabled ?? 0, to: `${users}&account_enabled=false` },
              { name: "Unknown", value: count.unknown ?? 0 },
            ]}>
            {member && data.kpis.licensed_enabled_members?.value != null && (
              <Link className={link} to={`${users}&account_enabled=true&licensed=true`}>
                {n(data.kpis.licensed_enabled_members.value)} enabled members with a licence
              </Link>
            )}
          </Breakdown>
        );
      })}
    </>
  );
}

function AppsAccess() {
  return (
    <>
      <Summary<RegistrationsSummary> path="/admin/apps/registrations/summary" label="App registrations">
        {(s) => (
          <Breakdown title="App registrations" total={s.totals.registrations} unit="Registered apps"
            source={s.freshness} to="/apps"
            subtitle={`Latest credential expiry · “soon” means within ${s.thresholds.warn_days} days`}
            slices={Object.entries(s.credential_states).map(([key, value]) => ({ name: CREDENTIAL_WORDS[key], value }))}>
            {n(s.totals.without_owner)} without an owner
            {s.totals.owners_not_read > 0 && ` · Owners not read for ${n(s.totals.owners_not_read)}`}
          </Breakdown>
        )}
      </Summary>
      <Summary<ServicePrincipalsSummary> path="/admin/apps/service-principals/summary" label="Service principals">
        {(s) => (
          <Breakdown title="Service principals" total={s.totals.service_principals} unit="Service principals"
            source={s.freshness} to="/service-principals" subtitle="Publisher of each service principal"
            slices={s.publishers.map((p) => ({ name: PUBLISHER_WORDS[p.kind], value: p.count }))}>
            {n(s.totals.high_privilege)} third-party principals with high-privilege access
          </Breakdown>
        )}
      </Summary>
    </>
  );
}

function Calendars({ admin }: { admin: boolean }) {
  return (
    <>
      <Summary<OverviewView> path="/metrics/overview" label="Bookings">
        {({ kpis: { bookings: b }, freshness }) => (
          <Breakdown title="Bookings" total={b.value} unit="Bookings calendars" to="/bookings"
            source={freshness?.find((f) => f.collector_id === "bookings.businesses")} trend={b.trend}
            subtitle={`${n(b.published)} confirmed published`}
            visual={b.value > 0 && b.published <= b.value
              ? <Gauge height={175} value={100 * b.published / b.value} label="Confirmed published" />
              : null} />
        )}
      </Summary>
      {admin && (
        <Summary<CalendarSharingSummary> path="/inventory/calendar-sharing/summary" label="Calendar sharing">
          {({ totals: t, roles, freshness }) => (
            <Breakdown title="Calendar sharing" total={t.grants} unit="Explicit grants" to="/calendar-sharing"
              source={freshness} hasRecords={t.mailboxes_read > 0} subtitle={`Access by role · ${n(t.mailboxes_read)} mailboxes read`}
              slices={roles.map((r) => ({ name: r.label, value: r.count }))}>
              {n(t.external_grants)} external grants across {n(t.calendars_shared_externally)} calendars
            </Breakdown>
          )}
        </Summary>
      )}
    </>
  );
}

function DevicesLicences({ admin }: { admin: boolean }) {
  return (
    <>
      <Summary<LicencesView> path="/inventory/licences?exclude_free=true&exclude_trial=true" label="Licences">
        {({ totals: l, freshness }) => (
          <Breakdown title="Paid licences" total={l.enabled} unit="Enabled seats" to="/licences"
            source={freshness} hasRecords={l.skus > 0 || l.hidden_free > 0 || l.hidden_trial > 0}
            subtitle="Assignable subscriptions, excluding free and trial products"
            slices={[{ name: "Assigned", value: l.assigned }, { name: "Available", value: l.available }]}
            visual={l.assigned > l.enabled ? <p className="mt-3 text-sm font-medium text-amber-700 dark:text-amber-400">
              ▲ {n(l.assigned)} assigned · {n(l.assigned - l.enabled)} over capacity
            </p> : undefined} />
        )}
      </Summary>
      {admin && (
        <Summary<DeviceSummary> path="/inventory/devices/summary" label="Devices">
          {(s) => (
            <Breakdown title="Devices" total={s.total} unit="Registered devices" to="/devices"
              source={s.freshness} subtitle="Activity by last sign-in"
              slices={s.by_state.map(({ name, value }) => ({ name: name === "never" ? "Never signed in" : humanise(name), value }))}>
              {n(s.managed)} managed · {n(s.without_owner)} without an owner
            </Breakdown>
          )}
        </Summary>
      )}
    </>
  );
}

function Power() {
  return (
    <>
      <Summary<PpSummary> path="/inventory/power-platform/summary" label="Power Platform">
        {(s) => (
          <Breakdown title="Power Platform" total={s.environments} unit="Environments" to="/power-platform"
            source={s.freshness?.environments} subtitle="Power Platform environments by type"
            slices={Object.entries(s.environments_by_type).map(([name, value]) => ({
              name, value, to: name === "Unknown" ? undefined : `/power-platform?tab=environments&type=${encodeURIComponent(name)}`,
            }))}>
            <div className="flex flex-wrap gap-x-4 gap-y-1">
              {(["apps", "flows"] as const).map((key) => (
                s[key] > 0 || collected(s.freshness?.[key])
                  ? <Link key={key} className={link} to={`/power-platform?tab=items&kind=${key === "apps" ? "app" : "flow"}`}>
                      {n(s[key])} {key}
                    </Link>
                  : <span key={key}>{humanise(key)} not collected</span>
              ))}
            </div>
          </Breakdown>
        )}
      </Summary>
      <Summary<PbiSummary> path="/inventory/powerbi/summary" label="Power BI">
        {(s) => (
          <Breakdown title="Power BI" total={s.items} unit="Items" to="/power-bi?tab=items"
            source={s.freshness?.["powerbi.inventory"]} hasRecords={s.workspaces > 0} subtitle="Power BI items by type"
            slices={Object.entries(s.items_by_type).map(([key, value]) => ({ name: humanise(key), value }))}>
            <Link className={link} to="/power-bi?tab=workspaces">{n(s.workspaces)} workspaces</Link>
          </Breakdown>
        )}
      </Summary>
    </>
  );
}

export default function SectionOverviewPage({ area }: { area: Area }) {
  const { user } = useAuth();
  const { pathname } = useLocation();
  const section = navSections(user).find((s) => s.id === area);
  const admin = !!user?.is_admin;
  if (!section || !(area === "apps-access" ? admin : user?.is_adoption)) return null;
  const single = !admin && (area === "calendars-bookings" || area === "devices-licences");
  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">{section.label} overview</h1>
      <nav aria-label={`${section.label} pages`}
        className="flex w-fit max-w-full flex-wrap gap-1 rounded-xl bg-slate-100 p-1 dark:bg-slate-800">
        <Link to={pathname} aria-current="page"
          className="rounded-lg bg-brand-600 px-3 py-2 text-sm font-medium text-white dark:bg-brand-700 dark:text-white">
          Overview
        </Link>
        {section.items.filter((item) => !item.overview).map((item) => (
          <Link key={item.to} to={item.to}
            className="rounded-lg px-3 py-2 text-sm font-medium text-slate-700 hover:bg-white dark:text-slate-200 dark:hover:bg-slate-700">
            {item.label}
          </Link>
        ))}
      </nav>
      <div key={`${area}-${admin}`} className={`grid gap-5 ${single ? "max-w-2xl" : "xl:grid-cols-2"}`}>
        {area === "people" && <Summary<OverviewView> path="/metrics/overview" label="People">
          {(data) => <People data={data} />}
        </Summary>}
        {area === "apps-access" && <AppsAccess />}
        {area === "calendars-bookings" && <Calendars admin={admin} />}
        {area === "devices-licences" && <DevicesLicences admin={admin} />}
        {area === "power-platform-bi" && <Power />}
      </div>
    </div>
  );
}
