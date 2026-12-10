import { useMemo } from "react";
import type { Column } from "../../../../components/DataTable";
import ClassicPage from "../../components/ClassicPage";
import ClassicTable from "../../components/ClassicTable";
import DrillLink from "../../components/DrillLink";
import KpiCard from "../../components/KpiCard";
import Slicer, { distinctOptions } from "../../components/Slicer";
import { applySlicers, useSlicers } from "../../components/useSlicer";
import {
  BASE,
  GROUP_TYPE_LABEL,
  PageState,
  TruncatedNote,
  groupName,
  useLoad,
  yesNo,
  type GroupRow,
  type GroupsView,
} from "./shared";

const visibility = (g: GroupRow): string => g.visibility || "Not set";
const hasDescription = (g: GroupRow): string => (g.description?.trim() ? "Yes" : "No");
const hasGuests = (g: GroupRow): string => (g.guest_count == null ? "Not collected" : g.guest_count > 0 ? "Yes" : "No");

const COLUMNS: Column<GroupRow>[] = [
  {
    key: "name",
    header: "Group",
    accessor: groupName,
    render: (g) => (
      <DrillLink slug="group-details" params={{ group: g.id }} carry={false}>
        {groupName(g)}
      </DrillLink>
    ),
  },
  { key: "type", header: "Type", filter: "select", accessor: (g) => GROUP_TYPE_LABEL[g.group_type] ?? g.group_type },
  {
    key: "desc",
    header: "Description",
    fill: true,
    accessor: (g) => g.description ?? "",
    render: (g) => <span className="block truncate" title={g.description ?? ""}>{g.description}</span>,
  },
  { key: "owners", header: "Owners", type: "number", align: "right", accessor: (g) => g.owner_count },
  { key: "members", header: "Members", type: "number", align: "right", accessor: (g) => g.member_count },
  { key: "guests", header: "Guests", type: "number", align: "right", accessor: (g) => g.guest_count },
  { key: "team", header: "Team", filter: "select", accessor: (g) => yesNo(g.is_team) },
  { key: "engage", header: "Viva Engage", filter: "select", accessor: (g) => yesNo(g.is_viva_engage) },
  { key: "dynamic", header: "Dynamic", filter: "select", accessor: (g) => yesNo(g.is_dynamic) },
  { key: "shared", header: "Shared channels", filter: "select", accessor: (g) => yesNo(g.has_shared_channels) },
  { key: "mail", header: "Mail enabled", filter: "select", accessor: (g) => yesNo(g.mail_enabled) },
  { key: "sec", header: "Security enabled", filter: "select", accessor: (g) => yesNo(g.security_enabled) },
  { key: "vis", header: "Visibility", filter: "select", accessor: visibility },
  { key: "gal", header: "Hidden from address lists", filter: "select", accessor: (g) => yesNo(g.hide_from_address_lists) },
  { key: "outlook", header: "Hidden from Outlook", filter: "select", accessor: (g) => yesNo(g.hide_from_outlook_clients) },
];

export default function GroupListing() {
  const { data, error } = useLoad<GroupsView>(`${BASE}/groups`);
  const slicers = useSlicers();
  const all = useMemo(() => data?.items ?? [], [data]);
  const rows = useMemo(() => {
    const narrowed = applySlicers(all, slicers, {
      dynamic: (g) => yesNo(g.is_dynamic),
      m365: (g) => (g.group_type === "m365" ? "Yes" : "No"),
      team: (g) => yesNo(g.is_team),
      engage: (g) => yesNo(g.is_viva_engage),
      description: hasDescription,
      shared: (g) => yesNo(g.has_shared_channels),
      mail: (g) => yesNo(g.mail_enabled),
      security: (g) => yesNo(g.security_enabled),
      visibility,
      gal: (g) => yesNo(g.hide_from_address_lists),
      outlook: (g) => yesNo(g.hide_from_outlook_clients),
      guests: hasGuests,
      hub: (g) => g.hub_name,
    });
    const owners = slicers.owner ?? [];
    return owners.length ? narrowed.filter((g) => g.owner_names.some((n) => owners.includes(n))) : narrowed;
  }, [all, slicers]);

  if (!data) return <PageState error={error} loading />;
  const yn = ["Yes", "No"];
  const hubs = distinctOptions(all, (g) => g.hub_name);

  return (
    <ClassicPage
      title="Group listing"
      subtitle="Every group with its settings. Open a group for its Planner boards, lists, site, channels and apps."
      slicers={
        <>
          <Slicer param="owner" label="Owner" options={[...new Set(all.flatMap((g) => g.owner_names))]} />
          {hubs.length > 0 && <Slicer param="hub" label="Hub" options={hubs} />}
          <Slicer param="dynamic" label="Dynamic membership" options={yn} />
          <Slicer param="m365" label="Microsoft 365 group" options={yn} />
          <Slicer param="team" label="Team" options={yn} />
          <Slicer param="engage" label="Viva Engage" options={yn} />
          <Slicer param="description" label="Has description" options={yn} />
          <Slicer param="shared" label="Shared channels" options={yn} />
          <Slicer param="mail" label="Mail enabled" options={yn} />
          <Slicer param="security" label="Security enabled" options={yn} />
          <Slicer param="visibility" label="Visibility" options={distinctOptions(all, visibility)} />
          <Slicer param="gal" label="Hidden from address lists" options={yn} />
          <Slicer param="outlook" label="Hidden from Outlook" options={yn} />
          <Slicer param="guests" label="Contains guests" options={yn} />
        </>
      }
    >
      <KpiCard label="Groups" value={rows.length.toLocaleString()} />
      <KpiCard label="With owners" value={rows.filter((g) => (g.owner_count ?? 0) > 0).length.toLocaleString()} />
      <KpiCard label="Mail enabled" value={rows.filter((g) => g.mail_enabled).length.toLocaleString()} />
      <KpiCard label="Security enabled" value={rows.filter((g) => g.security_enabled).length.toLocaleString()} />
      <TruncatedNote shown={all.length} total={data.total} />
      <ClassicTable
        title="Groups"
        columns={COLUMNS}
        rows={rows}
        getRowKey={(g) => g.id}
        maxBodyHeight="min(42rem, 70vh)"
        info="Hub needs the optional SharePoint admin list source; without it the Hub slicer is hidden. Settings such as hidden from address lists apply to Microsoft 365 groups only."
      />
    </ClassicPage>
  );
}
