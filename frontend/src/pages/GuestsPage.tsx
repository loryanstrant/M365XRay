import { useEffect, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, Cell, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, ApiError } from "../api/client";
import ChartCard from "../components/ChartCard";
import ChartTooltip from "../components/ChartTooltip";
import { barGradId } from "../components/chartTheme";
import { LoadDemoDataButton } from "../components/DemoDataCard";
import ConcernFilterBanner, { useConcernParam } from "../components/ConcernFilterBanner";
import EmptyState from "../components/EmptyState";
import KpiCard from "../components/KpiCard";
import { DirectorySummary, DirectoryTools, useDirectoryColumns, useResultStart } from "./DirectoryTools";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { fmtDate, fmtDateTime } from "../lib/format";

// Guests (issue #16): adoption and admin (docs/plan/insights.md → Page access).
// The server refuses everyone else; the route guard in App.tsx only hides the page.
// Types for /inventory/guests (api/routers/guests.py) live beside the page so
// the shared api/types.ts isn't a merge hot spot.

export type GuestActivity = "never_signed_in" | "active" | "inactive" | "stale" | "unknown";

export interface GuestSponsor {
  id: string;
  type: "user" | "group" | "other";
  display_name: string | null;
  user_principal_name: string | null;
  mail: string | null;
  linkable: boolean;
}

export interface GuestRow {
  id: string;
  display_name: string | null;
  user_principal_name: string | null;
  mail: string | null;
  company_name: string | null;
  account_enabled: boolean | null;
  domain: string | null;
  external_user_state: string | null;
  external_user_state_change_date_time: string | null;
  creation_type: string | null;
  invited_date_time: string | null;
  last_successful_sign_in_date_time: string | null;
  last_sign_in_date_time: string | null;
  activity_state: GuestActivity;
  activity_at: string | null;
  sponsor_count: number | null;
  sponsors_collected_at: string | null;
  sponsors: GuestSponsor[];
  demo: boolean;
}

interface GuestStatus {
  sign_in_activity: { available: boolean; reason: string | null };
  thresholds: { active_days: number; stale_days: number };
  freshness: {
    last_success_at: string | null;
    last_run_at: string | null;
    last_run_status: "succeeded" | "partial" | "failed" | "skipped" | "running" | null;
    last_run_reason: string | null;
    users_last_success_at: string | null;
  };
}

interface GuestPage extends GuestStatus {
  items: GuestRow[];
  total: number;
  page: number;
  page_size: number;
}

interface GuestSummary extends GuestStatus {
  totals: {
    guests: number;
    pending_acceptance: number;
    disabled: number;
    without_sponsor: number;
    sponsors_not_read: number;
    domains: number;
  };
  /** Median whole days since the last successful sign-in, among guests who have one; null when none. */
  median_days_since_sign_in: number | null;
  guests_with_sign_in: number;
  activity: { state: GuestActivity; count: number }[];
  by_domain: { domain: string | null; count: number; other?: number }[];
  domains: { domain: string | null; count: number }[];
}

/** Activity state as shape plus word, never colour alone. */
const ACTIVITY: Record<GuestActivity, { mark: string; word: string; tone: string }> = {
  active: { mark: "●", word: "Active", tone: "text-emerald-700 dark:text-emerald-400" },
  inactive: { mark: "◐", word: "Inactive", tone: "text-amber-700 dark:text-amber-400" },
  stale: { mark: "○", word: "Stale", tone: "text-red-700 dark:text-red-400" },
  never_signed_in: { mark: "◇", word: "Never signed in", tone: "text-slate-700 dark:text-slate-300" },
  unknown: { mark: "?", word: "Not available", tone: "text-slate-500 dark:text-slate-400" },
};

const INVITE: Record<string, { mark: string; word: string; tone: string }> = {
  Accepted: { mark: "✓", word: "Accepted", tone: "text-emerald-700 dark:text-emerald-400" },
  PendingAcceptance: { mark: "…", word: "Invitation pending", tone: "text-amber-700 dark:text-amber-400" },
};

const RUN_STATE: Record<string, { mark: string; word: string }> = {
  succeeded: { mark: "●", word: "Succeeded" },
  partial: { mark: "◐", word: "Partly succeeded" },
  running: { mark: "◐", word: "In progress" },
  failed: { mark: "○", word: "Failed" },
  skipped: { mark: "○", word: "Skipped" },
};

