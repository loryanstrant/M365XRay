import { useEffect, useMemo, useState, type ReactNode } from "react";
import { Link, useParams } from "react-router-dom";
import AskAboutButton from "../components/AskAboutButton";
import { api, ApiError } from "../api/client";
import type { App360, AppCredential, AppGrant, AppPermission, Owner } from "../api/apps";
import { CredentialMark, DateCell, Mark, OwnerLink, PUBLISHER_WORDS, RiskFlags, RiskMark } from "../components/AppBits";
import ChartCard from "../components/ChartCard";
import DataTable, { type Column } from "../components/DataTable";
import EmptyState from "../components/EmptyState";
import KpiCard from "../components/KpiCard";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { fmtDateTime } from "../lib/format";

// App 360 (issue #27): the app registration and its service principal together, joined on
// the client ID. Admin only; API: /admin/apps/{app_id}. Every list here is a DataTable, so
// it sorts (alphabetical by default) and filters.

function Detail({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs font-medium uppercase tracking-wide text-slate-500 dark:text-slate-400">{label}</dt>
      <dd className="mt-1 break-words text-sm text-slate-900 dark:text-slate-100">{children}</dd>
    </div>
  );
}

const KIND_WORDS = { Role: "Application", Scope: "Delegated" } as const;

function ownerRows(o: App360["owners"]): (Owner & { from: string })[] {
  return [
    ...o.registration.map((x) => ({ ...x, from: "App registration" })),
    ...o.service_principal.map((x) => ({ ...x, from: "Service principal" })),
  ];
}

