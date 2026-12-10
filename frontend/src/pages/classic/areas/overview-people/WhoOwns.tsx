import type { Column } from "../../../../components/DataTable";
import ClassicPage from "../../components/ClassicPage";
import ClassicTable from "../../components/ClassicTable";
import DrillLink from "../../components/DrillLink";
import NotAvailable from "../../components/NotAvailable";
import { useSlicer } from "../../components/useSlicer";
import { BASE, useApi } from "./lib";

interface Owned {
  kind: string;
  collected: boolean;
  items: { id: string; name: string; detail: string | null; owners: { id: string | null; name: string | null; detail: string | null }[] }[];
}

type Owner = Owned["items"][number]["owners"][number];

/** One panel: pick an object, see who owns it. The pick is in the URL as ?<param>=. */
function Panel({ kind, param, title, noun, detailHeader, missing, why, ownerLabel = "Owner", ownersTitle = "Owners of" }: {
  kind: string; param: string; title: string; noun: string; detailHeader?: string; missing: string; why: string;
  ownerLabel?: string; ownersTitle?: string;
}) {
  const { data, loading, error } = useApi<Owned>(`${BASE}/owners/${kind}`);
  const [picked, setPicked] = useSlicer(param);
  const className = "col-span-12 md:col-span-6 xl:col-span-4";
  if (loading || error || !data) {
    return <section className={`card p-5 ${className}`}><h2 className="font-semibold">{title}</h2><p className="muted mt-2 text-sm">{error ?? "Loading…"}</p></section>;
  }
  if (!data.collected) return <NotAvailable title={title} className={className} missing={missing} why={why} />;

  const current = data.items.find((i) => i.id === picked[0]) ?? null;
  const columns: Column<Owner>[] = [
    {
      key: "name", header: ownerLabel, accessor: (o) => o.name,
      render: (o) => (o.id ? <DrillLink slug="user-details" params={{ user: o.id }} carry={false}>{o.name ?? o.id}</DrillLink> : <>{o.name ?? "—"}</>),
    },
    ...(detailHeader ? [{ key: "detail", header: detailHeader, filter: "select" as const, accessor: (o: Owner) => o.detail }] : []),
  ];
  return (
    <div className={`space-y-3 ${className}`}>
      <label className="card block p-4 text-sm">
        <span className="mb-1 block font-medium">{title}</span>
        <select className="input w-full" value={current?.id ?? ""} onChange={(e) => setPicked(e.target.value ? [e.target.value] : [])}>
          <option value="">Choose {noun}</option>
          {data.items.map((i) => (
            <option key={i.id} value={i.id}>{i.name}{i.owners.length === 0 ? " (no owner)" : ""}</option>
          ))}
        </select>
        {data.items.length === 0 && <span className="muted mt-2 block text-xs">None have been collected.</span>}
      </label>
      {current && (
        <ClassicTable
          title={`${ownersTitle} ${current.name}`} subtitle={current.detail ?? undefined} columns={columns} rows={current.owners.filter((o) => o.name || o.id)}
          getRowKey={(o, i) => `${o.id}-${i}`} className="" maxBodyHeight="14rem" emptyMessage="Nobody is recorded as an owner."
        />
      )}
    </div>
  );
}

export default function WhoOwns() {
  return (
    <ClassicPage title="Who owns" subtitle="Pick a group, app, flow, model or calendar to see who owns it.">
      {/* Teams records no owner for an app: the people who installed each app that is not built in stand in. */}
      <Panel
        kind="teams_app" param="teamsapp" title="Teams app" noun="an app" detailHeader="Type" ownerLabel="Installed by"
        ownersTitle="Installed by people:" missing="Who has installed each Teams app"
        why="The Teams apps per person collector (teams.user_apps) has not run. Teams records who published an app, not who owns it, so X-Ray lists who installed each app that is not built in."
      />
      <Panel kind="group" param="group" title="Group" noun="a group" detailHeader="Owner type" missing="Groups and owners" why="The Entra ID groups collector has not run." />
      <Panel kind="power_app" param="app" title="Power App" noun="an app" detailHeader="Environment" missing="Power Apps and owners" why="The Power Platform collectors have not run." />
      <Panel kind="flow" param="flow" title="Power Automate flow" noun="a flow" detailHeader="Environment" missing="Flows and owners" why="The Power Platform collectors have not run." />
      <Panel kind="power_bi_app" param="pbiapp" title="Power BI app" noun="an app" detailHeader="Workspace" missing="Power BI apps and owners" why="The Power BI scanner has not run." />
      <Panel kind="power_bi_model" param="pbimodel" title="Power BI semantic model" noun="a model" detailHeader="Workspace" missing="Power BI models and owners" why="The Power BI scanner has not run." />
      <Panel kind="bookings" param="booking" title="Bookings calendar" noun="a calendar" detailHeader="Role" missing="Bookings calendars and staff" why="The Bookings collector has not run." />
    </ClassicPage>
  );
}
