import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { Activity, ServicePrincipalRow, ServicePrincipalsSummary } from "../api/apps";
import { DateCell, Mark, OwnersCell, PUBLISHER_WORDS, RiskFlags, RiskMark, RISK_WORDS, RUN_STATE } from "../components/AppBits";
import ChartCard from "../components/ChartCard";
import { LoadDemoDataButton } from "../components/DemoDataCard";
import ConcernFilterBanner, { useConcernParam } from "../components/ConcernFilterBanner";
import EmptyState from "../components/EmptyState";
import KpiCard from "../components/KpiCard";
import ServerList, { type ServerColumn } from "../components/ServerList";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { fmtDateTime } from "../lib/format";

// Service principals (issue #27). Admin only; API: /admin/apps/service-principals.

const ACTIVITY: Record<Activity, { mark: string; word: string; tone: string }> = {
  active: { mark: "●", word: "In use", tone: "text-emerald-700 dark:text-emerald-400" },
  unused: { mark: "◐", word: "Unused", tone: "text-amber-700 dark:text-amber-400" },
  never: { mark: "◇", word: "Never signed in", tone: "text-slate-600 dark:text-slate-300" },
  unknown: { mark: "?", word: "Not available", tone: "text-slate-500 dark:text-slate-400" },
};

const COLUMNS: ServerColumn<ServicePrincipalRow>[] = [
  {
    key: "name",
    header: "Service principal",
    sort: "display_name",
    render: (s) => (
      <>
        {s.app_id ? (
          <Link to={`/apps/${s.app_id}`} className="font-medium text-brand-700 hover:underline dark:text-brand-300">
            {s.display_name || s.app_id}
          </Link>
        ) : (
          <span className="font-medium">{s.display_name || s.id}</span>
        )}
        <div className="text-xs text-slate-400 dark:text-slate-500">
          {s.service_principal_type ?? "—"}
          {s.account_enabled === false && " · disabled"}
          {s.has_registration && " · registered here"}
        </div>
      </>
    ),
  },
  {
    key: "publisher",
    header: "Publisher",
    sort: "publisher",
    render: (s) => (
      <>
        {s.publisher_kind === "microsoft" ? (
          <Mark mark="◆" word="Microsoft" tone="text-brand-700 dark:text-brand-300" />
        ) : s.verified_publisher ? (
          <Mark mark="✓" word={s.publisher ?? "Verified"} tone="text-emerald-700 dark:text-emerald-400" />
        ) : (
          <span>{s.publisher ?? <span className="text-slate-500 dark:text-slate-400">Unverified</span>}</span>
        )}
        <div className="text-xs text-slate-400 dark:text-slate-500">{PUBLISHER_WORDS[s.publisher_kind]}</div>
      </>
    ),
  },
  { key: "owners", header: "Owners", sort: "owner_count", firstDir: "asc", render: (s) => <OwnersCell owners={s.owners} count={s.owner_count} /> },
  {
    key: "permissions",
    header: "Permissions held",
    sort: "app_role_count",
    firstDir: "desc",
    render: (s) => (
      <span className="text-sm">
        {s.app_role_count ?? "—"} application · {s.delegated_grant_count ?? "—"} delegated
      </span>
    ),
  },
  {
    key: "risk",
    header: "Risk",
    sort: "risk",
    firstDir: "desc",
    render: (s) => (
      <>
        <RiskMark risk={s.risk} />
        <div>
          <RiskFlags all={s.has_all_scope} write={s.has_write_scope} />
        </div>
      </>
    ),
  },
  {
    key: "signin",
    header: "Last sign-in",
    sort: "last_sign_in",
    firstDir: "desc",
    render: (s) => (
      <>
        <DateCell value={s.last_sign_in_date_time} empty="—" />
        <div>
          <Mark {...ACTIVITY[s.activity]} />
        </div>
      </>
    ),
  },
];

const TYPE_WORDS: Record<string, string> = {
  Application: "Application",
  ManagedIdentity: "Managed identity",
  Legacy: "Legacy",
  SocialIdp: "Social identity provider",
  ServiceIdentity: "Service identity",
};

