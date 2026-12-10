import ChartCard from "../../../../components/ChartCard";
import ClassicDonut from "../../components/ClassicDonut";
import ClassicPage from "../../components/ClassicPage";
import DrillLink from "../../components/DrillLink";
import KpiCard from "../../components/KpiCard";
import { BASE, PageState, useLoad } from "./shared";

interface Overview {
  summary: { total: number; archived: number; with_private_channels: number; with_shared_channels: number; with_guests: number; channels: number };
  channels_by_type: { type: string; count: number }[];
  visibility: { visibility: string; count: number }[];
  apps: { installs: number; distinct_apps: number; teams_with_apps: number; top: { name: string; installs: number }[] };
}
interface Shared {
  tenants: { tenant_id: string; display_name: string | null; external_member_count: number }[];
  summary: { hosted_channels: number; incoming_channels: number; external_tenants: number; internal_members: number; external_members: number };
}
interface Apps {
  apps: { publisher: string | null; installs: number | null }[];
  installs_collected: boolean;
}

const PUBLISHER: Record<string, string> = { store: "Microsoft Teams store", organization: "Built by your organisation", sideloaded: "Sideloaded" };
const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

export default function TeamsOverview() {
  const ov = useLoad<Overview>("/inventory/teams/overview");
  const sh = useLoad<Shared>("/inventory/shared-channels");
  const ap = useLoad<Apps>(`${BASE}/apps`);
  if (!ov.data || !sh.data || !ap.data) return <PageState error={ov.error ?? sh.error ?? ap.error} loading />;
  const o = ov.data;
  const s = sh.data;

  const byPublisher = new Map<string, number>();
  ap.data.apps.forEach((a) => {
    const k = PUBLISHER[a.publisher ?? ""] ?? cap(a.publisher ?? "Other");
    byPublisher.set(k, (byPublisher.get(k) ?? 0) + (a.installs ?? 0));
  });

  return (
    <ClassicPage title="Teams overview" subtitle="Teams, their channels, their apps and who they share channels with outside the organisation.">
      <KpiCard label="Teams" value={o.summary.total.toLocaleString()} hint={`${o.summary.archived.toLocaleString()} archived`} footer={<DrillLink slug="team-channel-storage">Storage per team →</DrillLink>} />
      <KpiCard label="Channels" value={o.summary.channels.toLocaleString()} hint={`${o.summary.with_private_channels.toLocaleString()} teams have private channels`} />
      <KpiCard label="Installed apps" value={o.apps.installs.toLocaleString()} hint={`${o.apps.distinct_apps.toLocaleString()} different apps in ${o.apps.teams_with_apps.toLocaleString()} teams`} footer={<DrillLink slug="apps-in-teams">Apps by team →</DrillLink>} />
      <KpiCard label="Teams with shared channels" value={o.summary.with_shared_channels.toLocaleString()} footer={<DrillLink slug="shared-channels">Shared channels →</DrillLink>} />
      <ChartCard title="Shared channel partner organisations" subtitle={`${s.summary.external_tenants.toLocaleString()} organisations`} className="col-span-12 lg:col-span-6">
        {s.tenants.length === 0 ? (
          <p className="text-sm text-slate-600 dark:text-slate-300">No other organisation shares a channel with this one.</p>
        ) : (
          <ul className="max-h-56 space-y-1 overflow-auto text-sm text-slate-700 dark:text-slate-200">
            {[...s.tenants]
              .sort((a, b) => (a.display_name ?? a.tenant_id).localeCompare(b.display_name ?? b.tenant_id))
              .map((t) => (
                <li key={t.tenant_id} className="flex justify-between gap-2">
                  <span>{t.display_name ?? t.tenant_id}</span>
                  <span className="tabular-nums text-slate-500 dark:text-slate-400">{t.external_member_count.toLocaleString()} external members</span>
                </li>
              ))}
          </ul>
        )}
      </ChartCard>
      <ClassicDonut
        title="Apps installed by source"
        subtitle={ap.data.installs_collected ? "Installations across all teams" : "Installs have not been collected yet"}
        data={[...byPublisher].map(([name, value]) => ({ name, value })).sort((a, b) => a.name.localeCompare(b.name))}
        valueLabel="Installs"
        className="col-span-12 lg:col-span-6"
      />
      <ClassicDonut
        title="Shared channel members: inside or outside"
        subtitle="Members of channels hosted in this organisation"
        data={[
          { name: "Internal members", value: s.summary.internal_members },
          { name: "External members", value: s.summary.external_members },
        ]}
        valueLabel="Members"
        className="col-span-12 lg:col-span-6"
      />
      <ClassicDonut
        title="Channels by type"
        data={o.channels_by_type.map((c) => ({ name: cap(c.type), value: c.count }))}
        valueLabel="Channels"
        className="col-span-12 lg:col-span-6"
      />
    </ClassicPage>
  );
}
