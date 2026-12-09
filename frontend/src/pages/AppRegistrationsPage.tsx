import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { Registration, RegistrationsSummary } from "../api/apps";
import { CredentialMark, CREDENTIAL_WORDS, DateCell, OwnersCell, RiskFlags, RUN_STATE } from "../components/AppBits";
import ChartCard from "../components/ChartCard";
import { LoadDemoDataButton } from "../components/DemoDataCard";
import ConcernFilterBanner, { useConcernParam } from "../components/ConcernFilterBanner";
import EmptyState from "../components/EmptyState";
import KpiCard from "../components/KpiCard";
import ServerList, { type ServerColumn } from "../components/ServerList";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { fmtDateTime } from "../lib/format";

// App registrations (issue #27). Admin only: the server refuses everyone else; the route
// guard in App.tsx only hides the page. API: /admin/apps/registrations.

const COLUMNS: ServerColumn<Registration>[] = [
  {
    key: "name",
    header: "App registration",
    sort: "display_name",
    render: (a) => (
      <>
        {a.app_id ? (
          <Link to={`/apps/${a.app_id}`} className="font-medium text-brand-700 hover:underline dark:text-brand-300">
            {a.display_name || a.app_id}
          </Link>
        ) : (
          <span className="font-medium">{a.display_name || a.id}</span>
        )}
        <div className="text-xs text-slate-400 dark:text-slate-500">
          {a.verified_publisher_name ? `✓ ${a.verified_publisher_name}` : (a.publisher_domain ?? "—")}
        </div>
      </>
    ),
  },
  {
    key: "credentials",
    header: "Credentials",
    sort: "credentials_latest_expiry",
    firstDir: "asc",
    render: (a) => (
      <>
        <CredentialMark state={a.credential_state} />
        <div className="text-xs text-slate-500 dark:text-slate-400">
          {a.credential_state === "none" ? (
            "No secret or certificate"
          ) : (
            <>
              {a.password_credential_count} secret{a.password_credential_count === 1 ? "" : "s"}, {a.key_credential_count} certificate
              {a.key_credential_count === 1 ? "" : "s"} · ends <DateCell value={a.credentials_latest_expiry} />
            </>
          )}
        </div>
      </>
    ),
  },
  { key: "owners", header: "Owners", sort: "owner_count", firstDir: "asc", render: (a) => <OwnersCell owners={a.owners} count={a.owner_count} /> },
  {
    key: "permissions",
    header: "Permissions asked for",
    sort: "required_permission_count",
    firstDir: "desc",
    render: (a) => (
      <>
        {a.required_permission_count === null ? "—" : a.required_permission_count}
        <div>
          <RiskFlags all={a.required_has_all} write={a.required_has_write} />
        </div>
      </>
    ),
  },
  { key: "signin", header: "Last used", sort: "last_sign_in", firstDir: "desc", render: (a) => <DateCell value={a.last_sign_in_date_time} empty="No sign-in recorded" /> },
  { key: "audience", header: "Audience", sort: "sign_in_audience", render: (a) => <span className="text-slate-600 dark:text-slate-300">{AUDIENCE[a.sign_in_audience ?? ""] ?? a.sign_in_audience ?? "—"}</span> },
];

const AUDIENCE: Record<string, string> = {
  AzureADMyOrg: "This organisation",
  AzureADMultipleOrgs: "Any organisation",
  AzureADandPersonalMicrosoftAccount: "Any organisation and personal accounts",
  PersonalMicrosoftAccount: "Personal accounts",
};

