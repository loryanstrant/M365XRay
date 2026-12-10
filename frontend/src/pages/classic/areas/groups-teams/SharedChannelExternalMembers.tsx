import { useMemo } from "react";
import type { Column } from "../../../../components/DataTable";
import ClassicPage from "../../components/ClassicPage";
import ClassicTable from "../../components/ClassicTable";
import DrillLink from "../../components/DrillLink";
import KpiCard from "../../components/KpiCard";
import Slicer, { distinctOptions } from "../../components/Slicer";
import { applySlicers, useSlicers } from "../../components/useSlicer";
import { PageState, useLoad } from "./shared";

interface View {
  channels: { id: string; team_id: string; team_name: string | null }[];
  members: {
    user_id: string;
    display_name: string | null;
    email: string | null;
    is_external: boolean;
    origin: string;
    tenant_id: string | null;
    tenant_name: string | null;
    channel_id: string;
    channel_name: string | null;
    team_id: string;
  }[];
}
interface Row {
  key: string;
  team_id: string;
  team: string;
  org: string;
  user: string;
  channel: string;
  origin: string;
}

const COLUMNS: Column<Row>[] = [
  {
    key: "team",
    header: "Team",
    accessor: (r) => r.team,
    render: (r) => (
      <DrillLink slug="group-details" params={{ group: r.team_id }} carry={false}>
        {r.team}
      </DrillLink>
    ),
  },
  { key: "org", header: "External organisation", filter: "select", accessor: (r) => r.org },
  { key: "user", header: "External user", accessor: (r) => r.user },
  { key: "channel", header: "Channel", accessor: (r) => r.channel },
  { key: "origin", header: "Joined", filter: "select", accessor: (r) => r.origin },
];

export default function SharedChannelExternalMembers() {
  const { data, error } = useLoad<View>("/inventory/shared-channels");
  const slicers = useSlicers();
  const all = useMemo<Row[]>(() => {
    if (!data) return [];
    const teams = new Map(data.channels.map((c) => [c.team_id, c.team_name]));
    return data.members
      .filter((m) => m.is_external)
      .map((m) => ({
        key: `${m.team_id}/${m.channel_id}/${m.user_id}`,
        team_id: m.team_id,
        team: teams.get(m.team_id) || m.team_id,
        org: m.tenant_name || m.tenant_id || "Unknown organisation",
        user: m.display_name || m.email || m.user_id,
        channel: m.channel_name ?? m.channel_id,
        origin: m.origin === "direct" ? "Directly" : "Through a shared team",
      }));
  }, [data]);
  const rows = useMemo(
    () => applySlicers(all, slicers, { team: (r) => r.team, user: (r) => r.user, channel: (r) => r.channel, org: (r) => r.org }),
    [all, slicers],
  );
  if (!data) return <PageState error={error} loading />;

  return (
    <ClassicPage
      title="Shared channel external members"
      subtitle="People from other organisations in the shared channels this organisation hosts."
      slicers={
        <>
          <Slicer param="team" label="Team" options={distinctOptions(all, (r) => r.team)} />
          <Slicer param="user" label="External user" options={distinctOptions(all, (r) => r.user)} />
          <Slicer param="channel" label="Channel" options={distinctOptions(all, (r) => r.channel)} />
          <Slicer param="org" label="External organisation" options={distinctOptions(all, (r) => r.org)} />
        </>
      }
    >
      <KpiCard label="External members" value={rows.length.toLocaleString()} />
      <KpiCard label="Organisations" value={new Set(rows.map((r) => r.org)).size.toLocaleString()} />
      <ClassicTable title="External members" columns={COLUMNS} rows={rows} getRowKey={(r) => r.key} maxBodyHeight="min(34rem, 60vh)" emptyMessage="No external members were found in hosted shared channels." />
    </ClassicPage>
  );
}