const pct = (n: number, total: number) => (total ? `${Math.round((100 * n) / total)}%` : "—");
const OTHER_DOMAINS = "__other__";
const UNKNOWN_DOMAIN = "__unknown__";

function Mark({ mark, word, tone }: { mark: string; word: string; tone: string }) {
  return (
    <span className={`inline-flex items-center gap-1 whitespace-nowrap text-sm ${tone}`}>
      <span aria-hidden>{mark}</span> {word}
    </span>
  );
}

function SponsorLink({ s }: { s: GuestSponsor }) {
  const label = s.display_name || s.user_principal_name || s.mail || s.id;
  const icon = s.type === "group" ? "▣" : "●";
  const to = s.type === "group" ? `/groups/${s.id}` : s.type === "user" ? `/users/${s.id}` : null;
  return (
    <span className="inline-flex items-center gap-1">
      <span aria-hidden className="text-xs text-slate-400 dark:text-slate-500">{icon}</span>
      <span className="sr-only">{s.type === "group" ? "Group:" : "Person:"}</span>
      {to && s.linkable ? (
        <Link to={to} className="text-brand-700 hover:underline dark:text-brand-300" title={s.user_principal_name ?? s.mail ?? undefined}>
          {label}
        </Link>
      ) : (
        <span className="text-slate-600 dark:text-slate-300">{label}</span>
      )}
    </span>
  );
}

/** A labelled bar per row, with the figure written out (no reliance on colour). */
function BarList({
  rows,
  total,
  onPick,
  active,
}: {
  rows: { key: string; label: ReactNode; value: number }[];
  total: number;
  onPick?: (key: string) => void;
  active?: string;
}) {
  const max = Math.max(1, ...rows.map((r) => r.value));
  return (
    <ul className="space-y-2">
      {rows.map((r) => (
        <li key={r.key}>
          <button
            type="button"
            onClick={() => onPick?.(r.key)}
            aria-pressed={active === r.key}
            className={`w-full rounded-md px-2 py-1 text-left transition hover:bg-slate-50 dark:hover:bg-slate-800 ${
              active === r.key ? "ring-2 ring-brand-400" : ""
            }`}
          >
            <div className="flex items-baseline justify-between gap-3 text-sm">
              <span className="min-w-0 truncate text-slate-700 dark:text-slate-200">{r.label}</span>
              <span className="shrink-0 tabular-nums text-slate-500 dark:text-slate-400">
                {r.value.toLocaleString()} · {pct(r.value, total)}
              </span>
            </div>
            <div className="mt-1 h-2 rounded-full bg-slate-100 dark:bg-slate-700/60">
              <div className="h-2 rounded-full bg-brand-500 dark:bg-brand-400" style={{ width: `${(100 * r.value) / max}%` }} />
            </div>
          </button>
        </li>
      ))}
    </ul>
  );
}

interface Filters {
  q: string;
  domain: string;
  activity_state: string;
  has_sponsor: string;
  external_user_state: string;
  account_enabled: string;
}

const NO_FILTERS: Filters = { q: "", domain: "", activity_state: "", has_sponsor: "", external_user_state: "", account_enabled: "" };
type SortKey = "display_name" | "domain" | "created_date_time" | "last_successful_sign_in" | "activity_state" | "sponsor_count" | "sponsor";
const GUEST_COLUMNS: { key: SortKey; header: string }[] = [
  { key: "display_name", header: "Guest" },
  { key: "domain", header: "Domain" },
  { key: "sponsor", header: "Sponsor" },
  { key: "created_date_time", header: "Invited" },
  { key: "last_successful_sign_in", header: "Last successful sign-in" },
  { key: "activity_state", header: "Activity" },
];
const PAGE_SIZE = 50;

