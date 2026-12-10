import ClassicColumn from "../../components/ClassicColumn";
import ClassicDonut from "../../components/ClassicDonut";
import ClassicPage from "../../components/ClassicPage";
import KpiCard from "../../components/KpiCard";
import NotAvailable from "../../components/NotAvailable";
import { BASE, num, PageState, useApi } from "./lib";

interface Buckets {
  total: number;
  no_owner: number;
  one_owner: number;
  two_or_more_owners: number;
  no_members: number;
  one_member: number;
  two_or_more_members: number;
  with_guests: number;
}

interface Entra {
  collected: boolean;
  groups: Buckets;
  m365_groups: Buckets;
  m365_kinds: { name: string; value: number }[];
  apps: {
    total: number; all_access: number; write_access: number; no_owner: number;
    sign_in_available: boolean; unused_90_days: number | null; by_sign_in_age: { name: string; value: number }[];
  } | null;
}

const owners = (b: Buckets) => [
  { name: "No owner", value: b.no_owner },
  { name: "One owner", value: b.one_owner },
  { name: "Two or more owners", value: b.two_or_more_owners },
];
const members = (b: Buckets) => [
  { name: "No members", value: b.no_members },
  { name: "One member", value: b.one_member },
  { name: "Two or more members", value: b.two_or_more_members },
];

const QUARTER = "col-span-12 sm:col-span-6 xl:col-span-3";

export default function EntraOverview() {
  const { data, loading, error } = useApi<Entra>(`${BASE}/entra`);
  if (!data) return <PageState loading={loading} error={error} />;
  const apps = data.apps;

  return (
    <ClassicPage
      title="Entra ID overview"
      subtitle="Who owns and fills your groups, and which app registrations carry the most risk."
    >
      {apps ? (
        <>
          <KpiCard
            label="Apps requesting full access" value={num(apps.all_access)} className={QUARTER}
            hint="App registrations that request an All permission"
            info="Counts app registrations whose requested permissions include one that grants access to everything of its kind (an All scope)."
          />
          <KpiCard
            label="Apps requesting write access" value={num(apps.write_access)} className={QUARTER}
            hint="App registrations that request a write permission"
          />
          <KpiCard label="Apps with no owner" value={num(apps.no_owner)} className={QUARTER} hint={`Of ${num(apps.total)} app registrations`} />
          {apps.sign_in_available ? (
            <KpiCard
              label="Apps unused for 90 days" value={num(apps.unused_90_days)} className={QUARTER}
              hint="No sign-in in 90 days, or never"
            />
          ) : (
            <NotAvailable
              title="Apps unused for 90 days" className={QUARTER} missing="App sign-in activity"
              why="Needs Entra ID P1 or P2 and the AuditLog.Read.All permission."
            />
          )}
        </>
      ) : (
        <NotAvailable
          title="App registration risk" className="col-span-12" missing="App permissions, owners and sign-ins"
          why="App registration data is for administrators."
        />
      )}
      {apps && apps.sign_in_available && (
        <ClassicColumn
          title="App registrations by last sign-in" className="col-span-12 md:col-span-6" valueLabel="Apps"
          data={apps.by_sign_in_age}
        />
      )}

      {data.collected ? (
        <>
          <KpiCard label="Groups in Entra ID" value={num(data.groups.total)} className={QUARTER} />
          <KpiCard label="Groups with guests" value={num(data.groups.with_guests)} className={QUARTER} />
          <KpiCard label="Microsoft 365 groups" value={num(data.m365_groups.total)} className={QUARTER} />
          <ClassicDonut
            title="Microsoft 365 groups by kind" className={QUARTER} valueLabel="Groups"
            data={data.m365_kinds}
          />
          <ClassicDonut title="Group owners" subtitle="All groups" className="col-span-12 md:col-span-6" valueLabel="Groups" data={owners(data.groups)} />
          <ClassicDonut
            title="Group members" subtitle="All groups" className="col-span-12 md:col-span-6" valueLabel="Groups"
            data={members(data.groups)}
          />
          <ClassicDonut
            title="Microsoft 365 group owners" className="col-span-12 md:col-span-6" valueLabel="Groups"
            data={owners(data.m365_groups)}
          />
          <ClassicDonut
            title="Microsoft 365 group members" className="col-span-12 md:col-span-6" valueLabel="Groups"
            data={members(data.m365_groups)}
          />
        </>
      ) : (
        <NotAvailable title="Groups" className="col-span-12" missing="Groups, owners and members" why="The Entra ID groups collector has not run." />
      )}
    </ClassicPage>
  );
}
