import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api, ApiError } from "../api/client";
import type { LicenceHealth, LicenceSku, LicencesView, LicenceTrend } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import ChartCard from "../components/ChartCard";
import ChartTooltip from "../components/ChartTooltip";
import { CHART_COLORS } from "../components/chartTheme";
import { LoadDemoDataButton } from "../components/DemoDataCard";
import DataTable, { type Column } from "../components/DataTable";
import ConcernFilterBanner, { useConcernParam } from "../components/ConcernFilterBanner";
import EmptyState from "../components/EmptyState";
import KpiCard from "../components/KpiCard";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { useSetupStatus } from "../hooks/useSetupStatus";
import { fmtDate, fmtDateTime, pct } from "../lib/format";

/** Run outcome as shape plus word, never colour alone. */
const RUN_STATE: Record<string, { mark: string; word: string }> = {
  succeeded: { mark: "●", word: "Succeeded" },
  partial: { mark: "◐", word: "Partly succeeded" },
  running: { mark: "◐", word: "In progress" },
  failed: { mark: "○", word: "Failed" },
  skipped: { mark: "○", word: "Skipped" },
};

/** Licence health as shape plus word (docs/plan/insights.md → Licence health). */
export const HEALTH: Record<LicenceHealth, { mark: string; word: string; tone: string }> = {
  healthy: {
    mark: "●",
    word: "Healthy",
    tone: "bg-emerald-50 text-emerald-800 dark:bg-emerald-900/30 dark:text-emerald-300",
  },
  at_risk: {
    mark: "▲",
    word: "At risk",
    tone: "bg-yellow-50 text-yellow-800 dark:bg-yellow-900/30 dark:text-yellow-300",
  },
  nearly_exhausted: {
    mark: "◆",
    word: "Nearly exhausted",
    tone: "bg-orange-50 text-orange-800 dark:bg-orange-900/30 dark:text-orange-300",
  },
  exhausted: {
    mark: "■",
    word: "Exhausted",
    tone: "bg-red-50 text-red-800 dark:bg-red-900/30 dark:text-red-300",
  },
  inactive: {
    mark: "○",
    word: "Inactive",
    tone: "bg-slate-100 text-slate-700 dark:bg-slate-700 dark:text-slate-200",
  },
};

const CAPABILITY: Record<string, string> = {
  Enabled: "● Enabled",
  Warning: "▲ Warning",
  Suspended: "▲ Suspended",
  LockedOut: "▲ Locked out",
  Deleted: "○ Deleted",
};

export function HealthBadge({ health }: { health: LicenceHealth }) {
  const h = HEALTH[health] ?? HEALTH.healthy;
  return (
    <span
      className={`inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ${h.tone}`}
    >
      <span aria-hidden>{h.mark}</span> {h.word}
    </span>
  );
}

function UtilisationBar({ sku, threshold }: { sku: LicenceSku; threshold: number }) {
  if (sku.utilisation === null) {
    return <span className="text-xs text-slate-400 dark:text-slate-500">—</span>;
  }
  const value = Math.min(1, sku.utilisation);
  const full = sku.health === "exhausted";
  const over = sku.health === "nearly_exhausted" || sku.utilisation * 100 >= threshold;
  return (
    <div className="flex items-center gap-2">
      <div
        className="h-2 w-24 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-700"
        role="img"
        aria-label={`${pct(sku.utilisation)} assigned`}
      >
        <div
          className={`h-full rounded-full ${full ? "bg-red-500 dark:bg-red-400" : over ? "bg-amber-500 dark:bg-amber-400" : "bg-brand-500 dark:bg-brand-400"}`}
          style={{ width: `${value * 100}%` }}
        />
      </div>
      <span className="w-10 text-right text-xs tabular-nums text-slate-600 dark:text-slate-300">
        {pct(sku.utilisation)}
      </span>
    </div>
  );
}

const skuName = (sku: LicenceSku) => sku.display_name || sku.sku_part_number || sku.sku_id;

