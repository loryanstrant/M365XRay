import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { RscGrantRow, TeamsAppRow, TeamsAppsSummary, TeamsPublisher } from "../api/teamsApps";
import { Mark, RUN_STATE } from "../components/AppBits";
import ChartCard from "../components/ChartCard";
import ConcernFilterBanner, { useConcernParam } from "../components/ConcernFilterBanner";
import { LoadDemoDataButton } from "../components/DemoDataCard";
import EmptyState from "../components/EmptyState";
import KpiCard from "../components/KpiCard";
import ServerList, { type ServerColumn } from "../components/ServerList";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { fmtDateTime } from "../lib/format";

// Teams apps and permissions (issue #35). Admin only; API: /inventory/teams-apps.

const PUBLISHER: Record<TeamsPublisher, { mark: string; word: string; tone: string }> = {
  store: { mark: "◆", word: "Teams store", tone: "text-brand-700 dark:text-brand-300" },
  organization: { mark: "●", word: "Your organisation", tone: "text-emerald-700 dark:text-emerald-400" },
  sideloaded: { mark: "◐", word: "Sideloaded", tone: "text-amber-700 dark:text-amber-400" },
};

function Perms({ items, empty }: { items: { name: string | null; is_write: boolean; description: string | null; teams?: number }[]; empty: string }) {
  if (items.length === 0) return <span className="text-slate-400 dark:text-slate-500">{empty}</span>;
  const shown = items.slice(0, 3);
  return (
    <div className="space-y-0.5 text-xs">
      {shown.map((p) => (
        <div key={p.name ?? ""} title={p.description ?? undefined}>
          <span aria-hidden>{p.is_write ? "▲" : "○"}</span> <span className="font-mono">{p.name}</span>
          <span className="sr-only">{p.is_write ? " (can change content)" : " (read only)"}</span>
          {p.teams !== undefined && <span className="text-slate-400 dark:text-slate-500"> · {p.teams} team{p.teams === 1 ? "" : "s"}</span>}
        </div>
      ))}
      {items.length > shown.length && <div className="text-slate-400 dark:text-slate-500">+{items.length - shown.length} more</div>}
    </div>
  );
}

const APP_COLUMNS: ServerColumn<TeamsAppRow>[] = [
  {
    key: "name",
    header: "App",
    sort: "display_name",
    render: (a) => (
      <>
        <span className="font-medium">{a.display_name ?? a.id}</span>
        <div className="text-xs text-slate-400 dark:text-slate-500">
          {a.version ? `v${a.version}` : "—"}
          {!a.in_catalogue && " · not in the catalogue"}
          {a.publishing_state && a.publishing_state !== "published" && ` · ${a.publishing_state}`}
        </div>
      </>
    ),
  },
  { key: "publisher", header: "Publisher", sort: "publisher", render: (a) => <Mark {...PUBLISHER[a.publisher]} /> },
  {
    key: "installs",
    header: "Installed in",
    sort: "installs",
    firstDir: "desc",
    render: (a) => (a.install_count === null ? <span className="text-slate-400 dark:text-slate-500">Not collected</span> : `${a.install_count.toLocaleString()} team${a.install_count === 1 ? "" : "s"}`),
  },
  { key: "requested", header: "Asks for (RSC)", sort: "requested", firstDir: "desc", render: (a) => <Perms items={a.requested_rsc} empty="None" /> },
  {
    key: "granted",
    header: "Granted in teams",
    sort: "granted",
    firstDir: "desc",
    render: (a) => (
      <>
        <Perms items={a.granted_rsc} empty="None" />
        {a.granted_teams > 0 && <div className="text-xs text-slate-400 dark:text-slate-500">{a.granted_teams} team{a.granted_teams === 1 ? "" : "s"}</div>}
      </>
    ),
  },
  {
    key: "entra",
    header: "Entra app",
    render: (a) =>
      a.entra_app_id ? (
        <Link to={`/apps/${a.entra_app_id}`} className="text-brand-700 hover:underline dark:text-brand-300">
          Open App 360
        </Link>
      ) : a.azure_ad_app_id ? (
        <span className="text-xs text-slate-500 dark:text-slate-400">Not in this tenant</span>
      ) : (
        <span className="text-xs text-slate-400 dark:text-slate-500">None</span>
      ),
  },
];

