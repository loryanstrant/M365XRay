import { useMemo } from "react";
import { APP_KIND, type TeamsAppKind } from "../../../../api/teamsApps";
import { SCOPE_NOTE, useTeamsAppScope } from "../../../../components/TeamsAppScope";
import type { Column } from "../../../../components/DataTable";
import ClassicBar from "../../components/ClassicBar";
import ClassicColumn from "../../components/ClassicColumn";
import ClassicPage from "../../components/ClassicPage";
import ClassicTable from "../../components/ClassicTable";
import DrillLink from "../../components/DrillLink";
import KpiCard from "../../components/KpiCard";
import NotAvailable from "../../components/NotAvailable";
import Slicer, { distinctOptions } from "../../components/Slicer";
import { applySlicers, useSlicers } from "../../components/useSlicer";
import { BASE, PageState, useLoad } from "./shared";

interface View {
  app_total: number;
  top: { id: string; name: string | null; kind: TeamsAppKind; installs: number }[];
  teams: { id: string; name: string | null; installed_apps: number | null; named_count: number | null; listed_apps: string[] }[];
  installs_collected: boolean;
  truncated: boolean;
}
type Team = View["teams"][number];

const teamName = (t: Team) => t.name || t.id;

const COLUMNS: Column<Team>[] = [
  {
    key: "team",
    header: "Team",
    accessor: teamName,
    render: (t) => (
      <DrillLink slug="group-details" params={{ group: t.id }} carry={false}>
        {teamName(t)}
      </DrillLink>
    ),
  },
  { key: "count", header: "Named installs in scope", type: "number", align: "right", accessor: (t) => t.named_count },
  { key: "raw", header: "Raw total incl. features", type: "number", align: "right", accessor: (t) => t.installed_apps },
  {
    key: "listed",
    header: "Organisation, sideloaded and permission-requesting apps",
    fill: true,
    accessor: (t) => t.listed_apps.join(", "),
    render: (t) => <span className="block truncate" title={t.listed_apps.join(", ")}>{t.listed_apps.join(", ") || "—"}</span>,
  },
];

export default function AppsInTeams() {
  const { scope, control } = useTeamsAppScope();
  const { data, error } = useLoad<View>(`${BASE}/apps?scope=${scope}`);
  const slicers = useSlicers();
  const all = useMemo(() => data?.teams ?? [], [data]);
  const rows = useMemo(() => {
    const picked = slicers.app ?? [];
    const byTeam = applySlicers(all, slicers, { team: teamName });
    return picked.length ? byTeam.filter((t) => t.listed_apps.some((a) => picked.includes(a))) : byTeam;
  }, [all, slicers]);
  if (!data) return <PageState error={error} loading />;

  const counted = rows.filter((t) => t.named_count != null);
  const total = counted.reduce((s, t) => s + (t.named_count ?? 0), 0);
  const topTeams = counted.filter((t) => t.named_count)
    .sort((a, b) => (b.named_count ?? 0) - (a.named_count ?? 0) || teamName(a).localeCompare(teamName(b)))
    .slice(0, 12)
    .map((t) => ({ name: teamName(t), value: t.named_count ?? 0 }));
  const topApps = data.top.map((a) => ({ name: `${a.name ?? a.id} · ${APP_KIND[a.kind]}`, value: a.installs }));

  return (
    <ClassicPage
      title="Apps in Teams"
      subtitle={`${SCOPE_NOTE} Per-team comparisons cover named installs only. Store entries without RSC are only counted in raw totals and tenant-wide rankings.`}
      slicers={
        <>
          {control}
          <Slicer param="team" label="Team" options={distinctOptions(all, teamName)} />
          <Slicer param="app" label="App (named apps)" options={[...new Set(all.flatMap((t) => t.listed_apps))]} />
        </>
      }
    >
      {!data.installs_collected && (
        <p className="col-span-12 text-sm text-amber-700 dark:text-amber-300">
          ▲ Installed apps have not been collected yet, so counts below may be empty.
        </p>
      )}
      <KpiCard label="Teams" value={rows.length.toLocaleString()} />
      <KpiCard label="Named installs" value={counted.length ? total.toLocaleString() : "—"} hint="Across the teams shown" />
      <KpiCard label="Average named installs per team" value={counted.length ? (total / counted.length).toFixed(1) : "—"} />
      <KpiCard label="Tenant entries in scope" value={data.app_total.toLocaleString()} footer={<DrillLink slug="teams-overview">Teams overview →</DrillLink>} />
      {data.truncated && <p className="muted col-span-12">Classic display limits apply. Team comparisons use the teams shown; some name lists may be incomplete.</p>}
      <ClassicColumn title="Teams with the most named installs" data={topTeams} slicer="team" valueLabel="Installs" className="col-span-12 lg:col-span-6" />
      <ClassicBar title="Tenant-wide installs" subtitle="Teams per entry in scope, independent of team and name filters" data={topApps} valueLabel="Teams" className="col-span-12 lg:col-span-6" />
      <ClassicTable title="Apps by team" columns={COLUMNS} rows={rows} getRowKey={(t) => t.id} maxBodyHeight="min(34rem, 60vh)" />
      <NotAvailable
        title="Every app by name in every team"
        missing="Store apps with no permission request, per team"
        why="X-Ray counts them but does not store one row per team and app: at tenant scale that is millions of rows that say nothing."
        className="col-span-12 md:col-span-6"
      />
    </ClassicPage>
  );
}
