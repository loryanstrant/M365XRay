import { useMemo } from "react";
import type { Column } from "../../../../components/DataTable";
import ClassicBar from "../../components/ClassicBar";
import ClassicPage from "../../components/ClassicPage";
import ClassicTable from "../../components/ClassicTable";
import DrillLink from "../../components/DrillLink";
import KpiCard from "../../components/KpiCard";
import Slicer, { distinctOptions } from "../../components/Slicer";
import { applySlicers, useSlicers } from "../../components/useSlicer";
import { BASE, PageState, useLoad } from "./shared";

interface Row {
  team_id: string;
  team_name: string | null;
  channel_name: string;
  channel_type: string;
  url: string | null;
  gb_used: number | null;
  file_count: number | null;
}
interface View {
  items: Row[];
  truncated: boolean;
}

const team = (r: Row) => r.team_name || r.team_id;
const gb = (n: number) => `${n.toLocaleString(undefined, { maximumFractionDigits: 2 })} GB`;

const COLUMNS: Column<Row>[] = [
  {
    key: "team",
    header: "Team",
    accessor: team,
    render: (r) => (
      <DrillLink slug="group-details" params={{ group: r.team_id }} carry={false}>
        {team(r)}
      </DrillLink>
    ),
  },
  { key: "channel", header: "Channel", accessor: (r) => r.channel_name },
  { key: "type", header: "Channel type", filter: "select", accessor: (r) => r.channel_type },
  { key: "gb", header: "Storage used", type: "number", align: "right", accessor: (r) => r.gb_used, render: (r) => (r.gb_used == null ? "Not reported" : gb(r.gb_used)) },
  { key: "files", header: "Files", type: "number", align: "right", accessor: (r) => r.file_count },
  {
    key: "url",
    header: "Site",
    render: (r) =>
      r.url ? (
        <a className="text-brand-600 hover:underline dark:text-brand-400" href={r.url} target="_blank" rel="noreferrer">
          Open
        </a>
      ) : (
        "—"
      ),
  },
];

export default function TeamChannelStorage() {
  const { data, error } = useLoad<View>(`${BASE}/team-storage`);
  const slicers = useSlicers();
  const all = useMemo(() => data?.items ?? [], [data]);
  const rows = useMemo(() => applySlicers(all, slicers, { team, type: (r) => r.channel_type }), [all, slicers]);
  if (!data) return <PageState error={error} loading />;

  const total = rows.reduce((s, r) => s + (r.gb_used ?? 0), 0);
  const perTeam = new Map<string, number>();
  rows.forEach((r) => perTeam.set(team(r), (perTeam.get(team(r)) ?? 0) + (r.gb_used ?? 0)));
  const top = [...perTeam]
    .map(([name, value]) => ({ name, value: Math.round(value * 100) / 100 }))
    .sort((a, b) => b.value - a.value || a.name.localeCompare(b.name))
    .slice(0, 12);

  return (
    <ClassicPage
      title="Team and channel storage"
      subtitle="Storage used by each team's site (its standard channels) and by each private or shared channel's own site."
      slicers={
        <>
          <Slicer param="team" label="Team" options={distinctOptions(all, team)} />
          <Slicer param="type" label="Channel type" options={distinctOptions(all, (r) => r.channel_type)} />
        </>
      }
    >
      <KpiCard label="Storage used" value={gb(total)} hint="Sites with a usage report row" />
      <KpiCard label="Teams" value={new Set(rows.map((r) => r.team_id)).size.toLocaleString()} />
      <KpiCard label="Sites without a usage figure" value={rows.filter((r) => r.gb_used == null).length.toLocaleString()} hint="Not in the site usage report, or names concealed" />
      {data.truncated && <p className="col-span-12 text-xs text-amber-700 dark:text-amber-300">▲ The list is capped; some teams are not shown.</p>}
      <ClassicBar title="Largest teams by storage" data={top} slicer="team" valueLabel="GB" className="col-span-12 lg:col-span-6" />
      <ClassicTable title="Team and channel sites" columns={COLUMNS} rows={rows} getRowKey={(r) => `${r.team_id}/${r.channel_name}/${r.channel_type}`} maxBodyHeight="min(34rem, 60vh)" info="Standard channels share the team's site, so they appear as one row per team. Incoming shared channels are hosted by another organisation and are not listed." />
    </ClassicPage>
  );
}
