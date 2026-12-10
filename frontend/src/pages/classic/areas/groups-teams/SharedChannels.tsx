import { useMemo } from "react";
import type { Column } from "../../../../components/DataTable";
import ClassicDonut from "../../components/ClassicDonut";
import ClassicPage from "../../components/ClassicPage";
import ClassicTable from "../../components/ClassicTable";
import DrillLink from "../../components/DrillLink";
import KpiCard from "../../components/KpiCard";
import Slicer, { distinctOptions } from "../../components/Slicer";
import { applySlicers, useSlicers } from "../../components/useSlicer";
import { PageState, countBy, useLoad } from "./shared";

export interface SharedChannel {
  id: string;
  team_id: string;
  team_name: string | null;
  display_name: string | null;
  direction: "hosted" | "incoming";
  partner_tenants: string[];
  web_url: string | null;
}
export interface SharedView {
  channels: SharedChannel[];
  summary: { hosted_channels: number; incoming_channels: number; external_tenants: number };
}

interface Row {
  key: string;
  channel: SharedChannel;
  partner: string;
}

const NO_PARTNER = "No partner organisation";
const team = (r: Row) => r.channel.team_name || r.channel.team_id;
const location = (r: Row) => (r.channel.direction === "hosted" ? "Hosted here" : "Hosted by another organisation");

const COLUMNS: Column<Row>[] = [
  { key: "partner", header: "Partner organisation", filter: "select", accessor: (r) => r.partner },
  {
    key: "team",
    header: "Team",
    accessor: team,
    render: (r) => (
      <DrillLink slug="group-details" params={{ group: r.channel.team_id }} carry={false}>
        {team(r)}
      </DrillLink>
    ),
  },
  { key: "channel", header: "Shared channel", accessor: (r) => r.channel.display_name ?? r.channel.id },
  { key: "location", header: "Channel location", filter: "select", accessor: location },
];

export default function SharedChannels() {
  const { data, error } = useLoad<SharedView>("/inventory/shared-channels");
  const slicers = useSlicers();
  const all = useMemo<Row[]>(
    () =>
      (data?.channels ?? []).flatMap((c) =>
        (c.partner_tenants.length ? c.partner_tenants : [NO_PARTNER]).map((p) => ({
          key: `${c.team_id}/${c.id}/${p}`,
          channel: c,
          partner: p,
        })),
      ),
    [data],
  );
  const rows = useMemo(() => applySlicers(all, slicers, { team, partner: (r) => r.partner, location }), [all, slicers]);
  if (!data) return <PageState error={error} loading />;

  const channelCount = new Set(rows.map((r) => `${r.channel.team_id}/${r.channel.id}`)).size;
  return (
    <ClassicPage
      title="Shared channels"
      subtitle="Which teams share channels, and with which organisations."
      slicers={
        <>
          <Slicer param="team" label="Team" options={distinctOptions(all, team)} />
          <Slicer param="location" label="Channel location" options={distinctOptions(all, location)} />
          <Slicer param="partner" label="Partner organisation" options={distinctOptions(all, (r) => r.partner)} />
        </>
      }
    >
      <KpiCard label="Shared channels" value={channelCount.toLocaleString()} />
      <KpiCard label="Partner organisations" value={new Set(rows.map((r) => r.partner).filter((p) => p !== NO_PARTNER)).size.toLocaleString()} />
      <ClassicDonut title="Channel location" data={countBy(
          all.filter((r, i) => all.findIndex((x) => x.channel === r.channel) === i),
          location,
        )} slicer="location" valueLabel="Channels" className="col-span-12 lg:col-span-6" />
      <ClassicTable
        title="Shared channels by partner"
        columns={COLUMNS}
        rows={rows}
        getRowKey={(r) => r.key}
        maxBodyHeight="min(34rem, 60vh)"
        info="A channel shared with several organisations appears once for each. See Shared channel users and External members for who is in them."
      />
      <p className="col-span-12 text-xs text-slate-500 dark:text-slate-400">
        <DrillLink slug="shared-channel-users">Internal and external users →</DrillLink>
      </p>
    </ClassicPage>
  );
}
