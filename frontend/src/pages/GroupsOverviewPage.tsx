import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "../api/client";
import { groupTypeLabel, type GroupFreshness, type GroupListItem, type GroupSummary } from "../api/groups";
import ChartCard from "../components/ChartCard";
import { Donut } from "../components/Charts";
import DataTable, { type Column } from "../components/DataTable";
import EmptyState from "../components/EmptyState";
import KpiCard from "../components/KpiCard";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { FreshnessLine, LastRunWarning, visibilityLabel } from "./GroupsPage";

interface GroupsOverview {
  summary: GroupSummary;
  ownership: { none: number; one: number; two: number; three_or_more: number; not_supported: number; not_collected: number };
  guests: { groups_with_guests: number; guest_memberships: number; m365_groups_with_guests: number };
  m365_visibility: { visibility: string; count: number }[];
  top_guest_groups: GroupListItem[];
  freshness: GroupFreshness;
}

const TOP_COLUMNS: Column<GroupListItem>[] = [
  {
    key: "name",
    header: "Group",
    accessor: (g) => g.display_name,
    render: (g) => (
      <Link to={`/groups/${encodeURIComponent(g.id)}`} className="font-medium text-brand-700 hover:underline dark:text-brand-400">
        {g.display_name || "(No name)"}
      </Link>
    ),
  },
  { key: "type", header: "Type", filter: "select", accessor: (g) => groupTypeLabel(g.group_type) },
  { key: "guests", header: "Guests", type: "number", align: "right", accessor: (g) => g.guest_count },
  { key: "members", header: "Members", type: "number", align: "right", accessor: (g) => g.member_count },
  { key: "owners", header: "Owners", type: "number", align: "right", accessor: (g) => g.owner_count },
];

export default function GroupsOverviewPage() {
  const { demoLoaded } = useDemoStatus();
  const [data, setData] = useState<GroupsOverview | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    api<GroupsOverview>("/inventory/groups/overview")
      .then((d) => live && setData(d))
      .catch((e) => live && setError(e instanceof ApiError && e.status === 403 ? "Your access doesn't include the groups inventory." : e instanceof Error ? e.message : "Couldn't load the overview"));
    return () => {
      live = false;
    };
  }, [demoLoaded]);

  const s = data?.summary;
  const own = data?.ownership;
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Groups overview</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Who owns the tenant's groups, which have guests, and the mix of group types.{" "}
          <Link to="/groups" className="font-medium text-brand-700 hover:underline dark:text-brand-400">All groups</Link>
        </p>
        {data && <div className="mt-2"><FreshnessLine freshness={data.freshness} what="Groups" /></div>}
      </div>
      {error && <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{error}</div>}
      {!data && !error && <div className="text-sm text-slate-500 dark:text-slate-400">Loading…</div>}
      {data && s && own && (
        s.total === 0 ? (
          <EmptyState title="No groups collected yet">Run <strong>Entra groups</strong> on the Collectors page.</EmptyState>
        ) : (
          <>
            <LastRunWarning freshness={data.freshness} what="Groups" />
            <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
              <KpiCard label="Groups" value={s.total.toLocaleString()} info="Every group currently in the tenant." />
              <KpiCard label="Without an owner" value={own.none.toLocaleString()} hint={own.none > 0 ? "▲ Needs an owner" : undefined} info="Microsoft 365 and security groups with no owner. Distribution and mail-enabled security groups are managed in Exchange and aren't counted." />
              <KpiCard label="With guests" value={data.guests.groups_with_guests.toLocaleString()} hint={`${data.guests.guest_memberships.toLocaleString()} guest memberships`} info="Groups with at least one direct guest member." />
              <KpiCard label="Teams" value={s.teams.toLocaleString()} info="Microsoft 365 groups with a team in Microsoft Teams." />
            </div>
            <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
              <ChartCard title="Group types" info="Microsoft 365, security, mail-enabled security and distribution groups.">
                <Donut
                  centre={s.total.toLocaleString()}
                  centreLabel="groups"
                  slices={[
                    { name: "Microsoft 365", value: s.m365 },
                    { name: "Security", value: s.security },
                    { name: "Mail-enabled security", value: s.mail_security },
                    { name: "Distribution", value: s.distribution },
                  ].filter((x) => x.value > 0)}
                />
              </ChartCard>
              <ChartCard title="Ownership" info="Owners per group, for groups where Microsoft Graph returns owners.">
                <Donut
                  slices={[
                    { name: "No owner", value: own.none },
                    { name: "One owner", value: own.one },
                    { name: "Two owners", value: own.two },
                    { name: "Three or more", value: own.three_or_more },
                  ].filter((x) => x.value > 0)}
                />
                {own.not_supported > 0 && (
                  <p className="mt-2 text-xs text-slate-500 dark:text-slate-400">
                    {own.not_supported.toLocaleString()} distribution and mail-enabled security groups are managed in Exchange and left out.
                  </p>
                )}
              </ChartCard>
              <ChartCard title="Microsoft 365 group privacy" info="Public groups can be joined by anyone in the organisation; private ones need an owner's approval.">
                <Donut slices={data.m365_visibility.map((v) => ({ name: visibilityLabel(v.visibility), value: v.count }))} />
              </ChartCard>
            </div>
            <ChartCard
              flush
              title="Groups with the most guests"
              subtitle={`The top ${data.top_guest_groups.length} of ${data.guests.groups_with_guests.toLocaleString()} groups with guests.`}
            >
              {data.top_guest_groups.length === 0 ? (
                <p className="px-5 text-sm text-slate-500 dark:text-slate-400">No group has guest members.</p>
              ) : (
                <DataTable columns={TOP_COLUMNS} rows={data.top_guest_groups} getRowKey={(g) => g.id} searchPlaceholder="Search groups" />
              )}
            </ChartCard>
          </>
        )
      )}
    </div>
  );
}