export default function AppRegistrationsPage() {
  const { demoLoaded } = useDemoStatus();
  const concern = useConcernParam();
  const [summary, setSummary] = useState<RegistrationsSummary | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [anyDemo, setAnyDemo] = useState(false);

  useEffect(() => {
    let live = true;
    api<RegistrationsSummary>("/admin/apps/registrations/summary")
      .then((d) => live && setSummary(d))
      .catch((e) => live && setError(e instanceof ApiError && e.status === 403 ? "App registrations are for administrators." : e instanceof Error ? e.message : "Couldn't load app registrations"));
    return () => {
      live = false;
    };
  }, [demoLoaded]);

  const total = summary?.totals.registrations ?? 0;
  const fresh = summary?.freshness;
  const lastRun = fresh?.last_run_status ? RUN_STATE[fresh.last_run_status] : null;
  const lastRunNotOk = ["failed", "skipped", "partial"].includes(fresh?.last_run_status ?? "");

  return (
    <div className="mx-auto max-w-[1600px] space-y-6">
      <div>
        <h1 className="text-2xl font-bold">App registrations</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          The apps your organisation has registered in Microsoft Entra ID: when their secrets and certificates run out, who owns them and what they ask for.
        </p>
      </div>

      <ConcernFilterBanner />
      {error && <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{error}</div>}

      {summary && total === 0 && (
        <>
          <EmptyState title="No app registrations yet">
            This page fills in once Users (<code className="font-mono text-xs">entra.users</code>) and then App registrations (
            <code className="font-mono text-xs">entra.applications</code>) have run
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
            <EmptyState title={`The last App registrations run: ${lastRun.mark} ${lastRun.word}`}>
              {fresh.last_run_reason ?? "See Run history for details."} What is shown is from the last successful collection.
            </EmptyState>
          )}
          {!summary.sign_in_activity.available && (
            <EmptyState title="Last used isn't available yet">
              {summary.sign_in_activity.reason ?? "Run Service principals; sign-in activity needs Microsoft Entra ID P1 or P2 and AuditLog.Read.All."}
            </EmptyState>
          )}
          <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-5">
            <KpiCard label="App registrations" value={total.toLocaleString()} hint={`${summary.audiences.length} sign-in audiences`} info="Every app registration in the directory." />
            <KpiCard
              label="Credentials expired"
              value={summary.credential_states.expired.toLocaleString()}
              hint="Newest secret or certificate has ended"
              info="Judged on each app's newest credential, so an app that has rotated its secret isn't counted."
            />
            <KpiCard
              label="Expiring soon"
              value={summary.credential_states.expiring.toLocaleString()}
              hint={`Within ${summary.thresholds.warn_days} days`}
              info={`The newest credential ends within ${summary.thresholds.warn_days} days: renew it before the app stops signing in.`}
            />
            <KpiCard
              label="Without an owner"
              value={summary.totals.without_owner.toLocaleString()}
              hint={summary.totals.owners_not_read ? `${summary.totals.owners_not_read.toLocaleString()} not read yet` : "Nobody responsible"}
              info="Registrations whose owners were read and who have none."
            />
            <KpiCard
              label="High privilege"
              value={summary.totals.high_privilege.toLocaleString()}
              hint="Ask for .All and write permissions"
              info="Registrations that ask for at least one permission covering every object (.All) and at least one that can change data (Write, ReadWrite or FullControl)."
            />
          </div>

          <ChartCard
            title="All app registrations"
            size="section"
            flush
            subtitle={`${total.toLocaleString()} registrations`}
          >
            <ServerList<Registration>
              endpoint="/admin/apps/registrations"
              concern={concern}
              columns={COLUMNS}
              rowKey={(a) => a.id}
              defaultSort="display_name"
              searchPlaceholder="Name, client ID or domain"
              emptyMessage="No app registrations."
              refreshKey={demoLoaded}
              filters={[
                { key: "credential_state", label: "Credentials", options: Object.entries(CREDENTIAL_WORDS) as [string, string][] },
                { key: "owners", label: "Owners", options: [["none", "No owner"], ["has", "Has an owner"]] },
                { key: "risk", label: "Permissions", options: [["any", "Any .All or write"], ["all", "Covers all (.All)"], ["write", "Can write"]] },
                { key: "audience", label: "Audience", options: summary.audiences.filter((a) => a.audience).map((a) => [a.audience as string, AUDIENCE[a.audience as string] ?? (a.audience as string)]) },
              ]}
              onData={(d) => setAnyDemo(((d.items as Registration[]) ?? []).some((a) => a.demo))}
            />
            <p className="px-5 pt-4 text-xs text-slate-400 dark:text-slate-500">
              {[fresh.last_success_at && `Registrations as of ${fmtDateTime(fresh.last_success_at)}`, anyDemo && "◐ Demo data"].filter(Boolean).join(" · ")}
              {lastRun ? ` · ${lastRun.mark} Last run ${lastRun.word.toLowerCase()} ${fmtDateTime(fresh.last_run_at)}` : ""}
            </p>
          </ChartCard>
        </>
      )}
    </div>
  );
}
