import { useMemo } from "react";
import { Link } from "react-router-dom";
import { api } from "../../../../api/client";
import type { Column } from "../../../../components/DataTable";
import ClassicDonut from "../../components/ClassicDonut";
import ClassicPage from "../../components/ClassicPage";
import ClassicTable from "../../components/ClassicTable";
import KpiCard from "../../components/KpiCard";
import NotAvailable from "../../components/NotAvailable";
import Slicer, { distinctOptions } from "../../components/Slicer";
import { applySlicers, useSlicers } from "../../components/useSlicer";
import {
  AppPermissionsPanel,
  OwnersPanel,
  PUBLISHER_KINDS,
  PageError,
  SelectButton,
  TruncatedNote,
  daysBetween,
  fetchAll,
  fmtDate,
  useLoad,
  useSelectedApp,
  type ServicePrincipalRow,
} from "./shared";

interface RiskSummary {
  total: number;
  scope_risk: { name: string; count: number }[];
  write_risk: { name: string; count: number }[];
}

const SCOPE_YES = "Tenant-wide access";
const SCOPE_NO = "No tenant-wide access";
const WRITE_YES = "Can write";
const WRITE_NO = "Read only";
const MATCH_YES = "Has an app registration";
const MATCH_NO = "No app registration in this tenant";

interface Row extends ServicePrincipalRow {
  name: string;
  scope: string;
  write: string;
  match: string;
  daysSince: number | null;
}

export default function ServicePrincipals() {
  const slicers = useSlicers();
  const [selected] = useSelectedApp();
  const { data, error } = useLoad(() => fetchAll<ServicePrincipalRow>("/admin/apps/service-principals"), "sps");

  const kind = slicers.type?.length === 1 ? slicers.type[0] : null;
  const risk = useLoad(
    () => api<RiskSummary>(`/api/classic/apps-access/service-principals/risk${kind ? `?publisher=${kind}` : ""}`),
    `risk:${kind ?? ""}`,
  );

  const all = useMemo<Row[]>(() => {
    const now = Date.now();
    return (data?.items ?? []).map((s) => {
      const d = daysBetween(s.last_sign_in_date_time, now);
      return {
        ...s,
        name: s.display_name || s.app_id,
        scope: s.has_all_scope ? SCOPE_YES : SCOPE_NO,
        write: s.has_write_scope ? WRITE_YES : WRITE_NO,
        match: s.has_registration ? MATCH_YES : MATCH_NO,
        daysSince: d === null ? null : -d,
      };
    });
  }, [data]);

  const rows = useMemo(
    () =>
      applySlicers(all, slicers, {
        name: (r) => r.name,
        publisher: (r) => r.publisher,
        type: (r) => r.publisher_kind,
        match: (r) => r.match,
        scope: (r) => r.scope,
        write: (r) => r.write,
      }),
    [all, slicers],
  );
  const chosen = all.find((r) => r.app_id === selected) ?? null;

  const columns: Column<Row>[] = useMemo(
    () => [
      { key: "name", header: "Title", accessor: (r) => r.name },
      { key: "publisher", header: "Publisher", filter: "select", accessor: (r) => r.publisher },
      { key: "scope", header: "Scope risk", filter: "select", accessor: (r) => r.scope },
      { key: "write", header: "Write risk", filter: "select", accessor: (r) => r.write },
      { key: "created", header: "Created", type: "date", accessor: (r) => r.created_date_time, render: (r) => fmtDate(r.created_date_time) },
      { key: "last", header: "Last sign-in", type: "date", accessor: (r) => r.last_sign_in_date_time, render: (r) => fmtDate(r.last_sign_in_date_time) },
      {
        key: "since",
        header: "Days since login",
        type: "number",
        align: "right",
        accessor: (r) => r.daysSince,
        render: (r) => (r.daysSince === null ? "—" : r.daysSince.toLocaleString()),
      },
      {
        key: "link",
        header: "Link",
        sortable: false,
        render: (r) => (
          <Link to={`/apps/${r.app_id}`} className="font-medium text-brand-600 hover:underline dark:text-brand-400">
            App 360
          </Link>
        ),
      },
      { key: "show", header: "Detail", sortable: false, render: (r) => <SelectButton id={r.app_id} name={r.name} /> },
    ],
    [],
  );

  if (error) return <PageError error={error} />;
  if (!data) return <p className="muted text-sm">Loading…</p>;

  return (
    <ClassicPage
      title="Entra ID service principals"
      subtitle="Who holds access in the tenant. Risk counts the permissions actually granted (application permissions assigned and delegated consents), not the ones an app merely publishes."
      slicers={
        <>
          <Slicer param="name" label="Title" options={distinctOptions(all, (r) => r.name)} />
          <Slicer param="publisher" label="Publisher name" options={distinctOptions(all, (r) => r.publisher)} />
          <Slicer param="type" label="Publisher type" options={PUBLISHER_KINDS} />
          <Slicer param="match" label="App registration match" options={[MATCH_YES, MATCH_NO]} />
          <Slicer param="scope" label="Scope risk" options={[SCOPE_YES, SCOPE_NO]} />
          <Slicer param="write" label="Write risk" options={[WRITE_YES, WRITE_NO]} />
        </>
      }
    >
      <KpiCard
        label="Total"
        value={rows.length.toLocaleString()}
        hint={`service principals shown, of ${data.total.toLocaleString()}`}
        className="col-span-12 sm:col-span-6 xl:col-span-2"
      />
      {risk.data ? (
        <>
          <ClassicDonut
            title="Scope risk"
            subtitle={kind ? "For the chosen publisher type" : "All service principals"}
            info="Tenant-wide access: granted an application permission, or an all-users delegated consent, that reaches every object (a .All permission)."
            data={risk.data.scope_risk.map((d) => ({ name: d.name, value: d.count }))}
            slicer="scope"
            valueLabel="Service principals"
            className="col-span-12 md:col-span-5 xl:col-span-5"
          />
          <ClassicDonut
            title="Write risk"
            subtitle={kind ? "For the chosen publisher type" : "All service principals"}
            info="Can write: granted a permission that can create, change or delete data."
            data={risk.data.write_risk.map((d) => ({ name: d.name, value: d.count }))}
            slicer="write"
            valueLabel="Service principals"
            className="col-span-12 md:col-span-7 xl:col-span-5"
          />
        </>
      ) : (
        <NotAvailable
          title="Scope and write risk"
          missing="The risk split"
          why={risk.error ?? "Loading…"}
          className="col-span-12 md:col-span-10"
        />
      )}
      <TruncatedNote shown={data.items.length} total={data.total} />
      <ClassicTable
        title="Service principals"
        subtitle={chosen ? `Detail for ${chosen.name}` : "Choose “Show” to see what an app has been granted and who owns it"}
        columns={columns}
        rows={rows}
        getRowKey={(r) => r.id}
      />
      <AppPermissionsPanel appId={selected} mode="granted" title="App permissions (granted)" />
      <OwnersPanel owners={chosen?.owners ?? []} selected={selected} />
    </ClassicPage>
  );
}
