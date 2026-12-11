import type { ReactNode } from "react";
import type { LicencesView } from "../../../../api/types";
import ClassicColumn from "../../components/ClassicColumn";
import ClassicDonut from "../../components/ClassicDonut";
import ClassicPage from "../../components/ClassicPage";
import KpiCard from "../../components/KpiCard";
import NotAvailable from "../../components/NotAvailable";
import { BASE, num, PageState, useApi } from "./lib";

interface Named {
  name: string;
  value: number;
}

interface Tenant {
  users: { members: number; guests: number; collected: boolean };
  devices: { total: number; by_state: Named[] | null };
  sharepoint: {
    collected: boolean; sites: number; personal_sites: number; by_template: Named[];
    lists: number; lists_collected: boolean; items_by_template: Named[];
  };
  power_platform: { collected: boolean; environments: number; apps: number; flows: number; by_type: Named[] };
  power_bi: { collected: boolean; workspaces: number; items: number; by_type: Named[] };
  planner: { collected: boolean; plans: number; tasks: number; open_tasks: number; completed_tasks: number };
  bookings: { collected: boolean; calendars: number; published: number };
  groups: { collected: boolean; total: number; teams: number; engage: number; m365: number; by_type: { group_type: string; count: number }[] };
}

const QUARTER = "col-span-12 md:col-span-6 xl:col-span-3";
const STATE_LABEL: Record<string, string> = { active: "Active", stale: "Stale", dormant: "Dormant", never: "Never signed in" };
const GROUP_LABEL: Record<string, string> = {
  m365: "Microsoft 365", security: "Security", mail_security: "Mail-enabled security", distribution: "Distribution list",
};

/** A tile pair (a count and a chart), or one explanation when the source was never collected. */
function Pair({ collected, title, missing, why, children }: {
  collected: boolean; title: string; missing: string; why: string; children: ReactNode;
}) {
  if (!collected) return <NotAvailable title={title} missing={missing} why={why} className="col-span-12 md:col-span-6" />;
  return <>{children}</>;
}