export default function GuestsPage() {
  const { demoLoaded } = useDemoStatus();
  const concern = useConcernParam();
  const [summary, setSummary] = useState<GuestSummary | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [forbidden, setForbidden] = useState(false);

  const [filters, setFilters] = useState<Filters>(NO_FILTERS);
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<{ key: SortKey; dir: "asc" | "desc" }>({ key: "display_name", dir: "asc" });
  const [page, setPage] = useState(1);
  const [list, setList] = useState<GuestPage | null>(null);
  const [listError, setListError] = useState<string | null>(null);
  const results = useResultStart(page);
  const { columns, chooser, hiddenSort, shown } = useDirectoryColumns(GUEST_COLUMNS, sort.key);
  const filterCount = Object.entries(filters).filter(([k, v]) => k !== "q" && v).length;

  useEffect(() => {
    let live = true;
    api<GuestSummary>("/inventory/guests/summary")
      .then((d) => live && setSummary(d))
      .catch((e) => {
        if (!live) return;
        if (e instanceof ApiError && e.status === 403) setForbidden(true);
        else setError(e instanceof Error ? e.message : "Couldn't load guests");
      });
    return () => {
      live = false;
    };
  }, [demoLoaded]);

  useEffect(() => {
    const t = setTimeout(() => setFilters((f) => (f.q === query ? f : { ...f, q: query })), 300);
    return () => clearTimeout(t);
  }, [query]);

  useEffect(() => setPage(1), [filters, sort, concern]);

  useEffect(() => {
    if (!summary || summary.totals.guests === 0) return;
    let live = true;
    const params = new URLSearchParams();
    if (filters.q) params.set("q", filters.q);
    if (filters.domain) params.set("domain", filters.domain === UNKNOWN_DOMAIN ? "" : filters.domain);
    if (filters.activity_state) params.set("activity_state", filters.activity_state);
    if (filters.has_sponsor) params.set("has_sponsor", filters.has_sponsor);
    if (filters.external_user_state) params.set("external_user_state", filters.external_user_state);
    if (filters.account_enabled) params.set("account_enabled", filters.account_enabled);
    if (concern) params.set("concern", concern);
    params.set("sort", sort.key);
    params.set("order", sort.dir);
    params.set("page", String(page));
    params.set("page_size", String(PAGE_SIZE));
    api<GuestPage>(`/inventory/guests?${params}`)
      .then((d) => {
        if (!live) return;
        setList(d);
        setListError(null);
      })
      .catch((e) => live && setListError(e instanceof Error ? e.message : "Couldn't load the list"));
    return () => {
      live = false;
    };
  }, [summary, filters, sort, page, concern]);

  const toggle = (k: keyof Filters, v: string) => setFilters((f) => ({ ...f, [k]: f[k] === v ? "" : v }));
  const fresh = summary?.freshness;
  const lastRun = fresh?.last_run_status ? RUN_STATE[fresh.last_run_status] : null;
  const lastRunNotOk = ["failed", "skipped", "partial"].includes(fresh?.last_run_status ?? "");
  const total = summary?.totals.guests ?? 0;
  const pages = list ? Math.max(1, Math.ceil(list.total / PAGE_SIZE)) : 1;
  const count = (s: GuestActivity) => summary?.activity.find((a) => a.state === s)?.count ?? 0;
  const th = summary?.thresholds;
  const anyDemo = list?.items.some((g) => g.demo) ?? false;

  const chartData = (summary?.by_domain ?? []).map((d) => ({
    key: d.domain ?? (d.other ? OTHER_DOMAINS : UNKNOWN_DOMAIN),
    name: d.domain ?? (d.other ? `${d.other} other domains` : "Unknown domain"),
    value: d.count,
  }));

  const header = (key: SortKey, label: string) => (
    <th
      key={key}
      scope="col"
      className="px-3 py-2 text-left"
      aria-sort={sort.key === key ? (sort.dir === "asc" ? "ascending" : "descending") : "none"}
    >
      <button
        type="button"
        className="inline-flex items-center gap-1 font-semibold hover:text-slate-900 dark:hover:text-white"
        onClick={() =>
          setSort((s) =>
            s.key === key
              ? { key, dir: s.dir === "asc" ? "desc" : "asc" }
              : { key, dir: key === "display_name" || key === "domain" || key === "activity_state" || key === "sponsor" ? "asc" : "desc" },
          )
        }
      >
        {label}
        <span aria-hidden className="text-slate-400">
          {sort.key === key ? (sort.dir === "asc" ? "▲" : "▼") : "↕"}
        </span>
        <span className="sr-only">
          {sort.key === key ? (sort.dir === "asc" ? "sorted ascending" : "sorted descending") : "sort"}
        </span>
      </button>
    </th>
  );

  return (
    <div className="mx-auto min-w-0 max-w-[1600px] space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Guests</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Every guest in Microsoft Entra ID: where they come from, who sponsors them, when they were
          invited and when they last signed in successfully.
        </p>
      </div>

      <ConcernFilterBanner />

      {error && (
        <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">
          {error}
        </div>
      )}

      {forbidden && (
        <EmptyState title="Organisation-wide views aren't included in your access">
          Ask your administrator if you need the Guests view.
        </EmptyState>
      )}

      {summary && total === 0 && (
        <>
          <EmptyState title="No guests yet">
            This page fills in once Users (<code className="font-mono text-xs">entra.users</code>)
            and then Guests (<code className="font-mono text-xs">entra.guests</code>) have run. If
            they have run and found nothing, the organisation has no guests
            {demoLoaded === false ? ". You can also load fictional demo data to look around." : "."}
            {lastRun && fresh?.last_run_reason && (
              <span className="mt-2 block">
                Last Guests run: <span aria-hidden>{lastRun.mark}</span> {lastRun.word} — {fresh.last_run_reason}
              </span>
            )}
          </EmptyState>
          {demoLoaded === false && <LoadDemoDataButton />}
        </>
      )}

      {summary && total > 0 && fresh && th && (
        <>
          {lastRunNotOk && lastRun && (
            <EmptyState title={`The last Guests run: ${lastRun.mark} ${lastRun.word}`}>
              {fresh.last_run_reason ?? "See Run history for details."} Sponsors shown are from the
              last successful collection.
            </EmptyState>
          )}
          {!summary.sign_in_activity.available && (
            <EmptyState title="Sign-in activity isn't available in this tenant">
              {summary.sign_in_activity.reason ??
                "Last sign-in dates need Microsoft Entra ID P1 or P2 and AuditLog.Read.All."}{" "}
              Activity shows as “Not available” rather than guessing.
            </EmptyState>
          )}
          {summary.totals.sponsors_not_read > 0 && !fresh.last_success_at && (
            <EmptyState title="Sponsors haven't been read yet">
              Run Guests (<code className="font-mono text-xs">entra.guests</code>) from Run history to
              read each guest's sponsors.
            </EmptyState>
          )}

          <DirectorySummary title="Guest totals, activity and domains">
          <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">
            <KpiCard
              label="Median days since sign-in"
              value={
                summary.median_days_since_sign_in === null
                  ? "—"
                  : summary.median_days_since_sign_in.toLocaleString()
              }
              hint={`${summary.guests_with_sign_in.toLocaleString()} guests have signed in`}
              info="The middle value of the days since each guest's last successful sign-in. Guests who have never signed in aren't counted. Shows a dash when sign-in activity isn't available."
            />
            <KpiCard
              label="Guests"
              value={total.toLocaleString()}
              hint={`From ${summary.totals.domains.toLocaleString()} domains`}
              info="Every user whose user type is Guest, from the Users collector."
            />
            <KpiCard
              label="Active"
              value={pct(count("active"), total)}
              hint={`${count("active").toLocaleString()} signed in within ${th.active_days} days`}
              info={`Last successful sign-in within ${th.active_days} days.`}
            />
            <KpiCard
              label="Never signed in"
              value={count("never_signed_in").toLocaleString()}
              hint={`${summary.totals.pending_acceptance.toLocaleString()} invitations pending`}
              info="No successful sign-in recorded. Includes invitations that were never accepted."
            />
            <KpiCard
              label="Stale"
              value={count("stale").toLocaleString()}
              hint={`No sign-in for ${th.stale_days} days or more`}
              info={`Last successful sign-in ${th.stale_days} days ago or longer: candidates for an access review.`}
            />
            <KpiCard
              label="Without a sponsor"
              value={summary.totals.without_sponsor.toLocaleString()}
              hint={summary.totals.sponsors_not_read ? `${summary.totals.sponsors_not_read.toLocaleString()} not read yet` : "Nobody responsible"}
              info="Guests whose sponsors were read and who have none. A sponsor is the person or group responsible for a guest's access."
            />
          </div>

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
            <ChartCard
              title="Activity"
              subtitle="Choose a state to list its guests"
              info={`Active: last successful sign-in within ${th.active_days} days. Inactive: within ${th.stale_days} days. Stale: longer ago. Never signed in: no successful sign-in recorded. Not available: sign-in activity wasn't collected (it needs Entra ID P1 or P2).`}
            >
              <BarList
                total={total}
                active={filters.activity_state}
                onPick={(k) => toggle("activity_state", k)}
                rows={summary.activity
                  .filter((a) => a.state !== "unknown" || a.count > 0)
                  .map((a) => ({ key: a.state, value: a.count, label: <Mark {...ACTIVITY[a.state]} /> }))}
              />
            </ChartCard>
            <ChartCard
              title="Guests by domain"
              subtitle="Choose a domain to list its guests"
              className="lg:col-span-2"
              info="The guest's home domain, from their email address (or, without one, from the #EXT# user principal name)."
            >
              <div style={{ height: Math.max(160, chartData.length * 30 + 20) }}>
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={chartData} layout="vertical" margin={{ top: 0, right: 48, bottom: 0, left: 8 }}>
                    <CartesianGrid horizontal={false} strokeOpacity={0.15} />
                    <XAxis type="number" allowDecimals={false} tick={{ fontSize: 11, fill: "currentColor" }} className="text-slate-400" />
                    <YAxis
                      type="category"
                      dataKey="name"
                      width={190}
                      tick={{ fontSize: 12, fill: "currentColor" }}
                      className="text-slate-600 dark:text-slate-300"
                    />
                    <Tooltip content={<ChartTooltip />} cursor={{ fillOpacity: 0.06 }} />
                    <Bar
                      dataKey="value"
                      name="Guests"
                      radius={[0, 4, 4, 0]}
                      isAnimationActive={false}
                      cursor="pointer"
                      onClick={(d: { key?: string }) => {
                        if (d?.key && d.key !== OTHER_DOMAINS) toggle("domain", d.key);
                      }}
                    >
                      {chartData.map((d) => (
                        <Cell
                          key={d.key}
                          fill={`url(#${barGradId(0)})`}
                          fillOpacity={filters.domain && filters.domain !== d.key ? 0.35 : 1}
                        />
                      ))}
                      <LabelList dataKey="value" position="right" className="fill-slate-600 text-xs dark:fill-slate-300" />
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </ChartCard>
          </div>

          </DirectorySummary>
          <ChartCard
            title="All guests"
            size="section"
            flush
            id="guest-list"
            subtitle={list ? `${list.total.toLocaleString()} of ${total.toLocaleString()} guests` : undefined}
          >
            <DirectoryTools
              id="guest"
              search={query}
              setSearch={setQuery}
              placeholder="Search guests"
              searchLabel="Search guests by name, email or domain"
              filterCount={filterCount}
              clear={filterCount || query ? () => { setQuery(""); setFilters(NO_FILTERS); } : undefined}
              chooser={chooser}
              hiddenSort={hiddenSort}
              dir={sort.dir}
            >
              {(
                [
                  ["domain", "Domain", summary.domains.map((d) => [d.domain ?? UNKNOWN_DOMAIN, d.domain ?? "Unknown domain"])],
                  ["activity_state", "Activity", (Object.keys(ACTIVITY) as GuestActivity[]).map((s) => [s, ACTIVITY[s].word])],
                  ["has_sponsor", "Sponsor", [["true", "Has a sponsor"], ["false", "No sponsor"]]],
                  ["external_user_state", "Invitation", [["Accepted", "Accepted"], ["PendingAcceptance", "Pending"]]],
                  ["account_enabled", "Account", [["true", "Enabled"], ["false", "Disabled"]]],
                ] as [keyof Filters, string, string[][]][]
              ).map(([key, label, options]) => (
                <label key={key} className="text-xs text-slate-500 dark:text-slate-400">
                  {label}
                  <select
                    className="input mt-1 block max-w-[14rem]"
                    value={filters[key]}
                    onChange={(e) => setFilters({ ...filters, [key]: e.target.value })}
                  >
                    <option value="">All</option>
                    {options.map(([v, l]) => (
                      <option key={v} value={v}>
                        {l}
                      </option>
                    ))}
                  </select>
                </label>
              ))}
            </DirectoryTools>
            {listError && <p className="px-5 text-sm text-red-700 dark:text-red-400">{listError}</p>}
            <div ref={results} className="overflow-x-auto" tabIndex={0} role="region" aria-label="Guest results">
              <table className="w-full text-sm" aria-label="Guests">
                <thead className="border-y border-slate-200 bg-slate-50 text-xs uppercase tracking-wide text-slate-500 dark:border-slate-700 dark:bg-slate-800/60 dark:text-slate-400">
                  <tr>
                    {columns.map((c) => header(c.key, c.header))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-700/60">
                  {list?.items.length === 0 && (
                    <tr>
                      <td colSpan={columns.length} className="px-3 py-6 text-center text-slate-500 dark:text-slate-400">
                        No guests match these filters.
                      </td>
                    </tr>
                  )}
                  {list?.items.map((g) => {
                    const invite = g.external_user_state ? INVITE[g.external_user_state] : undefined;
                    return (
                      <tr key={g.id} className="align-top hover:bg-slate-50 dark:hover:bg-slate-800/50">
                        <td className="px-3 py-2">
                          <Link
                            to={`/users/${g.id}`}
                            className="font-medium text-brand-700 hover:underline dark:text-brand-300"
                          >
                            {g.display_name || g.mail || g.id}
                          </Link>
                          <div className="text-xs text-slate-400 dark:text-slate-500">
                            {g.mail || g.user_principal_name || "—"}
                            {g.account_enabled === false && " · disabled"}
                          </div>
                        </td>
                        {shown("domain") && <td className="px-3 py-2">
                          {g.domain ?? <span className="text-slate-400 dark:text-slate-500">Unknown</span>}
                        </td>}
                        {shown("sponsor") && <td className="px-3 py-2">
                          {g.sponsor_count === null ? (
                            <span className="text-slate-400 dark:text-slate-500">— Not read yet</span>
                          ) : g.sponsors.length === 0 ? (
                            <Mark mark="!" word="No sponsor" tone="text-amber-700 dark:text-amber-400" />
                          ) : (
                            <>
                              {g.sponsors.slice(0, 2).map((s) => (
                                <div key={s.id}>
                                  <SponsorLink s={s} />
                                </div>
                              ))}
                              {g.sponsors.length > 2 && (
                                <div className="text-xs text-slate-500 dark:text-slate-400">+{g.sponsors.length - 2} more</div>
                              )}
                            </>
                          )}
                        </td>}
                        {shown("created_date_time") && <td className="px-3 py-2">
                          <span title={fmtDateTime(g.invited_date_time)}>{fmtDate(g.invited_date_time)}</span>
                          {invite ? (
                            <div className="text-xs">
                              <Mark {...invite} />
                            </div>
                          ) : (
                            g.external_user_state && (
                              <div className="text-xs text-slate-400 dark:text-slate-500">{g.external_user_state}</div>
                            )
                          )}
                        </td>}
                        {shown("last_successful_sign_in") && <td className="px-3 py-2">
                          <span title={fmtDateTime(g.last_successful_sign_in_date_time)}>
                            {g.last_successful_sign_in_date_time ? fmtDate(g.last_successful_sign_in_date_time) : "—"}
                          </span>
                          {!g.last_successful_sign_in_date_time && g.activity_at && (
                            <div className="text-xs text-slate-400 dark:text-slate-500" title="Before December 2023 Microsoft recorded only sign-in attempts">
                              Last attempt {fmtDate(g.activity_at)}
                            </div>
                          )}
                        </td>}
                        {shown("activity_state") && <td className="px-3 py-2">
                          <Mark {...ACTIVITY[g.activity_state]} />
                        </td>}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            {list && list.total > PAGE_SIZE && (
              <div className="flex items-center justify-between gap-3 px-5 pt-4 text-sm text-slate-500 dark:text-slate-400">
                <span>
                  Page {page} of {pages}
                </span>
                <div className="flex gap-2">
                  <button type="button" className="btn-secondary" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>
                    Previous
                  </button>
                  <button type="button" className="btn-secondary" disabled={page >= pages} onClick={() => setPage((p) => p + 1)}>
                    Next
                  </button>
                </div>
              </div>
            )}
            <p className="px-5 pt-4 text-xs text-slate-400 dark:text-slate-500">
              {[
                fresh.users_last_success_at && `Guests as of ${fmtDateTime(fresh.users_last_success_at)}`,
                fresh.last_success_at && `sponsors as of ${fmtDateTime(fresh.last_success_at)}`,
                anyDemo && "◐ Demo data",
              ]
                .filter(Boolean)
                .join(" · ")}
              {lastRun ? ` · ${lastRun.mark} Last Guests run ${lastRun.word.toLowerCase()} ${fmtDateTime(fresh.last_run_at)}` : ""}
            </p>
          </ChartCard>
        </>
      )}
    </div>
  );
}