export default function AppPage() {
  const { id = "" } = useParams();
  const { demoLoaded } = useDemoStatus();
  const [data, setData] = useState<App360 | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [missing, setMissing] = useState(false);

  useEffect(() => {
    let live = true;
    setData(null);
    setMissing(false);
    api<App360>(`/admin/apps/${encodeURIComponent(id)}`)
      .then((d) => live && setData(d))
      .catch((e) => {
        if (!live) return;
        if (e instanceof ApiError && e.status === 404) setMissing(true);
        else setError(e instanceof Error ? e.message : "Couldn't load this app");
      });
    return () => {
      live = false;
    };
  }, [id, demoLoaded]);

  const credentialColumns: Column<AppCredential>[] = useMemo(
    () => [
      { key: "name", header: "Name", accessor: (c) => c.display_name ?? c.key_id, render: (c) => <span className="font-medium">{c.display_name || "—"}</span> },
      { key: "kind", header: "Type", filter: "select", accessor: (c) => (c.kind === "secret" ? "Client secret" : "Certificate") },
      { key: "start", header: "Starts", type: "date", accessor: (c) => c.start_date_time, render: (c) => <DateCell value={c.start_date_time} /> },
      { key: "end", header: "Expires", type: "date", accessor: (c) => c.end_date_time, render: (c) => <DateCell value={c.end_date_time} /> },
      {
        key: "state",
        header: "State",
        filter: "select",
        accessor: (c) => ({ valid: "Valid", expiring: "Expiring soon", expired: "Expired" })[c.state],
        render: (c) => <CredentialMark state={c.state} />,
      },
      { key: "used", header: "Last used", type: "date", accessor: (c) => c.last_sign_in_date_time, render: (c) => <DateCell value={c.last_sign_in_date_time} empty="No sign-in recorded" /> },
    ],
    [],
  );

  const ownerColumns: Column<Owner & { from: string }>[] = useMemo(
    () => [
      { key: "name", header: "Owner", accessor: (o) => o.display_name ?? o.user_principal_name ?? o.id, render: (o) => <OwnerLink o={o} /> },
      { key: "upn", header: "User principal name", accessor: (o) => o.user_principal_name },
      { key: "type", header: "Type", filter: "select", accessor: (o) => (o.type === "user" ? "Person" : "Service principal") },
      { key: "from", header: "Owns", filter: "select", accessor: (o) => o.from },
    ],
    [],
  );

  const permissionColumns: Column<AppPermission>[] = useMemo(
    () => [
      {
        key: "permission",
        header: "Permission",
        accessor: (p) => p.name ?? p.permission_id ?? "",
        render: (p) =>
          p.name ? (
            <span className="font-mono text-xs">{p.name}</span>
          ) : (
            <span className="font-mono text-xs text-slate-500 dark:text-slate-400" title="No name found in the catalogue: showing the permission ID">
              {p.permission_id ?? "—"}
            </span>
          ),
      },
      { key: "resource", header: "API", filter: "select", accessor: (p) => p.resource ?? p.resource_app_id },
      { key: "kind", header: "Type", filter: "select", accessor: (p) => KIND_WORDS[p.kind] },
      {
        key: "requested",
        header: "Asked for",
        filter: "select",
        accessor: (p) => (p.requested ? "Yes" : "No"),
        render: (p) => <Mark mark={p.requested ? "●" : "○"} word={p.requested ? "Yes" : "No"} tone="text-slate-700 dark:text-slate-300" />,
      },
      {
        key: "granted",
        header: "Granted",
        filter: "select",
        accessor: (p) => (p.granted ? "Yes" : "No"),
        render: (p) => (
          <Mark
            mark={p.granted ? "●" : "○"}
            word={p.granted ? "Yes" : "No"}
            tone={p.granted ? "text-emerald-700 dark:text-emerald-400" : p.requested ? "text-amber-700 dark:text-amber-400" : "text-slate-500"}
          />
        ),
      },
      {
        key: "risk",
        header: "Risk",
        filter: "select",
        accessor: (p) => (p.is_all && p.is_write ? "All and write" : p.is_all ? "Covers all (.All)" : p.is_write ? "Can write" : "None"),
        render: (p) => <RiskFlags all={p.is_all} write={p.is_write} />,
      },
    ],
    [],
  );

  const grantColumns: Column<AppGrant>[] = useMemo(
    () => [
      { key: "resource", header: "API", filter: "select", accessor: (g) => g.resource ?? g.resource_id },
      {
        key: "consent",
        header: "Consent",
        filter: "select",
        accessor: (g) => (g.consent_type === "AllPrincipals" ? "Everyone (admin consent)" : "One person"),
      },
      {
        key: "principal",
        header: "Person",
        accessor: (g) => g.principal,
        render: (g) =>
          g.principal_linkable && g.principal_id ? (
            <Link to={`/users/${g.principal_id}`} className="text-brand-700 hover:underline dark:text-brand-300">
              {g.principal}
            </Link>
          ) : (
            (g.principal ?? <span className="text-slate-400 dark:text-slate-500">All users</span>)
          ),
      },
      { key: "scopes", header: "Permissions", fill: true, accessor: (g) => g.scopes.join(" "), render: (g) => <span className="font-mono text-xs">{g.scopes.join(", ")}</span> },
      { key: "risk", header: "Risk", render: (g) => <RiskFlags all={g.is_all} write={g.is_write} /> },
    ],
    [],
  );

  if (missing) {
    return (
      <div className="mx-auto max-w-[1600px] space-y-4">
        <Link to="/apps" className="text-sm font-medium text-brand-700 hover:underline dark:text-brand-400">
          ‹ App registrations
        </Link>
        <EmptyState title="App not found">
          No app registration or service principal has this client ID. It may have been deleted since the last run.
        </EmptyState>
      </div>
    );
  }
  if (error) return <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{error}</div>;
  if (!data) return <div className="text-slate-500 dark:text-slate-400">Loading…</div>;

  const reg = data.registration;
  const sp = data.service_principal;
  const asked = data.permissions.filter((p) => p.requested);
  const missingGrants = asked.filter((p) => !p.granted).length;
  const extra = data.permissions.filter((p) => p.granted && !p.requested).length;
  const owners = ownerRows(data.owners);
  const signIn = data.sign_in;

  return (
    <div className="mx-auto max-w-[1600px] space-y-6">
      <div className="space-y-2">
        <div className="flex gap-4 text-sm font-medium">
          <Link to="/apps" className="text-brand-700 hover:underline dark:text-brand-400">‹ App registrations</Link>
          <Link to="/service-principals" className="text-brand-700 hover:underline dark:text-brand-400">‹ Service principals</Link>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-2xl font-bold">{data.display_name || data.app_id}</h1>
          <AskAboutButton type="app" id={id} />
          <RiskMark risk={data.risk} />
          {sp?.publisher_kind === "microsoft" && <Mark mark="◆" word="Microsoft first party" tone="text-brand-700 dark:text-brand-300" />}
          {data.demo && <span className="text-xs text-slate-500 dark:text-slate-400">◐ Demo data</span>}
        </div>
        <div className="flex flex-wrap gap-4 text-sm">
          {data.portal.registration && (
            <a className="font-medium text-brand-700 hover:underline dark:text-brand-300" href={data.portal.registration} target="_blank" rel="noreferrer">
              Open the registration in Entra ↗
            </a>
          )}
          {data.portal.enterprise_app && (
            <a className="font-medium text-brand-700 hover:underline dark:text-brand-300" href={data.portal.enterprise_app} target="_blank" rel="noreferrer">
              Open the enterprise app in Entra ↗
            </a>
          )}
        </div>
      </div>

      {!reg && (
        <EmptyState title="No app registration in this tenant">
          This app is registered in another organisation (or by Microsoft); only its service principal is here, so credentials and requested permissions aren&apos;t available.
        </EmptyState>
      )}
      {!sp && (
        <EmptyState title="No service principal in this tenant">
          The app is registered here but nothing has used it yet, so no service principal exists and no permissions have been granted.
        </EmptyState>
      )}

      <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-5">
        <KpiCard
          label="Credentials"
          value={reg ? (reg.password_credential_count + reg.key_credential_count).toLocaleString() : "—"}
          hint={reg ? (reg.credential_state === "none" ? "None" : reg.credential_state === "valid" ? "Newest is valid" : reg.credential_state === "expiring" ? "Newest is expiring soon" : "Newest has expired") : "No registration"}
          info="Client secrets and certificates on the app registration."
        />
        <KpiCard label="Owners" value={owners.length.toLocaleString()} hint={owners.length === 0 ? "Nobody responsible" : `${data.owners.registration.length} registration, ${data.owners.service_principal.length} enterprise app`} />
        <KpiCard
          label="Asked for, not granted"
          value={missingGrants.toLocaleString()}
          hint={`${asked.length} permissions asked for`}
          info="Permissions the registration asks for that no application permission assignment or tenant-wide delegated grant covers. Delegated permissions can also be consented per person, which isn't shown here."
        />
        <KpiCard label="Granted, not asked for" value={extra.toLocaleString()} hint="Beyond the registration" info="Permissions the service principal holds that the registration doesn't list: granted through another route, or no longer needed." />
        <KpiCard
          label="Last sign-in"
          value={signIn.last ? new Date(signIn.last).toLocaleDateString() : "—"}
          hint={signIn.available ? (signIn.last ? "Any kind of sign-in" : "No sign-in recorded") : "Not available"}
          info="From Microsoft's service principal sign-in report: when this app, as client or resource, last signed in."
        />
      </div>

      <ChartCard title="About this app" size="section">
        <dl className="grid grid-cols-1 gap-x-6 gap-y-4 sm:grid-cols-2 lg:grid-cols-4">
          <Detail label="Client (application) ID"><span className="font-mono text-xs">{data.app_id}</span></Detail>
          {reg && <Detail label="Registration object ID"><span className="font-mono text-xs">{reg.id}</span></Detail>}
          {sp && <Detail label="Service principal object ID"><span className="font-mono text-xs">{sp.id}</span></Detail>}
          {sp && <Detail label="Type">{sp.service_principal_type ?? "—"}</Detail>}
          {sp && <Detail label="Publisher">{sp.publisher ?? "Unverified"} · {PUBLISHER_WORDS[sp.publisher_kind]}</Detail>}
          {reg && <Detail label="Publisher domain">{reg.publisher_domain ?? "—"}</Detail>}
          {reg && <Detail label="Sign-in audience">{reg.sign_in_audience ?? "—"}</Detail>}
          {(reg ?? sp) && <Detail label="Created"><DateCell value={(reg ?? sp)!.created_date_time} /></Detail>}
          {sp && <Detail label="Enabled for sign-in">{sp.account_enabled === null ? "—" : sp.account_enabled ? "Yes" : "No"}</Detail>}
          {sp && <Detail label="Assignment required">{sp.app_role_assignment_required === null ? "—" : sp.app_role_assignment_required ? "Yes" : "No"}</Detail>}
        </dl>
      </ChartCard>

      {reg && (
        <ChartCard title="Credentials" size="section" subtitle="Client secrets and certificates, soonest to run out shown by sorting Expires. Secret values are never collected.">
          <DataTable columns={credentialColumns} rows={data.credentials} getRowKey={(c) => c.key_id} initialSort={{ key: "name", dir: "asc" }} filterable emptyMessage="This registration has no secrets or certificates." />
        </ChartCard>
      )}

      <ChartCard title="Owners" size="section" subtitle="The people and apps responsible for this app.">
        <DataTable columns={ownerColumns} rows={owners} getRowKey={(o) => `${o.from}:${o.id}`} initialSort={{ key: "name", dir: "asc" }} filterable emptyMessage="No owners. Nobody is recorded as responsible for this app." />
      </ChartCard>

      <ChartCard
        title="Permissions"
        size="section"
        subtitle="What the registration asks for against what the service principal has been granted. A permission shown by its ID has no name in the catalogue yet."
        info="Risk: .All covers every object of its kind; Write covers Write, ReadWrite and FullControl. Delegated permissions are matched against tenant-wide grants by name."
      >
        <DataTable columns={permissionColumns} rows={data.permissions} getRowKey={(p) => `${p.resource_app_id}:${p.kind}:${p.name ?? p.permission_id}`} initialSort={{ key: "permission", dir: "asc" }} filterable emptyMessage="No permissions are asked for or granted." />
      </ChartCard>

      <ChartCard title="Delegated grants" size="section" subtitle="Tenant-wide consent records: permissions this app may use on behalf of everyone, or of one person.">
        <DataTable columns={grantColumns} rows={data.grants} getRowKey={(g) => g.id} initialSort={{ key: "resource", dir: "asc" }} filterable emptyMessage="No delegated grants." />
      </ChartCard>

      <ChartCard title="Sign-in activity" size="section" subtitle={`An app with no sign-in for ${signIn.unused_days} days is shown as unused.`}>
        {!signIn.available ? (
          <EmptyState title="Sign-in activity isn't available">{signIn.reason ?? "It needs Microsoft Entra ID P1 or P2 and AuditLog.Read.All."}</EmptyState>
        ) : (
          <dl className="grid grid-cols-1 gap-x-6 gap-y-4 sm:grid-cols-2 lg:grid-cols-5">
            <Detail label="Last sign-in"><DateCell value={signIn.last} empty="None recorded" /></Detail>
            <Detail label="As a client, on behalf of a person"><DateCell value={signIn.delegated_client} empty="None recorded" /></Detail>
            <Detail label="As a client, as itself"><DateCell value={signIn.app_client} empty="None recorded" /></Detail>
            <Detail label="As an API, on behalf of a person"><DateCell value={signIn.delegated_resource} empty="None recorded" /></Detail>
            <Detail label="As an API, as itself"><DateCell value={signIn.app_resource} empty="None recorded" /></Detail>
          </dl>
        )}
      </ChartCard>

      <p className="text-xs text-slate-400 dark:text-slate-500">
        {[
          data.freshness.applications.last_success_at && `Registration as of ${fmtDateTime(data.freshness.applications.last_success_at)}`,
          data.freshness.service_principals.last_success_at && `service principal as of ${fmtDateTime(data.freshness.service_principals.last_success_at)}`,
        ].filter(Boolean).join(" · ")}
      </p>
    </div>
  );
}
