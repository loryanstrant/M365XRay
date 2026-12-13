import { useMemo } from "react";
import { api } from "../../../../api/client";
import { APP_KIND, type TeamsAppRow } from "../../../../api/teamsApps";
import { SCOPE_NOTE, useTeamsAppScope } from "../../../../components/TeamsAppScope";
import type { Column } from "../../../../components/DataTable";
import ClassicPage from "../../components/ClassicPage";
import ClassicTable from "../../components/ClassicTable";
import KpiCard from "../../components/KpiCard";
import NotAvailable from "../../components/NotAvailable";
import Slicer from "../../components/Slicer";
import { applySlicers, useSlicers } from "../../components/useSlicer";
import {
  AppPermissionsPanel,
  Hint,
  PageError,
  SelectButton,
  TruncatedNote,
  fetchAll,
  fmtDate,
  useLoad,
  useSelectedApp,
  type AppDetail,
} from "./shared";

const PUBLISHER_LABEL: Record<string, string> = {
  store: "Microsoft store",
  organization: "Your organisation",
  sideloaded: "Sideloaded",
  unknown: "Unknown",
};
const YES = "Yes";
const NO = "No";

interface Row extends TeamsAppRow {
  name: string;
  type: string;
  spnMatch: string;
  hasRsc: string;
}