const GRANT_COLUMNS: ServerColumn<RscGrantRow>[] = [
  {
    key: "permission",
    header: "Permission",
    sort: "permission",
    render: (g) => (
      <>
        <span className="font-mono text-xs">{g.permission}</span>
        {g.description && <div className="text-xs text-slate-400 dark:text-slate-500">{g.description}</div>}
      </>
    ),
  },
  {
    key: "write",
    header: "Can change content",
    render: (g) => (g.is_write ? <Mark mark="▲" word="Yes" tone="text-amber-700 dark:text-amber-400" /> : <Mark mark="○" word="Read only" tone="text-slate-600 dark:text-slate-300" />),
  },
  {
    key: "app",
    header: "App",
    sort: "app",
    render: (g) =>
      g.entra_app_id ? (
        <Link to={`/apps/${g.entra_app_id}`} className="font-medium text-brand-700 hover:underline dark:text-brand-300">
          {g.app_name ?? g.client_app_id}
        </Link>
      ) : (
        <span>{g.app_name ?? g.client_app_id ?? "—"}</span>
      ),
  },
  { key: "type", header: "Type", sort: "type", render: (g) => (g.type === "application" ? "Application" : g.type === "delegated" ? "Delegated" : "—") },
  { key: "teams", header: "Teams", sort: "teams", firstDir: "desc", render: (g) => g.teams.toLocaleString() },
];

