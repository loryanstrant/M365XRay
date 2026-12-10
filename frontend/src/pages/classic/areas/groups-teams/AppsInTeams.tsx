import { useMemo } from "react";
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
  apps: { id: string; name: string | null; publisher: string | null; installs: number | null; requested_rsc: number }[];
  teams: { id: string; name: string | null; installed_apps: number | null; listed_apps: string[] }[];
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
  { key: "count", header: "Apps installed", type: "number", align: "right", accessor: (t) => t.installed_apps },
  {
    key: "listed",
    header: "Organisation, sideloaded and permission-requesting apps",
    fill: true,
    accessor: (t) => t.listed_apps.join(", "),
    render: (t) => <span className="block truncate" title={t.listed_apps.join(", ")}>{t.listed_apps.join(", ") || "—"}</span>,
  },
];

export default function AppsInTeams() {
  const { data, error } = useLoad<View>(`${BASE}/apps`);
  const slicers = useSlicers();
  const all = useMemo(() => data?.teams ?? [], [data]);
  const rows = useMemo(() => {
    const picked = slicers.app ?? [];
    const byTeam = applySlicers(all, slicers, { team: teamName });
    return picked.length ? byTeam.filter((t) => t.listed_apps.some((a) => picked.includes(a))) : byTeam;
  }, [all, slicers]);
  if (!data) return <PageState error={error} loading />;

  const counted = rows.filter((t) => t.installed_apps != null);
  const total = counted.reduce((s, t) => s + (t.installed_apps ?? 0), 0);
  const topTeams = [...counted]
    .sort((a, b) => (b.installed_apps ?? 0) - (a.installed_apps ?? 0) || teamName(a).localeCompare(teamName(b)))
    .slice(0, 12)
    .map((t) => ({ name: teamName(t), value: t.installed_apps ?? 0 }));
  const topApps = data.apps
    .filter((a) => (a.installs ?? 0) > 0)
    .sort((a, b) => (b.installs ?? 0) - (a.installs ?? 0) || (a.name ?? "").localeCompare(b.name ?? ""))
    .slice(0, 20)
    .map((a) => ({ name: a.name ?? a.id, value: a.installs ?? 0 }));

  return (
    <ClassicPage
      title="Apps in Teams"
      subtitle="Which apps are installed in which teams. Store apps are counted for every team; organisation, sideloaded and permission-requesting apps are also named."
      slicers={
        <>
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
      <KpiCard label="Installed apps" value={total.toLocaleString()} hint="Across the teams shown" />
      <KpiCard label="Average apps per team" value={counted.length ? (total / counted.length).toFixed(1) : "0"} />
      <KpiCard label="Apps in the catalogue" value={data.apps.length.toLocaleString()} footer={<DrillLink slug="teams-overview">Teams overview →</DrillLink>} />
      <ClassicColumn title="Teams with the most apps" data={topTeams} slicer="team" valueLabel="Apps" className="col-span-12 lg:col-span-6" />
      <ClassicBar title="App instances" subtitle="Teams each app is installed in" data={topApps} valueLabel="Teams" className="col-span-12 lg:col-span-6" />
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