export default function AppsAndPermissions() {
  const slicers = useSlicers();
  const [selected] = useSelectedApp();
  const { scope, control } = useTeamsAppScope();
  const path = `/inventory/teams-apps?scope=${scope}`;
  const { data, error } = useLoad(() => fetchAll<TeamsAppRow>(path, Infinity), path);

  const all = useMemo<Row[]>(
    () =>
      (data?.items ?? []).map((a) => ({
        ...a,
        name: a.display_name || a.id,
        type: PUBLISHER_LABEL[a.publisher] ?? a.publisher,
        spnMatch: a.entra_app_id ? YES : NO,
        hasRsc: (a.requested_rsc_count ?? 0) > 0 || a.granted_teams > 0 ? YES : NO,
      })),
    [data],
  );
  const rows = useMemo(
    () => applySlicers(all, slicers, { type: (r) => r.type, spn: (r) => r.spnMatch, perm: (r) => r.hasRsc }),
    [all, slicers],
  );
  const chosen = all.find((r) => r.id === selected) ?? null;
  const entraId = chosen?.entra_app_id ?? null;
  const entra = useLoad(() => api<AppDetail>(`/admin/apps/${entraId}`), entraId);

  const columns: Column<Row>[] = useMemo(
    () => [
      { key: "name", header: "Display name", accessor: (r) => r.name },
      { key: "kind", header: "Classification", filter: "select", accessor: (r) => APP_KIND[r.kind] },
      { key: "type", header: "Distribution", filter: "select", accessor: (r) => r.type },
      { key: "spn", header: "Service principal match", filter: "select", accessor: (r) => r.spnMatch },
      { key: "perm", header: "Permissions", filter: "select", accessor: (r) => r.hasRsc },
      { key: "installs", header: "Installs", type: "number", align: "right", accessor: (r) => r.install_count },
      { key: "asked", header: "Permissions asked for", type: "number", align: "right", accessor: (r) => r.requested_rsc_count },
      { key: "granted", header: "Teams with consent", type: "number", align: "right", accessor: (r) => r.granted_teams },
      { key: "show", header: "Detail", sortable: false, render: (r) => <SelectButton id={r.id} name={r.name} /> },
    ],
    [],
  );

  const detailRows = useMemo(() => {
    const sp = entra.data?.service_principal;
    return sp
      ? [{
          id: "sp",
          scope: sp.has_all_scope ? "Tenant-wide access" : "No tenant-wide access",
          write: sp.has_write_scope ? "Can write" : "Read only",
          created: sp.created_date_time,
          publisher: sp.publisher,
        }]
      : [];
  }, [entra.data]);
  const detailColumns: Column<(typeof detailRows)[number]>[] = [
    { key: "publisher", header: "Publisher", accessor: (r) => r.publisher },
    { key: "scope", header: "Scope risk", accessor: (r) => r.scope },
    { key: "write", header: "Write risk", accessor: (r) => r.write },
    { key: "created", header: "Created", type: "date", accessor: (r) => r.created, render: (r) => fmtDate(r.created) },
  ];

  const rscRows = useMemo(() => {
    const permissions = new Map((chosen?.granted_rsc ?? []).map((g) => [`${g.name}|${g.type}`, g]));
    for (const p of chosen?.requested_rsc ?? []) {
      const key = `${p.name}|${p.type}`;
      if (!permissions.has(key)) permissions.set(key, { ...p, teams: 0 });
    }
    return [...permissions.values()].map((p) => ({
      name: p.name || "Unnamed",
      type: p.type || "",
      write: p.is_write ? "Can write" : "Standard",
      teams: p.teams,
    }));
  }, [chosen]);
  const rscColumns: Column<(typeof rscRows)[number]>[] = [
    { key: "name", header: "Team permission", accessor: (r) => r.name },
    { key: "type", header: "Type", filter: "select", accessor: (r) => r.type },
    { key: "write", header: "Risk", filter: "select", accessor: (r) => r.write },
    { key: "teams", header: "Teams with consent", type: "number", align: "right", accessor: (r) => r.teams },
  ];

  if (error) return <PageError error={error} />;
  if (!data) return <p className="muted text-sm">Loading…</p>;

  return (
    <ClassicPage
      title="Apps and permissions"
      subtitle={`${SCOPE_NOTE} Select all entries to inspect features and their permissions.`}
      slicers={
        <>
          {control}
          <Slicer param="type" label="Distribution" options={Object.values(PUBLISHER_LABEL)} />
          <Slicer param="spn" label="Service principal match" options={[YES, NO]} />
          <Slicer param="perm" label="Permissions" options={[YES, NO]} />
        </>
      }
    >
      <KpiCard label="Teams entries" value={rows.length.toLocaleString()} hint={`of ${all.length.toLocaleString()} in scope`} />
      <KpiCard
        label="Installed in at least one team"
        value={rows.filter((r) => (r.install_count ?? 0) > 0).length.toLocaleString()}
        hint="Install counts come from the weekly Teams installed apps run"
      />
      <KpiCard
        label="Apps with team permissions"
        value={rows.filter((r) => r.hasRsc === YES).length.toLocaleString()}
        hint="Asking for or holding resource-specific consent"
      />
      <NotAvailable
        title="Filter by Microsoft 365 group"
        missing="Which apps are installed in a chosen group's team"
        why="Store apps are only counted per app, not stored per team, so the catalogue cannot be narrowed to one team."
        className="col-span-12 sm:col-span-6 xl:col-span-3"
      />
      <TruncatedNote shown={data.items.length} total={data.total} />
      <ClassicTable
        title="Apps in the catalogue and in teams"
        subtitle={chosen ? `Detail for ${chosen.name}` : "Choose “Show” to see the Entra ID app and its permissions"}
        columns={columns}
        rows={rows}
        getRowKey={(r) => r.id}
        className="col-span-12 xl:col-span-7"
      />
      <div className="col-span-12 space-y-4 xl:col-span-5">
        {!chosen ? (
          <Hint title="Entra ID app details">Choose “Show” on an app to see its Entra ID details and permissions.</Hint>
        ) : !entraId ? (
          <NotAvailable
            title="Entra ID app details"
            missing="An Entra ID app for this Teams app"
            why="The Teams app carries no Entra client ID that matches an app registration or service principal in this tenant."
            className="col-span-12"
          />
        ) : (
          <ClassicTable
            title="Entra ID app details"
            subtitle={chosen.name}
            columns={detailColumns}
            rows={detailRows}
            getRowKey={(r) => r.id}
            emptyMessage={entra.error ?? "This app has a registration but no service principal here."}
            className="col-span-12"
          />
        )}
        {chosen && (
          <ClassicTable
            title="Team permissions (resource-specific consent)"
            columns={rscColumns}
            rows={rscRows}
            getRowKey={(r) => `${r.name}|${r.type}`}
            emptyMessage={chosen.requested_rsc_count ? "Requested permission names unavailable." : "No named permissions recorded."}
            className="col-span-12"
          />
        )}
      </div>
      {entraId && <AppPermissionsPanel appId={entraId} mode="granted" title="Entra ID app permissions (granted)" />}
    </ClassicPage>
  );
}