export default function TenantOverview() {
  const tenant = useApi<Tenant>(`${BASE}/tenant`);
  const lic = useApi<LicencesView>("/inventory/licences?exclude_free=false&exclude_trial=false");
  const t = tenant.data;
  if (!t) return <PageState loading={tenant.loading} error={tenant.error} />;

  const skus = lic.data?.skus.filter((s) => !s.ignored) ?? [];
  const health = new Map<string, number>();
  skus.forEach((s) => health.set(s.health.replace("_", " "), (health.get(s.health.replace("_", " ")) ?? 0) + 1));

  return (
    <ClassicPage title="Tenant overview" subtitle="The tenant's main counts. Each tile opens the page behind it.">
      <Pair collected={t.users.collected} title="Users" missing="Users and guests" why="The Entra ID users collector has not run.">
        <KpiCard
          label="Users" value={num(t.users.members + t.users.guests)} className={QUARTER}
          hint={`${num(t.users.members)} members and ${num(t.users.guests)} guests`}
          drill={{ slug: "users-overview", label: "Users overview" }}
        />
        <ClassicDonut
          title="Users" className={QUARTER} valueLabel="Users"
          data={[{ name: "Members", value: t.users.members }, { name: "Guests", value: t.users.guests }]}
        />
      </Pair>
      <Pair collected={t.sharepoint.collected} title="SharePoint" missing="SharePoint sites" why="The SharePoint sites collector has not run.">
        <KpiCard
          label="SharePoint sites" value={num(t.sharepoint.sites)} className={QUARTER}
          hint={`${num(t.sharepoint.personal_sites)} personal sites not counted`}
          drill={{ slug: "sharepoint-overview", label: "SharePoint overview" }}
        />
        {t.sharepoint.by_template.length > 0 ? (
          <ClassicDonut title="Sites by template" className={QUARTER} valueLabel="Sites" data={t.sharepoint.by_template} />
        ) : (
          <NotAvailable
            title="Sites by template" className={QUARTER} missing="Site template"
            why="Template comes from the SharePoint usage report, which has not been collected."
          />
        )}
      </Pair>
      <Pair collected={t.power_platform.collected} title="Power Platform" missing="Power Apps and flows" why="The Power Platform collectors have not run.">
        <KpiCard
          label="Power Platform" value={num(t.power_platform.apps + t.power_platform.flows)} className={QUARTER}
          hint={`${num(t.power_platform.apps)} apps and ${num(t.power_platform.flows)} flows in ${num(t.power_platform.environments)} environments`}
          drill={{ slug: "power-platform-overview", label: "Power Platform overview" }}
        />
        <ClassicColumn title="Power Platform by type" className={QUARTER} valueLabel="Items" data={t.power_platform.by_type} />
      </Pair>
      <Pair collected={t.planner.collected} title="Planner" missing="Planner plans and tasks" why="The Planner collector has not run.">
        <KpiCard label="Planner plans" value={num(t.planner.plans)} className={QUARTER} hint={`${num(t.planner.tasks)} tasks`} />
        <ClassicDonut
          title="Planner tasks" className={QUARTER} valueLabel="Tasks"
          data={[{ name: "Open", value: t.planner.open_tasks }, { name: "Completed", value: t.planner.completed_tasks }]}
        />
      </Pair>
      <KpiCard
        label="Devices" value={num(t.devices.total)} className={QUARTER}
        hint={t.devices.total === 0 ? "No devices collected yet" : undefined}
      />
      {t.devices.by_state ? (
        <ClassicDonut
          title="Devices by last sign-in" className={QUARTER} valueLabel="Devices"
          data={t.devices.by_state.map((d) => ({ name: STATE_LABEL[d.name] ?? d.name, value: d.value }))}
        />
      ) : (
        <NotAvailable
          title="Devices by last sign-in" className={QUARTER} missing="Sign-in age of devices"
          why="Device detail is for administrators."
        />
      )}
      <Pair collected={t.sharepoint.lists_collected} title="SharePoint lists" missing="Lists and their item counts" why="The SharePoint lists collector has not run.">
        <KpiCard label="SharePoint lists" value={num(t.sharepoint.lists)} className={QUARTER} hint="Hidden and system lists excluded" />
        <ClassicDonut title="Items by list template" className={QUARTER} valueLabel="Items" data={t.sharepoint.items_by_template} />
      </Pair>
      <Pair collected={t.power_bi.collected} title="Power BI" missing="Power BI items" why="The Power BI scanner has not run.">
        <KpiCard
          label="Power BI items" value={num(t.power_bi.items)} className={QUARTER}
          hint={`${num(t.power_bi.workspaces)} workspaces`}
        />
        <ClassicDonut title="Power BI by type" className={QUARTER} valueLabel="Items" data={t.power_bi.by_type} />
      </Pair>
      {lic.data ? (
        <>
          <KpiCard
            label="Licence products" value={num(skus.length)} className={QUARTER}
            hint={`${num(lic.data.totals.assigned)} of ${num(lic.data.totals.enabled)} seats assigned`}
            drill={{ slug: "licences", label: "Licences" }}
          />
          <ClassicDonut
            title="Licence health" className={QUARTER} valueLabel="Products"
            data={[...health].map(([name, value]) => ({ name: name.charAt(0).toUpperCase() + name.slice(1), value }))}
          />
        </>
      ) : (
        <NotAvailable
          title="Licences" className="col-span-12 md:col-span-6" missing="Licence products and health"
          why={lic.error ?? "Loading the licences."}
        />
      )}
      <Pair collected={t.groups.collected} title="Groups" missing="Groups" why="The Entra ID groups collector has not run.">
        <KpiCard
          label="Groups" value={num(t.groups.total)} className={QUARTER}
          hint={`${num(t.groups.m365)} Microsoft 365 groups`}
          drill={{ slug: "groups-overview", label: "Groups overview" }}
        />
        <ClassicDonut
          title="Groups by type" className={QUARTER} valueLabel="Groups"
          data={t.groups.by_type.map((g) => ({ name: GROUP_LABEL[g.group_type] ?? g.group_type, value: g.count }))}
        />
        <KpiCard
          label="Teams" value={num(t.groups.teams)} className={QUARTER}
          hint={`${num(t.groups.engage)} Viva Engage communities`}
          drill={{ slug: "teams-overview", label: "Teams overview" }}
        />
      </Pair>
      <Pair collected={t.bookings.collected} title="Bookings" missing="Bookings calendars" why="The Bookings collector has not run.">
        <KpiCard label="Bookings calendars" value={num(t.bookings.calendars)} className={QUARTER} hint={`${num(t.bookings.published)} published`} />
        <ClassicDonut
          title="Bookings calendars" className={QUARTER} valueLabel="Calendars"
          data={[
            { name: "Published", value: t.bookings.published },
            { name: "Not published", value: t.bookings.calendars - t.bookings.published },
          ]}
        />
      </Pair>
    </ClassicPage>
  );
}