function skuColumns(threshold: number): Column<LicenceSku>[] {
  return [
    {
      key: "licence",
      header: "Licence",
      accessor: skuName,
      render: (sku) => <SkuName sku={sku} />,
    },
    {
      key: "health",
      header: "Health",
      filter: "select",
      accessor: (sku) => (HEALTH[sku.health] ?? HEALTH.healthy).word,
      render: (sku) => <HealthBadge health={sku.health} />,
    },
    { key: "assigned", header: "Assigned", type: "number", align: "right", accessor: (s) => s.assigned,
      render: (s) => s.assigned.toLocaleString() },
    { key: "enabled", header: "Enabled", type: "number", align: "right", accessor: (s) => s.enabled,
      render: (s) => s.enabled.toLocaleString() },
    { key: "available", header: "Available", type: "number", align: "right", accessor: (s) => s.available,
      render: (s) => s.available.toLocaleString() },
    {
      key: "utilisation",
      header: "Utilisation",
      type: "number",
      accessor: (s) => s.utilisation,
      render: (s) => <UtilisationBar sku={s} threshold={threshold} />,
    },
    {
      key: "kind",
      header: "Type",
      filter: "select",
      accessor: (s) => (s.is_free ? "Free" : s.is_trial ? "Trial" : "Paid"),
      className: "whitespace-nowrap",
    },
    {
      key: "status",
      header: "Status",
      filter: "select",
      accessor: (s) => CAPABILITY[s.capability_status ?? ""] ?? s.capability_status ?? "",
      className: "whitespace-nowrap",
    },
  ];
}

function formatTrialDate(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString("en-AU", { day: "numeric", month: "short", year: "numeric" });
}

function SkuName({ sku }: { sku: LicenceSku }) {
  const unnamed = sku.name_source === "part_number";
  return (
    <div className="min-w-0">
      <div className="flex flex-wrap items-center gap-2 font-medium text-slate-900 dark:text-slate-100">
        {sku.display_name || sku.sku_part_number || sku.sku_id}
        {sku.is_free && (
          <span
            className="rounded-full bg-sky-50 px-2 py-0.5 text-xs font-medium text-sky-800 dark:bg-sky-900/30 dark:text-sky-300"
            title={sku.kind_reason ?? undefined}
          >
            <span aria-hidden>◇</span> Free
          </span>
        )}
        {sku.is_trial && (
          <span
            className="rounded-full bg-violet-50 px-2 py-0.5 text-xs font-medium text-violet-800 dark:bg-violet-900/30 dark:text-violet-300"
            title={sku.kind_reason ?? undefined}
          >
            <span aria-hidden>◔</span> Trial
          </span>
        )}
        {sku.ignored && (
          <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-600 dark:bg-slate-700 dark:text-slate-300">
            <span aria-hidden>⊘</span> Ignored
          </span>
        )}
      </div>
      <div className="text-xs text-slate-500 dark:text-slate-400">
        <span className="font-mono">{sku.sku_part_number || sku.sku_id}</span>
        {sku.is_trial && sku.trial_ends_at && (
          <span className="ml-2">Trial ends {formatTrialDate(sku.trial_ends_at)}</span>
        )}
        {!sku.is_trial && !sku.is_free && sku.has_trial_subscription && (sku.trial_units ?? 0) > 0 && (
          <span className="ml-2">
            Includes {(sku.trial_units ?? 0).toLocaleString()} trial licences
            {sku.trial_ends_at ? `, ending ${formatTrialDate(sku.trial_ends_at)}` : ""}
          </span>
        )}
        {unnamed && (
          <span className="ml-2" title="The licensing CSV has no name for this SKU yet">
            <span aria-hidden>◌</span> No friendly name
          </span>
        )}
      </div>
    </div>
  );
}

