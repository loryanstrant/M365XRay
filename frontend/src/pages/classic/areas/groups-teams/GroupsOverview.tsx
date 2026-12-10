import { useMemo } from "react";
import ClassicDonut from "../../components/ClassicDonut";
import ClassicPage from "../../components/ClassicPage";
import DrillLink from "../../components/DrillLink";
import KpiCard from "../../components/KpiCard";
import { applySlicers, useSlicers } from "../../components/useSlicer";
import {
  BASE,
  GROUP_TYPE_LABEL,
  PageState,
  TruncatedNote,
  countBy,
  useLoad,
  type GroupRow,
  type GroupsView,
} from "./shared";

const ownerBand = (g: GroupRow): string =>
  !g.owners_supported
    ? "Owners not supported"
    : g.owner_count == null
      ? "Not collected"
      : g.owner_count === 0
        ? "No owners"
        : g.owner_count === 1
          ? "One owner"
          : "Two or more owners";
const memberBand = (g: GroupRow): string =>
  g.member_count == null
    ? "Not collected"
    : g.member_count === 0
      ? "No members"
      : g.member_count === 1
        ? "One member"
        : "Two or more members";
const typeLabel = (g: GroupRow): string => GROUP_TYPE_LABEL[g.group_type] ?? g.group_type;
const visibility = (g: GroupRow): string => g.visibility || "Not set";

export default function GroupsOverview() {
  const { data, error } = useLoad<GroupsView>(`${BASE}/groups`);
  const slicers = useSlicers();
  const all = useMemo(() => data?.items ?? [], [data]);
  const rows = useMemo(
    () => applySlicers(all, slicers, { type: typeLabel, owners: ownerBand, visibility, members: memberBand }),
    [all, slicers],
  );
  const m365 = useMemo(() => rows.filter((g) => g.group_type === "m365"), [rows]);

  if (!data) return <PageState error={error} loading />;

  return (
    <ClassicPage
      title="Groups overview"
      subtitle="Every group in Entra ID: what kind, who owns it, how many members. Click a slice to filter the page."
    >
      <KpiCard label="Total groups in Entra ID" value={rows.length.toLocaleString()} hint="After any slice you picked" />
      <KpiCard label="Microsoft 365 groups" value={m365.length.toLocaleString()} />
      <KpiCard
        label="Groups with guests"
        value={rows.filter((g) => (g.guest_count ?? 0) > 0).length.toLocaleString()}
        hint="At least one guest member"
      />
      <KpiCard
        label="Groups with fewer than two owners"
        value={rows.filter((g) => g.owners_supported && (g.owner_count ?? 2) < 2).length.toLocaleString()}
        footer={<DrillLink slug="group-listing">See the listing →</DrillLink>}
      />
      <TruncatedNote shown={all.length} total={data.total} />
      <ClassicDonut
        title="Groups by type"
        subtitle="All groups in Entra ID"
        data={countBy(all, typeLabel)}
        slicer="type"
        valueLabel="Groups"
        className="col-span-12 lg:col-span-6"
      />
      <ClassicDonut
        title="Owners per group"
        subtitle="Groups with fewer than two owners are the risk. Distribution lists have no owners in Microsoft Graph."
        data={countBy(all, ownerBand)}
        slicer="owners"
        valueLabel="Groups"
        className="col-span-12 lg:col-span-6"
      />
      <ClassicDonut
        title="Microsoft 365 groups by visibility"
        subtitle="Public, private or hidden membership"
        data={countBy(
          all.filter((g) => g.group_type === "m365"),
          visibility,
        )}
        slicer="visibility"
        valueLabel="Groups"
        className="col-span-12 lg:col-span-6"
      />
      <ClassicDonut
        title="Members per group"
        subtitle="Groups with fewer than two members"
        data={countBy(all, memberBand)}
        slicer="members"
        valueLabel="Groups"
        className="col-span-12 lg:col-span-6"
      />
    </ClassicPage>
  );
}
