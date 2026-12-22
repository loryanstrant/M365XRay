import { useEffect, useState, type ReactNode } from "react";
import { useLocation } from "react-router-dom";
import CopyButton from "../components/CopyButton";
import DataTable, { type Column } from "../components/DataTable";
import { APP_DISPLAY_NAME, useSetupContent, type CataloguePermission as PermissionRow } from "../lib/setup";

const SCRIPT_PHASES = [0, 1, 2, 3, 4, 6, 7];


const PERMISSION_COLUMNS: Column<PermissionRow>[] = [
  {
    key: "permission",
    header: "Permission",
    accessor: (p) => p.name,
    render: (p) => (
      <>
        <div className="flex items-center gap-2">
          <code className="text-xs font-semibold text-slate-700 dark:text-slate-200">{p.name}</code>
          <CopyButton text={p.name} />
        </div>
        {p.resource !== "graph" && (
          <div className="mt-1 text-xs font-normal text-amber-700 dark:text-amber-400">
            ◐ {p.resource === "sharepoint" ? "SharePoint" : p.resource} permission
            {p.optional ? ", optional" : ""}
          </div>
        )}
        {p.resource === "graph" && p.optional && (
          <div className="mt-1 text-xs font-normal text-amber-700 dark:text-amber-400">
            ◐ Optional: the collector degrades without it
          </div>
        )}
      </>
    ),
  },
  {
    key: "why",
    header: "Why",
    accessor: (p) => p.reason,
    render: (p) => (
      <>
        {p.reason}
        {p.notes && <div className="mt-1 text-xs text-slate-400 dark:text-slate-500">{p.notes}</div>}
      </>
    ),
  },
  {
    key: "used_by",
    header: "Used by",
    accessor: (p) => p.collectors.join(" "),
    render: (p) => (
      <div className="flex flex-wrap gap-1">
        {p.collectors.map((c) => (
          <code
            key={c}
            className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] text-slate-600 dark:bg-slate-800 dark:text-slate-300"
          >
            {c}
          </code>
        ))}
      </div>
    ),
  },
];

function Card({ id, title, children }: { id?: string; title: string; children: ReactNode }) {
  return (
    <div id={id} className="card scroll-mt-6 p-6">
      <h3 className="mb-3 text-sm font-semibold text-slate-700 dark:text-slate-200">{title}</h3>
      {children}
    </div>
  );
}