function SkuTrend({ skuId }: { skuId: string }) {
  const [trend, setTrend] = useState<LicenceTrend | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    api<LicenceTrend>(`/inventory/licences/${encodeURIComponent(skuId)}/trend`)
      .then((t) => live && setTrend(t))
      .catch((e) => live && setError(e instanceof Error ? e.message : "Couldn't load the trend"));
    return () => {
      live = false;
    };
  }, [skuId]);

  if (error) {
    return <p className="text-sm text-red-700 dark:text-red-300">{error}</p>;
  }
  if (!trend) return <p className="muted text-sm">Loading trend…</p>;
  if (trend.points.length < 2) {
    return (
      <EmptyState title="Not enough runs for a trend yet">
        The trend fills in after two or more collection runs.
      </EmptyState>
    );
  }
  const data = trend.points.map((p) => ({
    at: fmtDate(p.at),
    Assigned: p.assigned ?? null,
    Enabled: p.enabled ?? null,
  }));
  return (
    <div className="h-56">
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 8, right: 16, bottom: 0, left: 0 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="currentColor" className="text-slate-200 dark:text-slate-700" />
          <XAxis dataKey="at" tick={{ fontSize: 11, fill: "currentColor" }} className="text-slate-500 dark:text-slate-400" />
          <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: "currentColor" }} className="text-slate-500 dark:text-slate-400" width={48} />
          <Tooltip content={<ChartTooltip />} />
          <Legend wrapperStyle={{ fontSize: 12 }} />
          <Line type="monotone" dataKey="Enabled" stroke={CHART_COLORS[1]} strokeWidth={2} strokeDasharray="5 3" dot={false} />
          <Line type="monotone" dataKey="Assigned" stroke={CHART_COLORS[0]} strokeWidth={2} dot={{ r: 2 }} />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}

