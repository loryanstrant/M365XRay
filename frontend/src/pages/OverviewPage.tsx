import { useEffect, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { TenantDomain, TenantOrganisationView } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { LoadDemoDataButton } from "../components/DemoDataCard";
import EmptyState from "../components/EmptyState";
import KpiCard from "../components/KpiCard";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { useSetupStatus } from "../hooks/useSetupStatus";
import { fmtDate, fmtDateTime } from "../lib/format";

/** Run outcome as shape plus word, never colour alone. */
const RUN_STATE: Record<string, { mark: string; word: string; tone: string }> = {
  succeeded: { mark: "●", word: "Succeeded", tone: "text-emerald-700 dark:text-emerald-400" },
  partial: { mark: "◐", word: "Partly succeeded", tone: "text-amber-700 dark:text-amber-400" },
  running: { mark: "◐", word: "In progress", tone: "text-brand-600 dark:text-brand-400" },
  failed: { mark: "○", word: "Failed", tone: "text-red-700 dark:text-red-400" },
  skipped: { mark: "○", word: "Skipped", tone: "text-slate-600 dark:text-slate-300" },
};

function countryName(code: string | null, fallback: string | null): string {
  if (!code) return fallback || "—";
  try {
    const names = new Intl.DisplayNames(["en-GB"], { type: "region" });
    return names.of(code.toUpperCase()) ?? code;
  } catch {
    return fallback || code;
  }
}

/** Default and initial domains carry a shape and a word. */
function DomainRole({ domain }: { domain: TenantDomain }) {
  return (
    <span className="flex flex-wrap gap-1.5">
      {domain.is_default && (
        <span className="inline-flex items-center gap-1 rounded-full bg-brand-50 px-2 py-0.5 text-xs font-medium text-brand-700 dark:bg-brand-900/40 dark:text-brand-300">
          <span aria-hidden>★</span> Default
        </span>
      )}
      {domain.is_initial && (
        <span className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-700 dark:bg-slate-700 dark:text-slate-200">
          <span aria-hidden>◆</span> Initial
        </span>
      )}
      {!domain.is_default && !domain.is_initial && (
        <span className="text-xs text-slate-400 dark:text-slate-500">—</span>
      )}
    </span>
  );
}

function Detail({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs font-medium uppercase tracking-wide text-slate-500 dark:text-slate-400">
        {label}
      </dt>
      <dd className="mt-1 break-words text-sm text-slate-900 dark:text-slate-100">{children}</dd>
    </div>
  );
}

export default function OverviewPage() {
  const { user } = useAuth();
  const { demoLoaded } = useDemoStatus();
  // `is_admin` arrives with issue #4; until then the role decides.
  const isAdmin =
    Boolean((user as { is_admin?: boolean } | null)?.is_admin) || user?.role === "admin";
  const setup = useSetupStatus(isAdmin);

  const [data, setData] = useState<TenantOrganisationView | null>(null);
  const [forbidden, setForbidden] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    api<TenantOrganisationView>("/tenant/organisation")
      .then((d) => live && setData(d))
      .catch((e) => {
        if (!live) return;
        if (e instanceof ApiError && e.status === 403) setForbidden(true);
        else setError(e instanceof Error ? e.message : "Couldn't load the organisation");
      });
    return () => {
      live = false;
    };
  }, [demoLoaded]);

  const org = data?.organisation ?? null;
  const fresh = data?.freshness;
  const lastRun = fresh?.last_run_status ? RUN_STATE[fresh.last_run_status] : null;
  const lastRunNotOk =
    fresh?.last_run_status === "failed" ||
    fresh?.last_run_status === "skipped" ||
    fresh?.last_run_status === "partial";

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Overview</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Your Microsoft 365 organisation at a glance. More of the tenant appears here as
          each collector is added.
        </p>
      </div>

      {error && (
        <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">
          {error}
        </div>
      )}

      {forbidden && (
        <EmptyState title="Organisation-wide views aren't included in your access">
          You can see your own footprint once it arrives. Ask your administrator if you need
          the organisation view.
        </EmptyState>
      )}

      {data && !org && (
        <>
          <EmptyState title="Nothing collected yet">
            The overview fills in once the Organisation collector has run. An administrator
            can connect Microsoft 365 in Settings, check it with Test connection, then run
            Organisation (<code className="font-mono text-xs">tenant.organisation</code>)
            {demoLoaded === false ? ", or load fictional demo data to look around." : "."}
            {lastRun && fresh?.last_run_reason && (
              <span className="mt-2 block">
                Last run: <span aria-hidden>{lastRun.mark}</span> {lastRun.word} —{" "}
                {fresh.last_run_reason}
              </span>
            )}
          </EmptyState>
          {isAdmin && demoLoaded === false && (
            <div className="flex flex-wrap items-start gap-3">
              {setup.checked && !setup.configured && (
                <Link to="/settings" className="btn-primary">
                  Complete setup
                </Link>
              )}
              <LoadDemoDataButton />
            </div>
          )}
        </>
      )}

      {org && fresh && (
        <>
          {lastRunNotOk && lastRun && (
            <EmptyState title={`The last Organisation run: ${lastRun.mark} ${lastRun.word}`}>
              {fresh.last_run_reason ?? "See Run history for details."} The figures below are
              from the last successful collection.
              {fresh.setup_link && (
                <>
                  {" "}
                  <a href={fresh.setup_link} className="font-semibold underline">
                    How to fix it
                  </a>
                </>
              )}
            </EmptyState>
          )}

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <KpiCard
              label="Verified domains"
              value={data.domains.length}
              hint={org.default_domain ? `Default: ${org.default_domain}` : undefined}
              info="Domains verified in Microsoft Entra ID for this tenant, including the initial onmicrosoft.com domain."
            />
            <KpiCard
              label="Country or region"
              value={countryName(org.country_letter_code, org.country)}
              hint={org.country_letter_code ?? undefined}
              info="The country or region set on the organisation in Microsoft Entra ID."
            />
            <KpiCard
              label="Tenant created"
              value={fmtDate(org.created_date_time)}
              info="When the Microsoft Entra tenant was created."
            />
            <KpiCard
              label="Data as of"
              value={fmtDate(fresh.collected_at)}
              hint={
                lastRun
                  ? `${lastRun.mark} Last run ${lastRun.word.toLowerCase()} · ${fmtDateTime(fresh.last_run_at)}`
                  : org.demo
                    ? "◐ Demo data"
                    : undefined
              }
              info="When the Organisation collector last wrote these details. Collection runs weekly by default; see Run history for every run."
            />
          </div>

          <section className="card p-5">
            <h2 className="text-lg font-semibold">Organisation</h2>
            <dl className="mt-4 grid grid-cols-1 gap-x-6 gap-y-4 sm:grid-cols-2 xl:grid-cols-3">
              <Detail label="Name">{org.display_name || "—"}</Detail>
              <Detail label="Tenant ID">
                <span className="font-mono text-[13px]">{org.tenant_id}</span>
              </Detail>
              <Detail label="Tenant type">
                {org.tenant_type === "AAD" ? "Workforce (Entra ID)" : org.tenant_type || "—"}
              </Detail>
              <Detail label="Default domain">{org.default_domain || "—"}</Detail>
              <Detail label="Initial domain">{org.initial_domain || "—"}</Detail>
              <Detail label="Directory sync">
                {org.on_premises_sync_enabled
                  ? `● On · last sync ${fmtDateTime(org.on_premises_last_sync_date_time)}`
                  : "○ Cloud only"}
              </Detail>
            </dl>
          </section>

          <section className="card overflow-hidden">
            <div className="px-5 pt-5">
              <h2 className="text-lg font-semibold">Verified domains</h2>
              <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
                <span aria-hidden>★</span> Default is the domain new users get;{" "}
                <span aria-hidden>◆</span> Initial is the onmicrosoft domain the tenant was
                created with.
              </p>
            </div>
            {data.domains.length === 0 ? (
              <div className="p-5">
                <EmptyState title="No verified domains">
                  The last run didn't return any verified domains.
                </EmptyState>
              </div>
            ) : (
              <div className="mt-4 overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="border-y border-slate-200 bg-slate-50 text-xs uppercase tracking-wide text-slate-500 dark:border-slate-700 dark:bg-slate-900/40 dark:text-slate-400">
                    <tr>
                      <th className="px-5 py-2 font-medium">Domain</th>
                      <th className="px-5 py-2 font-medium">Role</th>
                      <th className="px-5 py-2 font-medium">Authentication</th>
                      <th className="px-5 py-2 font-medium">Capabilities</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-700">
                    {data.domains.map((d) => (
                      <tr key={d.name}>
                        <td className="px-5 py-2.5 font-medium text-slate-900 dark:text-slate-100">
                          {d.name}
                        </td>
                        <td className="px-5 py-2.5">
                          <DomainRole domain={d} />
                        </td>
                        <td className="px-5 py-2.5 text-slate-600 dark:text-slate-300">
                          {d.type || "—"}
                        </td>
                        <td className="px-5 py-2.5 text-slate-600 dark:text-slate-300">
                          {d.capabilities.length ? d.capabilities.join(", ") : "—"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </>
      )}
    </div>
  );
}