export default function SetupGuidePage() {
  const [phase, setPhase] = useState(1);
  const { catalogue, script, error } = useSetupContent(phase);
  const { hash } = useLocation();

  // Collector skip reasons link to anchors here (#permissions, #licences …).
  // The sections render once the catalogue has loaded, so scroll after that.
  useEffect(() => {
    if (!hash || !catalogue) return;
    document.getElementById(hash.slice(1))?.scrollIntoView({ block: "start" });
  }, [hash, catalogue]);

  return (
    <div className="max-w-5xl space-y-8">
      <div>
        <h1 className="text-2xl font-bold">Setup guide</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          How to create the app registration {APP_DISPLAY_NAME} uses to read your tenant, which
          permissions each phase needs, and what to check when the connection test fails.
        </p>
      </div>

      {error && (
        <div className="rounded-lg bg-red-50 px-4 py-3 text-sm text-red-700 dark:bg-red-900/20 dark:text-red-400">
          ○ {error}
        </div>
      )}

      <Card title="Before you start">
        <ul className="list-inside list-disc space-y-1.5 text-sm text-slate-600 dark:text-slate-300">
          <li>
            A <span className="font-medium">Global Administrator</span> or{" "}
            <span className="font-medium">Privileged Role Administrator</span> to grant admin
            consent for application permissions. An Application Administrator can create the
            registration but can&rsquo;t consent to Microsoft Graph application permissions.
          </li>
          <li>
            PowerShell 7 with the Microsoft Graph PowerShell SDK, if you use the script. The
            older AzureAD and MSOnline modules aren&rsquo;t used: one is deprecated, the other
            retired.
          </li>
        </ul>
      </Card>

      <Card id="permissions" title="Application permissions by phase">
        <p className="mb-4 text-sm text-slate-600 dark:text-slate-300">
          These are Microsoft Graph <span className="font-medium">application</span> permissions,
          not delegated ones, and each needs admin consent. {APP_DISPLAY_NAME} is built in
          phases; grant a phase&rsquo;s permissions when you are ready to run its collectors.
          Phases 0 and 1 are what can be run today; later phases are planned and may change as
          each collector is checked against Microsoft&rsquo;s documentation.
        </p>
        <p className="mb-4 text-sm text-slate-600 dark:text-slate-300">
          <code>Directory.Read.All</code> can stand in for <code>User.Read.All</code>,{" "}
          <code>Group.Read.All</code>, <code>GroupMember.Read.All</code>,{" "}
          <code>Device.Read.All</code>, <code>Organization.Read.All</code> and{" "}
          <code>Application.Read.All</code>: Microsoft lists it as a broader permission for those
          endpoints, and Test connection shows them as present &ldquo;via
          Directory.Read.All&rdquo;. It is broader than they are, so the script grants the narrow
          ones. It does not cover <code>AuditLog.Read.All</code> (last sign-in) or{" "}
          <code>Bookings.Read.All</code>; grant those as well.
        </p>
        {catalogue && (
          <div className="space-y-6">
            {catalogue.phases.map((ph) => (
              <div key={ph.phase}>
                <h4 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                  Phase {ph.phase} · {ph.title}
                  {ph.phase > 1 && <span className="ml-1 font-normal normal-case">(planned)</span>}
                </h4>
                {ph.permissions.length > 0 ? (
                  <div className="-mx-6">
                    <DataTable
                      columns={PERMISSION_COLUMNS}
                      rows={ph.permissions}
                      getRowKey={(p) => p.name}
                      searchPlaceholder="Search permissions"
                    />
                  </div>
                ) : ph.phase === 5 ? (
                  <p className="text-sm text-slate-600 dark:text-slate-300">
                    No Graph permissions. Power BI and Power Platform have their own setup — see{" "}
                    <a href="#power-bi" className="underline">Power BI</a> and{" "}
                    <a href="#power-platform" className="underline">Power Platform</a> below.
                  </p>
                ) : (
                  <p className="text-sm text-slate-500 dark:text-slate-400">
                    No new permissions — this phase reuses earlier ones.
                  </p>
                )}
              </div>
            ))}
          </div>
        )}
      </Card>

      <Card id="connection" title="Create the app registration with the script">
        <p className="mb-3 text-sm text-slate-600 dark:text-slate-300">
          Creates {APP_DISPLAY_NAME} (or reuses an app registration with that name), adds the
          permissions up to the phase you choose, grants admin consent, adds this
          deployment&rsquo;s sign-in redirect URI, creates a client secret, and prints the
          tenant ID, client ID and secret to paste into Settings. Re-run it with a later phase
          to add that phase&rsquo;s permissions; each run creates a new secret.
        </p>
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          <label className="flex items-center gap-2 text-sm text-slate-600 dark:text-slate-300">
            Permissions up to
            <select value={phase} onChange={(e) => setPhase(Number(e.target.value))} className="input w-auto py-1">
              {SCRIPT_PHASES.map((n) => (
                <option key={n} value={n}>
                  Phase {n}
                </option>
              ))}
            </select>
          </label>
          {script && <CopyButton text={script} label="Copy script" />}
        </div>
        <pre className="max-h-96 overflow-auto rounded-md bg-slate-900 p-3 text-xs leading-relaxed text-slate-100 dark:bg-slate-950 dark:text-slate-100">
          <code>{script ?? "Loading…"}</code>
        </pre>
      </Card>

      <Card title="Or create it in the Entra admin centre">
        <ol className="list-inside list-decimal space-y-2 text-sm text-slate-600 dark:text-slate-300">
          <li>
            Open{" "}
            <a
              href="https://entra.microsoft.com/#view/Microsoft_AAD_RegisteredApps/CreateApplicationBlade/quickStartType~/null/isMSAApp~/false"
              target="_blank"
              rel="noreferrer"
              className="font-medium text-brand-600 underline dark:text-brand-400"
            >
              Entra → App registrations → New registration
            </a>
            , name it <span className="font-medium">{APP_DISPLAY_NAME}</span>, choose{" "}
            <span className="font-medium">single tenant</span> and select{" "}
            <span className="font-medium">Register</span>.
          </li>
          <li>
            Under <span className="font-medium">API permissions → Add a permission → Microsoft
            Graph → Application permissions</span>, add the permissions for the phases you want.
          </li>
          <li>
            Select <span className="font-medium">Grant admin consent for your organisation</span>.
            Every row should then show a green tick and &ldquo;Granted&rdquo; under Status.
          </li>
          <li>
            Under <span className="font-medium">Certificates &amp; secrets</span>, create a client
            secret and copy its <span className="font-medium">Value</span> straight away — it is
            shown only once. Note its expiry date.
          </li>
          <li>
            For Entra sign-in to {APP_DISPLAY_NAME}, under{" "}
            <span className="font-medium">Authentication → Web</span>, add the redirect URI shown
            in Settings.
          </li>
          <li>
            From <span className="font-medium">Overview</span>, copy the{" "}
            <span className="font-medium">Directory (tenant) ID</span> and{" "}
            <span className="font-medium">Application (client) ID</span>, paste them and the
            secret into Settings, then <span className="font-medium">Save</span> and{" "}
            <span className="font-medium">Test connection</span>.
          </li>
        </ol>
      </Card>

      <Card id="licences" title="Licences some data needs">
        <ul className="list-inside list-disc space-y-1.5 text-sm text-slate-600 dark:text-slate-300">
          <li>
            <span className="font-medium">Entra ID P1 or P2</span> for users&rsquo; last sign-in
            dates, service principal sign-in activity and sensitivity labels on groups. Without
            it those collectors still run, and the affected columns show as not available in
            this tenant rather than empty.
          </li>
          <li>
            Entra ID P2 for eligible (PIM) admin role assignments. Without it, active
            assignments are still collected.
          </li>
        </ul>
      </Card>

      {/* Issue #12: reference.products downloads Microsoft's public licensing CSV. */}
      <Card id="network" title="Internet access the server needs">
        <p className="text-sm text-slate-600 dark:text-slate-300">
          Besides Microsoft Graph and sign-in, the server downloads Microsoft&rsquo;s public
          list of licence product names once a month (Licence product names,{" "}
          <code className="font-mono text-xs">reference.products</code>). Allow outbound HTTPS
          to <code className="font-mono text-xs">download.microsoft.com</code> and{" "}
          <code className="font-mono text-xs">learn.microsoft.com</code>. It needs no
          permission. If it can&rsquo;t download, the last copy is kept; with no copy at all,
          Licences waits until it downloads once.
        </p>
      </Card>

      <Card id="power-bi" title="Power BI (optional)">
        <ol className="list-inside list-decimal space-y-1.5 text-sm text-slate-600 dark:text-slate-300">
          <li>Create an Entra ID security group and add the {APP_DISPLAY_NAME} service principal to it.</li>
          <li>
            In the Fabric admin portal → Tenant settings → Admin API settings, turn on{" "}
            <span className="font-medium">Service principals can access read-only admin APIs</span>{" "}
            for that group (Specific security groups), then Apply. It can take up to 15 minutes.
          </li>
          <li>
            Don&rsquo;t grant Power BI API permissions on the app registration, including{" "}
            <code className="font-mono text-xs">Tenant.Read.All</code>. That permission is for
            signed-in (delegated) admins only. An app with admin-consented Power BI permissions is
            refused by the admin APIs with 401, so adding it breaks access rather than granting it.
          </li>
        </ol>
        <p className="mt-2 text-sm text-slate-600 dark:text-slate-300">
          Until the setting is on, the Power BI collectors are skipped with this reason. Nothing else
          needs switching on.
        </p>
      </Card>

      <Card id="power-platform" title="Power Platform">
        <p className="text-sm text-slate-600 dark:text-slate-300">
          No Graph or other application permission is involved. A Power Platform administrator or
          Global Administrator does two things, once (the setup script above does both); new
          environments are then covered automatically.
        </p>
        <ol className="mt-2 list-inside list-decimal space-y-1.5 text-sm text-slate-600 dark:text-slate-300">
          <li>
            Register the app as a Power Platform management app:{" "}
            <code>pac admin application register --application-id &lt;client ID&gt;</code>. This
            can&rsquo;t be done in the admin centre, and the app can&rsquo;t register itself. The
            API call is a PUT to <code>api.bap.microsoft.com/providers/Microsoft.BusinessAppPlatform/adminApplications/&lt;client ID&gt;?api-version=2020-10-01</code>.
            This is the step the collectors depend on.
          </li>
          <li>
            Give the app&rsquo;s service principal the Power Platform{" "}
            <span className="font-medium">Reader</span> role at tenant scope: a POST to{" "}
            <code>https://api.powerplatform.com/authorization/roleAssignments?api-version=2024-10-01</code>{" "}
            with role <code>c886ad2e-27f7-4874-8381-5849b8d8a090</code>, the enterprise
            application&rsquo;s object ID, principalType <code>ApplicationUser</code> and scope{" "}
            <code>/tenants/&lt;tenant ID&gt;</code> (a 409 means it is already assigned). Keep it for the
            day the Power Platform API accepts the app. If &ldquo;Power Platform API&rdquo; isn&rsquo;t found in the tenant,
            create it first: <code>az ad sp create --id 8578e004-a5c6-46e7-913e-12f58912df43</code>.
          </li>
          <li>
            Nothing to turn on: Power Platform is collected on every run. To check the steps
            above worked, use <span className="font-medium">Test Power Platform</span> in Settings
            → Connection, which says whether the app is not registered as a management app.
          </li>
        </ol>
      </Card>

      <Card title="About admin consent">
        <ul className="list-inside list-disc space-y-1.5 text-sm text-slate-600 dark:text-slate-300">
          <li>
            Application permissions apply to the whole tenant, with no signed-in user, so they
            always need admin consent. {APP_DISPLAY_NAME} only ever asks for read permissions.
          </li>
          <li>
            Adding a permission is not enough on its own: until consent is granted it isn&rsquo;t
            in the token, and Test connection shows it as ○ missing.
          </li>
          <li>
            A new permission can take a few minutes to appear in tokens. If Test connection still
            shows it missing straight after consent, wait and test again.
          </li>
        </ul>
      </Card>

      <Card title="Troubleshooting">
        <dl className="space-y-3 text-sm">
          <div>
            <dt className="font-medium text-slate-800 dark:text-slate-100">
              Test connection says a permission is missing
            </dt>
            <dd className="text-slate-600 dark:text-slate-300">
              Consent wasn&rsquo;t granted, or the permission was added as delegated rather than
              application. Re-run the script, or check the API permissions blade: the type must
              say Application and the status Granted.
            </dd>
          </div>
          <div>
            <dt className="font-medium text-slate-800 dark:text-slate-100">
              AADSTS7000215: invalid client secret
            </dt>
            <dd className="text-slate-600 dark:text-slate-300">
              The secret was mistyped, or the secret ID was pasted instead of its value. Create a
              new secret and save it in Settings.
            </dd>
          </div>
          <div>
            <dt className="font-medium text-slate-800 dark:text-slate-100">
              Microsoft couldn&rsquo;t find that tenant
            </dt>
            <dd className="text-slate-600 dark:text-slate-300">
              The tenant ID must be the directory GUID or yourtenant.onmicrosoft.com.
            </dd>
          </div>
          <div>
            <dt className="font-medium text-slate-800 dark:text-slate-100">
              Authentication fails after a while
            </dt>
            <dd className="text-slate-600 dark:text-slate-300">
              Client secrets expire (the script makes them last 12 months). Create a new one and
              update it in Settings.
            </dd>
          </div>
          <div>
            <dt className="font-medium text-slate-800 dark:text-slate-100">
              Which Microsoft Search region do I choose?
            </dt>
            <dd className="text-slate-600 dark:text-slate-300">
              Your tenant&rsquo;s SharePoint data location, for example AUS, EUR, GBR or NAM.
              Searching with application permissions needs it. It&rsquo;s the{" "}
              <code className="text-xs">dataLocationCode</code> of your root site&rsquo;s site
              collection in Microsoft Graph.
            </dd>
          </div>
          <div>
            <dt className="font-medium text-slate-800 dark:text-slate-100">
              Where do I see what happened on the last run?
            </dt>
            <dd className="text-slate-600 dark:text-slate-300">
              <span className="font-medium">Run history</span> lists every collection with its
              status and any error or skip reason.
            </dd>
          </div>
        </dl>
      </Card>
    </div>
  );
}