function SkuDetail({ sku }: { sku: LicenceSku }) {
  return (
    <div className="grid grid-cols-1 gap-5 xl:grid-cols-2">
      <div className="space-y-4">
        <div>
          <h3 className="text-sm font-semibold text-slate-700 dark:text-slate-200">Health</h3>
          <div className="mt-1 flex items-center gap-2">
            <HealthBadge health={sku.health} />
            {sku.ignored && (
              <span className="text-xs text-slate-500 dark:text-slate-400">
                Ignored{sku.ignore_reason ? `: ${sku.ignore_reason}` : ""} — left out of totals
                and health counts.
              </span>
            )}
          </div>
          {sku.health_reasons.length > 0 && (
            <ul className="mt-2 list-disc space-y-0.5 pl-5 text-sm text-slate-600 dark:text-slate-300">
              {sku.health_reasons.map((r) => (
                <li key={r}>{r}</li>
              ))}
            </ul>
          )}
          <p className="mt-2 text-xs text-slate-500 dark:text-slate-400">
            Units: {sku.warning.toLocaleString()} warning · {sku.suspended.toLocaleString()}{" "}
            suspended · {sku.locked_out.toLocaleString()} locked out ·{" "}
            {sku.subscription_count} subscription{sku.subscription_count === 1 ? "" : "s"} ·
            applies to {sku.applies_to === "Company" ? "the organisation" : "users"}
          </p>
        </div>
        <div>
          <h3 className="text-sm font-semibold text-slate-700 dark:text-slate-200">
            Service plans ({sku.service_plans.length})
          </h3>
          {sku.service_plans.length === 0 ? (
            <p className="muted mt-1 text-sm">No service plans listed.</p>
          ) : (
            <ul className="mt-2 max-h-64 divide-y divide-slate-100 overflow-y-auto rounded-lg border border-slate-200 text-sm dark:divide-slate-700 dark:border-slate-700">
              {sku.service_plans.map((p) => (
                <li key={p.service_plan_id} className="flex items-center justify-between gap-3 px-3 py-1.5">
                  <span className="min-w-0 text-slate-800 dark:text-slate-100">
                    {p.friendly_name || p.service_plan_name || p.service_plan_id}
                    {p.service_plan_name && p.friendly_name !== p.service_plan_name && (
                      <span className="ml-2 font-mono text-xs text-slate-400 dark:text-slate-500">
                        {p.service_plan_name}
                      </span>
                    )}
                  </span>
                  <span className="shrink-0 text-xs text-slate-500 dark:text-slate-400">
                    {p.provisioning_status === "Success"
                      ? "● Provisioned"
                      : p.provisioning_status === "Disabled"
                        ? "○ Disabled"
                        : p.provisioning_status
                          ? `◐ ${p.provisioning_status}`
                          : "—"}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
      <div>
        <h3 className="mb-2 text-sm font-semibold text-slate-700 dark:text-slate-200">
          Assigned and enabled over time
        </h3>
        <SkuTrend skuId={sku.sku_id} />
      </div>
    </div>
  );
}

export default function LicencesPage() {
  const { user } = useAuth();
  const { demoLoaded } = useDemoStatus();
  const concern = useConcernParam();
  const isAdmin =
    Boolean((user as { is_admin?: boolean } | null)?.is_admin) || user?.role === "admin";
  const setup = useSetupStatus(isAdmin);

  const [data, setData] = useState<LicencesView | null>(null);
  const [forbidden, setForbidden] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  // Free and trial SKUs are left out unless the URL says otherwise (?free=show, ?trial=show).
  const [params, setParams] = useSearchParams();
  const showFree = params.get("free") === "show";
  const showTrial = params.get("trial") === "show";
  const setShow = (key: "free" | "trial", on: boolean) => {
    const next = new URLSearchParams(params);
    if (on) next.set(key, "show");
    else next.delete(key);
    setParams(next);
  };

  useEffect(() => {
    let live = true;
    const qs = new URLSearchParams();
    if (concern) qs.set("concern", concern);
    qs.set("exclude_free", String(!showFree));
    qs.set("exclude_trial", String(!showTrial));
    api<LicencesView>(`/inventory/licences?${qs}`)
      .then((d) => live && setData(d))
      .catch((e) => {
        if (!live) return;
        if (e instanceof ApiError && e.status === 403) setForbidden(true);
        else setError(e instanceof Error ? e.message : "Couldn't load licences");
      });
    return () => {
      live = false;
    };
  }, [demoLoaded, concern, showFree, showTrial]);

  const fresh = data?.freshness;
  const lastRun = fresh?.last_run_status ? RUN_STATE[fresh.last_run_status] : null;
  const lastRunNotOk = ["failed", "skipped", "partial"].includes(fresh?.last_run_status ?? "");
  const cat = data?.catalogue;
  const catNotOk = cat && (cat.last_run_status === "failed" || cat.last_run_status === "partial");
  const totals = data?.totals;
  const threshold = data?.nearly_exhausted_percent ?? 90;
  const riskThreshold = data?.at_risk_percent ?? 75;
  const nearlySeats = data?.nearly_exhausted_seats_left ?? 2;
  const riskSeats = data?.at_risk_seats_left ?? 5;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Licences</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Every licence your organisation subscribes to: how many are enabled, assigned and
          available, and which need attention.
        </p>
      </div>

      <ConcernFilterBanner />

      <section className="card flex flex-wrap items-center justify-between gap-3 px-4 py-3 text-sm">
        <p className="text-slate-600 dark:text-slate-300">
          {!showFree && !showTrial
            ? "Showing paid licences only: free and trial licences are left out of the list, the totals and the health counts. Tick a box to show them."
            : showFree && showTrial
              ? "Showing every licence, including free and trial."
              : showFree
                ? "Showing paid and free licences; trial licences are left out."
                : "Showing paid and trial licences; free licences are left out."}
          {data && (data.totals.hidden_free > 0 || data.totals.hidden_trial > 0) && (
            <span className="ml-1 text-slate-500 dark:text-slate-400">
              ({data.totals.hidden_free} free and {data.totals.hidden_trial} trial left out.)
            </span>
          )}
        </p>
        <div className="flex flex-wrap items-center gap-4">
          <label className="inline-flex cursor-pointer items-center gap-2 text-slate-700 dark:text-slate-200">
            <input
              type="checkbox"
              className="h-4 w-4 rounded border-slate-300 text-brand-600 dark:border-slate-600 dark:bg-slate-800"
              checked={showFree}
              onChange={(e) => setShow("free", e.target.checked)}
            />
            Include free
          </label>
          <label className="inline-flex cursor-pointer items-center gap-2 text-slate-700 dark:text-slate-200">
            <input
              type="checkbox"
              className="h-4 w-4 rounded border-slate-300 text-brand-600 dark:border-slate-600 dark:bg-slate-800"
              checked={showTrial}
              onChange={(e) => setShow("trial", e.target.checked)}
            />
            Include trial
          </label>
        </div>
      </section>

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

      {data && data.skus.length === 0 && data.totals.hidden_free + data.totals.hidden_trial > 0 && (
        <EmptyState title="Every licence is free or trial">
          Tick Include free or Include trial above to see them.
        </EmptyState>
      )}

      {data && data.skus.length === 0 && data.totals.hidden_free + data.totals.hidden_trial === 0 && (
        <>
          <EmptyState title="No licences collected yet">
            This page fills in once Licences (
            <code className="font-mono text-xs">licences.skus</code>) has run. An administrator
            can connect Microsoft 365 in Settings, then run Licence product names (
            <code className="font-mono text-xs">reference.products</code>) and Licences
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

      {data && totals && fresh && data.skus.length > 0 && (
        <>
          {lastRunNotOk && lastRun && (
            <EmptyState title={`The last Licences run: ${lastRun.mark} ${lastRun.word}`}>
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
          {catNotOk && cat && (
            <p className="text-sm text-slate-600 dark:text-slate-300">
              <span aria-hidden>◐</span> Microsoft's licence name list couldn't be refreshed
              {cat.updated_at
                ? `; names are from the copy of ${fmtDate(cat.updated_at)}.`
                : "; names show as part numbers until it downloads."}
            </p>
          )}

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-5">
            <KpiCard
              label="Licence SKUs"
              value={totals.skus}
              hint={totals.ignored ? `${totals.ignored} ignored` : undefined}
              info="Subscribed licence products (SKUs), leaving out any on the ignore list in Settings."
            />
            <KpiCard
              label="Enabled"
              value={totals.enabled.toLocaleString()}
              info="Units you have paid for and can assign, across user licences. Organisation-wide SKUs and deleted subscriptions are left out."
            />
            <KpiCard
              label="Assigned"
              value={totals.assigned.toLocaleString()}
              hint={totals.utilisation !== null ? `${pct(totals.utilisation)} utilised` : undefined}
              info="Units assigned to users (Microsoft's consumed units)."
            />
            <KpiCard
              label="Available"
              value={totals.available.toLocaleString()}
              info="Enabled units not yet assigned."
            />
            <KpiCard
              label="Need attention"
              value={
                totals.health.at_risk + totals.health.nearly_exhausted + totals.health.exhausted
              }
              hint={`■ ${totals.health.exhausted} exhausted · ◆ ${totals.health.nearly_exhausted} nearly exhausted · ▲ ${totals.health.at_risk} at risk`}
              info={`${showFree || showTrial ? `Includes ${[showFree && "free", showTrial && "trial"].filter(Boolean).join(" and ")} licences. ` : "Paid licences only. "}The Concerns page counts every licence, free and trial included. Exhausted: nothing left to assign. Nearly exhausted: ${threshold}% or more assigned, or ${nearlySeats} or fewer seats left. At risk: ${riskThreshold}% or more assigned, ${riskSeats} or fewer seats left, or units in warning, suspended or locked out.`}
            />
          </div>

          <ChartCard
            title="Licence SKUs"
            subtitle={`Data as of ${fmtDateTime(fresh.collected_at)}. Select a row for service plans and the trend.`}
            size="section"
            flush
          >
            <DataTable
              columns={skuColumns(threshold)}
              rows={data.skus}
              getRowKey={(sku) => sku.sku_id}
              onRowClick={(sku) => setOpen(open === sku.sku_id ? null : sku.sku_id)}
              rowClassName={(sku) =>
                `cursor-pointer hover:bg-slate-50 dark:hover:bg-slate-800/60 ${sku.ignored ? "opacity-60" : ""} ${open === sku.sku_id ? "bg-slate-50 dark:bg-slate-800/60" : ""}`
              }
              searchPlaceholder="Search licences"
            />
            {data.skus.map(
              (sku) =>
                open === sku.sku_id && (
                  <div
                    key={sku.sku_id}
                    className="border-t border-slate-200 bg-slate-50/60 px-5 py-4 dark:border-slate-700 dark:bg-slate-900/30"
                  >
                    <SkuDetail sku={sku} />
                  </div>
                ),
            )}
          </ChartCard>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            <span aria-hidden>●</span> Healthy · <span aria-hidden>▲</span> At risk — {riskThreshold}%
            or more assigned, {riskSeats} or fewer seats left, or units in warning, suspended or
            locked out · <span aria-hidden>◆</span> Nearly exhausted — {threshold}% or more assigned
            or {nearlySeats} or fewer seats left · <span aria-hidden>■</span> Exhausted — none left
            to assign · <span aria-hidden>○</span> Inactive — subscription deleted.
            {isAdmin && (
              <>
                {" "}
                Choose SKUs to leave out of the totals in{" "}
                <Link to="/settings#licences" className="font-medium underline">
                  Settings
                </Link>
                .
              </>
            )}
          </p>
        </>
      )}
    </div>
  );
}
