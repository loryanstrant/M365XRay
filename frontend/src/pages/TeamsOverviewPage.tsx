import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "../api/client";
import { APP_KIND, type TeamsAppKind } from "../api/teamsApps";
import { SCOPE_NOTE, useTeamsAppScope } from "../components/TeamsAppScope";
import type { GroupFreshness } from "../api/groups";
import ChartCard from "../components/ChartCard";
import { Donut } from "../components/Charts";
import DataTable, { type Column } from "../components/DataTable";
import EmptyState from "../components/EmptyState";
import KpiCard from "../components/KpiCard";
import { useAuth } from "../auth/AuthContext";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { FreshnessLine, LastRunWarning, visibilityLabel } from "./GroupsPage";

interface TeamsOverview {
  summary: {
    total: number; archived: number; with_private_channels: number; with_shared_channels: number;
    with_incoming_channels: number; with_guests: number; channels: number;
  };
  channels_by_type: { type: string; count: number }[];
  incoming_channels: number;
  visibility: { visibility: string; count: number }[];
  apps: { installs: number; installs_collected: boolean; distinct_apps: number; top: { id: string; name: string | null; installs: number; kind: TeamsAppKind }[] };
  freshness: GroupFreshness;
}

const TYPE_LABEL: Record<string, string> = { standard: "Standard", private: "Private", shared: "Shared" };

const APP_COLUMNS: Column<TeamsOverview["apps"]["top"][number]>[] = [
  { key: "name", header: "App", accessor: (a) => a.name, render: (a) => <span className="font-medium">{a.name || "(No name)"}</span> },
  { key: "kind", header: "Classification", filter: "select", accessor: (a) => APP_KIND[a.kind] },
  { key: "installs", header: "Installed in teams", type: "number", align: "right", accessor: (a) => a.installs },
];

export default function TeamsOverviewPage() {
  const { demoLoaded } = useDemoStatus();
  const { user } = useAuth();
  const { scope, control } = useTeamsAppScope();
  const [data, setData] = useState<TeamsOverview | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    setError(null);
    api<TeamsOverview>(`/inventory/teams/overview?scope=${scope}`)
      .then((d) => live && setData(d))
      .catch((e) => live && setError(e instanceof ApiError && e.status === 403 ? "Your access doesn't include the Teams inventory." : e instanceof Error ? e.message : "Couldn't load the overview"));
    return () => {
      live = false;
    };
  }, [demoLoaded, scope]);

  const s = data?.summary;
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Teams overview</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Teams, their channels, shared channels and the apps installed in them. Open a team from{" "}
          <Link to="/groups?team=true" className="font-medium text-brand-700 hover:underline dark:text-brand-400">Groups &amp; Teams</Link>.
        </p>
        {data && <div className="mt-2"><FreshnessLine freshness={data.freshness} what="Teams" /></div>}
      </div>
      {error && <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{error}</div>}
      {!data && !error && <div className="text-sm text-slate-500 dark:text-slate-400">Loading…</div>}
      {data && s && (
        s.total === 0 ? (
          <EmptyState title="No teams collected yet">Run <strong>Teams</strong> on the Collectors page.</EmptyState>
        ) : (
          <>
            <LastRunWarning freshness={data.freshness} what="Teams" />
            <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">
              <KpiCard label="Teams" value={s.total.toLocaleString()} info="Teams currently in the tenant." />
              <KpiCard label="Archived" value={s.archived.toLocaleString()} info="Teams that have been archived and are read-only." />
              <KpiCard label="Channels" value={s.channels.toLocaleString()} info="Channels across all teams." />
              <KpiCard label="With shared channels" value={s.with_shared_channels.toLocaleString()} hint={`${data.incoming_channels.toLocaleString()} incoming from other tenants`} info="Teams that host a shared channel, which can include people from other teams and tenants." />
              <KpiCard label="With guests" value={s.with_guests.toLocaleString()} info="Teams with at least one guest member." />
              <KpiCard label={scope === "all" || scope === "feature" ? "Entries installed" : "Apps installed"} value={data.apps.installs_collected ? data.apps.distinct_apps.toLocaleString() : "—"} hint={data.apps.installs_collected ? `${data.apps.installs.toLocaleString()} installs in scope` : "Not collected"} info="Distinct entries installed in at least one team, using the Teams app scope below." />
            </div>
            <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
              <ChartCard title="Channels by type" info="Standard channels are open to the whole team, private ones to chosen members, shared ones to people outside the team.">
                <Donut
                  centre={s.channels.toLocaleString()}
                  centreLabel="channels"
                  slices={data.channels_by_type.map((c) => ({ name: TYPE_LABEL[c.type] ?? c.type, value: c.count }))}
                />
              </ChartCard>
              <ChartCard title="Team privacy">
                <Donut slices={data.visibility.map((v) => ({ name: visibilityLabel(v.visibility), value: v.count }))} />
              </ChartCard>
            </div>
            <ChartCard
              flush
              title="Most installed in teams"
              subtitle="Top 10 by team count"
              action={user?.is_admin ? <Link to={`/teams-apps?scope=${scope}`} className="text-sm font-medium text-brand-700 hover:underline dark:text-brand-400">Apps and permissions</Link> : undefined}
            >
              <div className="space-y-2 px-5 pb-4">{control}<p className="muted text-sm">{SCOPE_NOTE}</p></div>
              {data.apps.top.length === 0 ? (
                <p className="px-5 text-sm text-slate-500 dark:text-slate-400">{data.apps.installs_collected ? "No installs in this scope." : "Team installs not collected."}</p>
              ) : (
                <DataTable columns={APP_COLUMNS} rows={data.apps.top} getRowKey={(a) => a.id} searchPlaceholder="Search apps" />
              )}
            </ChartCard>
          </>
        )
      )}
    </div>
  );
}