export default function TeamsAppsPage() {
  const { demoLoaded } = useDemoStatus();
  const concern = useConcernParam();
  const [summary, setSummary] = useState<TeamsAppsSummary | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [anyDemo, setAnyDemo] = useState(false);

  useEffect(() => {
    let live = true;
    api<TeamsAppsSummary>("/inventory/teams-apps/summary")
      .then((d) => live && setSummary(d))
      .catch((e) => live && setError(e instanceof ApiError && e.status === 403 ? "Teams apps are for administrators." : e instanceof Error ? e.message : "Couldn't load Teams apps"));
    return () => {
      live = false;
    };
  }, [demoLoaded]);

  const total = summary?.totals.apps ?? 0;
  const cat = summary?.freshness.catalogue;
  const inst = summary?.freshness.installed;
  const catRun = cat?.last_run_status ? RUN_STATE[cat.last_run_status] : null;
  const instRun = inst?.last_run_status ? RUN_STATE[inst.last_run_status] : null;

  return (
    <div className="mx-auto max-w-[1600px] space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Teams apps and permissions</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          The apps in your Teams catalogue and sideloaded into teams, who published them, how many teams have them and what resource-specific consent (RSC) they ask for and hold.
        </p>
      </div>

      <ConcernFilterBanner />
      {error && <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{error}</div>}

      {summary && total === 0 && (
        <>
          <EmptyState title="No Teams apps yet">
            This page fills in once Teams app catalogue (<code className="font-mono text-xs">teams.apps_catalogue</code>) and Teams installed apps (
            <code className="font-mono text-xs">teams.installed_apps</code>) have run
            {demoLoaded === false ? ". You can also load fictional demo data to look around." : "."}
          </EmptyState>
          {demoLoaded === false && <LoadDemoDataButton />}
        </>
      )}

      {summary && total > 0 && (
        <>
          {!summary.installs_collected && (
            <EmptyState title="Installs haven't been collected yet">
              Run Teams installed apps to see how many teams have each app and which resource-specific permissions they hold.
            </EmptyState>
          )}
          <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-5">
            <KpiCard label="Apps" value={total.toLocaleString()} hint={`${summary.totals.installed.toLocaleString()} installed in a team`} info="Apps in the Teams catalogue, plus sideloaded apps found in teams." />
            <KpiCard label="Ask for RSC" value={summary.totals.requesting_rsc.toLocaleString()} hint="Resource-specific consent" info="Apps whose manifest asks for permissions on the teams or chats they are installed in." />
            <KpiCard label="Hold RSC" value={summary.totals.granted_rsc.toLocaleString()} hint={`${summary.totals.grants.toLocaleString()} grants in ${summary.totals.teams_with_grants.toLocaleString()} teams`} info="Apps that have been granted at least one resource-specific permission in a team." />
            <KpiCard label="Can change content" value={summary.totals.granted_write.toLocaleString()} hint="Write, create, send or delete" info="Apps holding a granted RSC permission that can change content in a team." />
            <KpiCard label="Match an Entra app" value={summary.totals.linked.toLocaleString()} hint="Open App 360" info="Apps whose Entra application ID exists in this tenant as an app registration or service principal." />
          </div>

          <ChartCard title="Apps" size="section" flush subtitle={`${total.toLocaleString()} apps`}>
            <ServerList<TeamsAppRow>
              endpoint="/inventory/teams-apps"
              concern={concern}
              columns={APP_COLUMNS}
              rowKey={(a) => a.id}
              defaultSort="display_name"
              searchPlaceholder="App name or ID"
              emptyMessage="No apps match."
              refreshKey={demoLoaded}
              filters={[
                { key: "publisher", label: "Publisher", options: summary.publishers.filter((p) => p.count > 0).map((p) => [p.kind, p.label]) },
                { key: "rsc", label: "RSC", options: [["requested", "Asks for RSC"], ["granted", "Holds RSC"], ["write", "Can change content"], ["none", "None"]] },
                { key: "installed", label: "Installed", options: [["yes", "In at least one team"], ["no", "In no team"]] },
                { key: "linked", label: "Entra app", options: [["yes", "Matches an Entra app"], ["no", "No match"]] },
              ]}
              onData={(d) => setAnyDemo(((d.items as TeamsAppRow[]) ?? []).some((a) => a.demo))}
            />
            <p className="px-5 pt-4 text-xs text-slate-400 dark:text-slate-500">
              {[
                cat?.last_success_at && `Catalogue as of ${fmtDateTime(cat.last_success_at)}`,
                inst?.last_success_at && `Installs as of ${fmtDateTime(inst.last_success_at)}`,
                anyDemo && "◐ Demo data",
                catRun && `${catRun.mark} Catalogue run ${catRun.word.toLowerCase()}`,
                instRun && `${instRun.mark} Installs run ${instRun.word.toLowerCase()}`,
              ].filter(Boolean).join(" · ")}
            </p>
            <p className="px-5 pb-4 pt-1 text-xs text-slate-400 dark:text-slate-500">
              Store apps that every team gets and that hold no consent are counted, not listed per team. Per-user installs are not collected.
            </p>
          </ChartCard>

          <ChartCard title="Resource-specific consent granted" size="section" flush subtitle="One row per app and permission">
            <ServerList<RscGrantRow>
              endpoint="/inventory/teams-apps/grants"
              columns={GRANT_COLUMNS}
              rowKey={(g) => `${g.client_app_id}:${g.permission}:${g.type}`}
              defaultSort="permission"
              searchPlaceholder="Permission, app or client ID"
              emptyMessage="No resource-specific consent has been granted in any team."
              refreshKey={demoLoaded}
              filters={[
                { key: "write", label: "Can change content", options: [["yes", "Yes"], ["no", "Read only"]] },
                { key: "type", label: "Type", options: [["application", "Application"], ["delegated", "Delegated"]] },
              ]}
            />
          </ChartCard>
        </>
      )}
    </div>
  );
}
