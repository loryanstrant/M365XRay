import { useMemo } from "react";
import type { Column } from "../../../../components/DataTable";
import ClassicDonut from "../../components/ClassicDonut";
import ClassicPage from "../../components/ClassicPage";
import ClassicTable from "../../components/ClassicTable";
import DrillLink from "../../components/DrillLink";
import NotAvailable from "../../components/NotAvailable";
import Slicer, { distinctOptions } from "../../components/Slicer";
import { applySlicers, useSlicers } from "../../components/useSlicer";
import { BASE, PageState, useLoad } from "./shared";

export interface ChannelMember {
  user_id: string;
  display_name: string | null;
  email: string | null;
  is_external: boolean;
  tenant_name: string | null;
  tenant_id: string | null;
  channel_name: string | null;
  team_id: string;
  channel_id: string;
}
interface Members {
  members: ChannelMember[];
  members_truncated: boolean;
}
interface Profiles {
  items: { direction: string; user_id: string; tenant_name: string; display_name: string | null }[];
  truncated: boolean;
}

const person = (m: ChannelMember) => m.display_name || m.email || m.user_id;
const org = (m: ChannelMember) => m.tenant_name || m.tenant_id || "Unknown organisation";

const OUT_COLS: Column<Profiles["items"][number]>[] = [
  { key: "org", header: "External organisation", filter: "select", accessor: (p) => p.tenant_name },
  { key: "user", header: "Our user", accessor: (p) => p.display_name ?? p.user_id },
];
const EXT_COLS: Column<ChannelMember>[] = [
  { key: "org", header: "External organisation", filter: "select", accessor: org },
  { key: "user", header: "External user", accessor: person },
  { key: "channel", header: "In channel", accessor: (m) => m.channel_name ?? m.channel_id },
];

export default function SharedChannelUsers() {
  const mem = useLoad<Members>("/inventory/shared-channels");
  const prof = useLoad<Profiles>(`${BASE}/external-profiles`);
  const slicers = useSlicers();
  const ext = useMemo(() => (mem.data?.members ?? []).filter((m) => m.is_external), [mem.data]);
  const out = useMemo(() => (prof.data?.items ?? []).filter((p) => p.direction === "outbound"), [prof.data]);
  const extRows = useMemo(() => applySlicers(ext, slicers, { org, user: person }), [ext, slicers]);
  const outRows = useMemo(
    () => applySlicers(out, slicers, { org: (p) => p.tenant_name, user: (p) => p.display_name ?? p.user_id }),
    [out, slicers],
  );
  if (!mem.data || !prof.data) return <PageState error={mem.error ?? prof.error} loading />;

  const internal = mem.data.members.filter((m) => !m.is_external).length;
  return (
    <ClassicPage
      title="Shared channel users"
      subtitle="Our people who share their profile with other organisations, and the people from other organisations who are in our shared channels."
      slicers={
        <>
          <Slicer param="user" label="User" options={[...distinctOptions(ext, person), ...distinctOptions(out, (p) => p.display_name)]} />
          <Slicer param="org" label="External organisation" options={[...new Set([...distinctOptions(ext, org), ...distinctOptions(out, (p) => p.tenant_name)])]} />
        </>
      }
    >
      <ClassicDonut
        title="Internal and external members"
        subtitle="Members of shared channels hosted in this organisation"
        data={[
          { name: "Internal members", value: internal },
          { name: "External members", value: mem.data.members.length - internal },
        ]}
        valueLabel="Members"
        className="col-span-12 lg:col-span-4"
      />
      <ClassicTable title="Internal users in external organisations" subtitle="Direct connect profiles we share outward" columns={OUT_COLS} rows={outRows} getRowKey={(p) => `${p.user_id}/${p.tenant_name}`} className="col-span-12 lg:col-span-4" emptyMessage="No profiles are shared with other organisations, or the profile-sharing read is not available (beta Graph, needs Directory permission)." />
      <ClassicTable title="External users" columns={EXT_COLS} rows={extRows} getRowKey={(m) => `${m.team_id}/${m.channel_id}/${m.user_id}`} className="col-span-12 lg:col-span-4" />
      <NotAvailable
        title="Internal members of channels hosted elsewhere"
        missing="Members of incoming shared channels"
        why="Another organisation hosts those channels, so Microsoft Graph does not let this tenant list their members."
        className="col-span-12 lg:col-span-6"
      />
      <p className="col-span-12 text-xs text-slate-500 dark:text-slate-400">
        <DrillLink slug="shared-channel-external-members">External members by team and channel →</DrillLink>
      </p>
    </ClassicPage>
  );
}