export default function ServicePrincipalsPage() {
  const { demoLoaded } = useDemoStatus();
  const concern = useConcernParam();
  const [summary, setSummary] = useState<ServicePrincipalsSummary | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [anyDemo, setAnyDemo] = useState(false);

  useEffect(() => {
    let live = true;
    api<ServicePrincipalsSummary>("/admin/apps/service-principals/summary")
      .then((d) => live && setSummary(d))
      .catch((e) => live && setError(e instanceof ApiError && e.status === 403 ? "Service principals are for administrators." : e instanceof Error ? e.message : "Couldn't load service principals"));
    return () => {
      live = false;
    };
  }, [demoLoaded]);

  const total = summary?.totals.service_principals ?? 0;
  const fresh = summary?.freshness;
  const lastRun = fresh?.last_run_status ? RUN_STATE[fresh.last_run_status] : null;
  const lastRunNotOk = ["failed", "skipped", "partial"].includes(fresh?.last_run_status ?? "");

  return (
    <div className="mx-auto max-w-[1600px] space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Service principals</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Every app and managed identity that can sign in to your tenant, who published it, what it has been allowed to do and when it last signed in.
        </p>
      </div>

      <ConcernFilterBanner />
      {error && <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{error}</div>}

      {summary && total === 0 && (
        <>
          <EmptyState title="No service principals yet">
            This page fills in once App registrations (<code className="font-mono text-xs">entra.applications</code>) and then Service principals (
            <code className="font-mono text-xs">entra.service_principals</code>) have run
            {demoLoaded === false ? ". You can also load fictional demo data to look around." : "."}
            {lastRun && fresh?.last_run_reason && (
              <span className="mt-2 block">
                Last run: <span aria-hidden>{lastRun.mark}</span> {lastRun.word} — {fresh.last_run_reason}
              </span>
            )}
          </EmptyState>
          {demoLoaded === false && <LoadDemoDataButton />}
        </>
      )}

      {summary && total > 0 && fresh && (
        <>
          {lastRunNotOk && lastRun && (
            <EmptyState title={`The last Service principals run: ${lastRun.mark} ${lastRun.word}`}>
              {fresh.last_run_reason ?? "See Run history for details."} What is shown is from the last successful collection.
            </EmptyState>
          )}
          {!summary.sign_in_activity.available && (
            <EmptyState title="Sign-in activity isn't available in this tenant">
              {summary.sign_in_activity.reason ?? "Last sign-in dates need Microsoft Entra ID P1 or P2 and AuditLog.Read.All."} Activity shows as “Not available” rather than guessing.
            </EmptyState>
          )}
          <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-5">
            <KpiCard
              label="Service principals"
              value={total.toLocaleString()}
              hint={`${summary.totals.microsoft.toLocaleString()} from Microsoft`}
              info="Microsoft first-party apps are recognised by the tenant that owns them (appOwnerOrganizationId)."
            />
            <KpiCard
              label="Third party with .All"
              value={summary.totals.third_party_all_scope.toLocaleString()}
              hint="Not published by Microsoft"
              info="Apps from outside Microsoft holding at least one permission that covers every object of its kind (.All), application or delegated."
            />
            <KpiCard
              label="Third party that can write"
              value={summary.totals.third_party_write.toLocaleString()}
              hint="Write, ReadWrite or FullControl"
              info="Apps from outside Microsoft holding at least one permission that can change data."
            />
            <KpiCard
              label="High privilege"
              value={summary.totals.high_privilege.toLocaleString()}
              hint="Both, third party"
              info="Third-party apps holding a permission that covers everything and one that can write: review these first."
            />
            <KpiCard
              label="Unused"
              value={summary.totals.unused.toLocaleString()}
              hint={`No sign-in for ${summary.thresholds.unused_days} days`}
              info={`Apps whose last sign-in was more than ${summary.thresholds.unused_days} days ago, from Microsoft's service principal sign-in report.`}
            />
          </div>

          <ChartCard title="All service principals" size="section" flush subtitle={`${total.toLocaleString()} service principals`}>
            <ServerList<ServicePrincipalRow>
              endpoint="/admin/apps/service-principals"
              concern={concern}
              columns={COLUMNS}
              rowKey={(s) => s.id}
              defaultSort="display_name"
              searchPlaceholder="Name, client ID or publisher"
              emptyMessage="No service principals."
              refreshKey={demoLoaded}
              filters={[
                { key: "publisher", label: "Publisher", options: summary.publishers.filter((p) => p.count > 0).map((p) => [p.kind, PUBLISHER_WORDS[p.kind]]) },
                { key: "type", label: "Type", options: summary.types.filter((t) => t.type).map((t) => [t.type as string, TYPE_WORDS[t.type as string] ?? (t.type as string)]) },
                { key: "risk", label: "Risk", options: [["high", RISK_WORDS.high + " (.All and write)"], ["all", "Covers all (.All)"], ["write", "Can write"], ["none", RISK_WORDS.none]] },
                { key: "activity", label: "Activity", options: [["active", ACTIVITY.active.word], ["unused", ACTIVITY.unused.word], ["never", ACTIVITY.never.word]] },
              ]}
              onData={(d) => setAnyDemo(((d.items as ServicePrincipalRow[]) ?? []).some((s) => s.demo))}
            />
            <p className="px-5 pt-4 text-xs text-slate-400 dark:text-slate-500">
              {[fresh.last_success_at && `Service principals as of ${fmtDateTime(fresh.last_success_at)}`, anyDemo && "◐ Demo data"].filter(Boolean).join(" · ")}
              {lastRun ? ` · ${lastRun.mark} Last run ${lastRun.word.toLowerCase()} ${fmtDateTime(fresh.last_run_at)}` : ""}
            </p>
          </ChartCard>
        </>
      )}
    </div>
  );
}
