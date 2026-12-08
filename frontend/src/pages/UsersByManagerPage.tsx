import { useEffect, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { ManagerList, SignInState, TeamMember, TeamView } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import EmptyState from "../components/EmptyState";
import KpiCard from "../components/KpiCard";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { fmtDate } from "../lib/format";

// Users by manager (issue #21). Managers see their own reporting line (and the
// lines below them); adoption users can pick any manager. The server enforces
// both: another manager's line outside your own returns 404.

const PAGE_SIZE = 50;

/** Last sign-in as shape plus word, never colour alone. */
const SIGN_IN: Record<SignInState, { mark: string; word: string; tone: string }> = {
  recent: { mark: "●", word: "Recent", tone: "text-emerald-700 dark:text-emerald-400" },
  idle: { mark: "◐", word: "Idle 31–90 days", tone: "text-amber-700 dark:text-amber-400" },
  inactive: { mark: "○", word: "Inactive 90+ days", tone: "text-red-700 dark:text-red-400" },
  never: { mark: "◇", word: "Never", tone: "text-slate-600 dark:text-slate-300" },
  unknown: { mark: "–", word: "Not collected", tone: "text-slate-500 dark:text-slate-400" },
};

const TH = "px-4 py-2 font-medium";
const TD = "px-4 py-2.5 align-top";

function pct(n: number, total: number): string {
  return total ? `${Math.round((100 * n) / total)}%` : "—";
}

function Badge({ mark, children }: { mark: string; children: ReactNode }) {
  return (
    <span className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-700 dark:bg-slate-700 dark:text-slate-200">
      <span aria-hidden>{mark}</span> {children}
    </span>
  );
}

function useDebounced<T>(value: T, ms = 250): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = window.setTimeout(() => setV(value), ms);
    return () => window.clearTimeout(t);
  }, [value, ms]);
  return v;
}

/** Adoption: pick any manager. */
function ManagerPicker({ onPick, demoLoaded }: { onPick: (id: string) => void; demoLoaded: boolean | null }) {
  const [search, setSearch] = useState("");
  const q = useDebounced(search.trim());
  const [data, setData] = useState<ManagerList | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    const params = new URLSearchParams({ limit: "50" });
    if (q) params.set("q", q);
    api<ManagerList>(`/inventory/managers?${params}`)
      .then((d) => {
        if (!live) return;
        setData(d);
        setError(null);
      })
      .catch((e) => live && setError(e instanceof Error ? e.message : "Couldn't load managers"));
    return () => {
      live = false;
    };
  }, [q, demoLoaded]);

  return (
    <section className="card overflow-hidden">
      <div className="flex flex-wrap items-end justify-between gap-3 px-5 pt-5">
        <div>
          <h2 className="text-lg font-semibold">Choose a manager</h2>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            Everyone with at least one direct report in the collected data, largest teams
            first.
          </p>
        </div>
        <input
          className="input w-full max-w-xs"
          type="search"
          placeholder="Search managers"
          aria-label="Search managers"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
      </div>
      {error && (
        <div className="m-5 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">
          {error}
        </div>
      )}
      {data && data.items.length === 0 && (
        <div className="p-5">
          <EmptyState title={q ? "No managers match" : "No managers yet"}>
            {q
              ? "Try another name or user principal name."
              : "Managers appear once Users has run and collected each person's manager."}
          </EmptyState>
        </div>
      )}
      {data && data.items.length > 0 && (
        <div className="mt-4 overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-y border-slate-200 bg-slate-50 text-xs uppercase tracking-wide text-slate-500 dark:border-slate-700 dark:bg-slate-900/40 dark:text-slate-400">
              <tr>
                <th className={TH}>Name</th>
                <th className={TH}>Job title</th>
                <th className={TH}>Department</th>
                <th className={`${TH} text-right`}>Direct reports</th>
                <th className={TH}>
                  <span className="sr-only">Action</span>
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-700">
              {data.items.map((m) => (
                <tr key={m.id}>
                  <td className={TD}>
                    <Link
                      to={`/users/${m.id}`}
                      className="font-medium text-brand-700 hover:underline dark:text-brand-300"
                    >
                      {m.display_name || m.user_principal_name || m.id}
                    </Link>
                    {m.user_principal_name && (
                      <div className="text-xs text-slate-500 dark:text-slate-400">
                        {m.user_principal_name}
                      </div>
                    )}
                  </td>
                  <td className={`${TD} text-slate-600 dark:text-slate-300`}>{m.job_title || "—"}</td>
                  <td className={`${TD} text-slate-600 dark:text-slate-300`}>{m.department || "—"}</td>
                  <td className={`${TD} text-right tabular-nums`}>{m.direct_report_count}</td>
                  <td className={`${TD} text-right`}>
                    <button type="button" className="btn-secondary" onClick={() => onPick(m.id)}>
                      View team
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {data.total > data.items.length && (
            <p className="px-5 py-3 text-xs text-slate-500 dark:text-slate-400">
              Showing the first {data.items.length} of {data.total} managers. Search to find
              others.
            </p>
          )}
        </div>
      )}
    </section>
  );
}

function Licences({ m }: { m: TeamMember }) {
  if (!m.licences.length) return <span className="text-slate-400 dark:text-slate-500">—</span>;
  const named = m.licences.map((l) => l.name).filter((n): n is string => Boolean(n));
  const unnamed = m.licences.length - named.length;
  return (
    <span>
      {named.join(", ")}
      {unnamed > 0 && (
        <>
          {named.length ? ", " : ""}
          {unnamed} {named.length ? "more" : unnamed === 1 ? "licence" : "licences"}
        </>
      )}
    </span>
  );
}

function SignIn({ m }: { m: TeamMember }) {
  const s = SIGN_IN[m.sign_in_state] ?? SIGN_IN.unknown;
  return (
    <div>
      <span className={`inline-flex items-center gap-1 whitespace-nowrap ${s.tone}`}>
        <span aria-hidden>{s.mark}</span> {s.word}
      </span>
      {m.last_sign_in && (
        <div className="text-xs text-slate-500 dark:text-slate-400">{fmtDate(m.last_sign_in)}</div>
      )}
    </div>
  );
}

function Devices({ m }: { m: TeamMember }) {
  if (!m.device_count) return <span className="text-slate-400 dark:text-slate-500">—</span>;
  const more = m.device_count - m.devices.length;
  return (
    <div>
      <div className="tabular-nums">{m.device_count}</div>
      <ul className="text-xs text-slate-500 dark:text-slate-400">
        {m.devices.map((d) => (
          <li key={d.id}>
            {d.display_name || "Unnamed device"}
            {d.operating_system ? ` · ${d.operating_system}` : ""}
          </li>
        ))}
        {more > 0 && <li>+{more} more</li>}
      </ul>
    </div>
  );
}

export default function UsersByManagerPage() {
  const { user } = useAuth();
  const { demoLoaded } = useDemoStatus();
  const [params, setParams] = useSearchParams();
  const isAdoption = Boolean(user?.is_adoption);
  const isManager = Boolean(user?.is_manager);

  const manager = params.get("manager") || (isAdoption ? null : "me");
  const directOnly = params.get("direct") === "1";
  const page = Math.max(1, Number(params.get("page")) || 1);
  const qParam = params.get("q") ?? "";

  const [search, setSearch] = useState(qParam);
  const q = useDebounced(search.trim());
  const [team, setTeam] = useState<TeamView | null>(null);
  const [notFound, setNotFound] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const update = (changes: Record<string, string | null>) => {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(changes)) {
      if (v === null || v === "") next.delete(k);
      else next.set(k, v);
    }
    setParams(next);
  };
  const pick = (id: string | null) => {
    setSearch("");
    update({ manager: id, page: null, q: null });
  };

  // Keep the search box and the URL in step.
  useEffect(() => {
    if (q !== qParam) update({ q: q || null, page: null });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q]);
  useEffect(() => {
    setSearch(qParam);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [manager]);

  useEffect(() => {
    if (!manager) {
      setTeam(null);
      return;
    }
    let live = true;
    setLoading(true);
    const qs = new URLSearchParams({ page: String(page), page_size: String(PAGE_SIZE) });
    if (directOnly) qs.set("direct_only", "true");
    if (qParam) qs.set("q", qParam);
    api<TeamView>(`/inventory/managers/${encodeURIComponent(manager)}/team?${qs}`)
      .then((d) => {
        if (!live) return;
        setTeam(d);
        setNotFound(false);
        setError(null);
      })
      .catch((e) => {
        if (!live) return;
        setTeam(null);
        if (e instanceof ApiError && e.status === 404) setNotFound(true);
        else setError(e instanceof Error ? e.message : "Couldn't load the team");
      })
      .finally(() => live && setLoading(false));
    return () => {
      live = false;
    };
  }, [manager, directOnly, page, qParam, demoLoaded]);

  const t = team?.totals;
  const name = team?.manager.display_name || team?.manager.user_principal_name || "this manager";
  const first = team ? (team.page - 1) * team.page_size + 1 : 0;
  const last = team ? Math.min(team.total, team.page * team.page_size) : 0;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold">Users by manager</h1>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            Pick a manager to see their reporting line and what's collected about each person:
            job, department, licences, last sign-in and devices. Each person's full footprint
            arrives in a later phase.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {isAdoption && isManager && manager !== "me" && (
            <button type="button" className="btn-secondary" onClick={() => pick("me")}>
              Your team
            </button>
          )}
          {isAdoption && manager && (
            <button type="button" className="btn-secondary" onClick={() => pick(null)}>
              Change manager
            </button>
          )}
        </div>
      </div>

      {!manager && isAdoption && <ManagerPicker onPick={pick} demoLoaded={demoLoaded} />}

      {error && (
        <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">
          {error}
        </div>
      )}

      {manager && notFound && (
        <EmptyState title="That manager isn't in your reporting line or no longer exists">
          {manager === "me"
            ? "Your account isn't in the collected directory data yet."
            : "Choose another manager, or go back to your own team."}
        </EmptyState>
      )}

      {manager && team && t && (
        <>
          <nav aria-label="Reporting chain" className="flex flex-wrap items-center gap-1 text-sm">
            {team.chain.map((c) => (
              <span key={c.id} className="flex items-center gap-1">
                <button
                  type="button"
                  className="text-brand-700 hover:underline dark:text-brand-300"
                  onClick={() => pick(c.id)}
                >
                  {c.display_name || c.id}
                </button>
                <span aria-hidden className="text-slate-400 dark:text-slate-500">
                  ›
                </span>
              </span>
            ))}
            <span className="font-semibold text-slate-900 dark:text-slate-100">{name}</span>
          </nav>

          <section className="card flex flex-wrap items-center justify-between gap-4 p-5">
            <div>
              <Link
                to={`/users/${team.manager.id}`}
                className="text-lg font-semibold text-brand-700 hover:underline dark:text-brand-300"
              >
                {name}
              </Link>
              {team.is_self && (
                <span className="ml-2">
                  <Badge mark="★">You</Badge>
                </span>
              )}
              <div className="mt-1 text-sm text-slate-600 dark:text-slate-300">
                {[team.manager.job_title, team.manager.department].filter(Boolean).join(" · ") ||
                  "No job title or department recorded"}
              </div>
              <div className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                {team.manager.direct_report_count} direct{" "}
                {team.manager.direct_report_count === 1 ? "report" : "reports"}
              </div>
            </div>
            <label className="inline-flex cursor-pointer items-center gap-2 text-sm text-slate-700 dark:text-slate-200">
              <input
                type="checkbox"
                className="h-4 w-4 rounded border-slate-300 text-brand-600 dark:border-slate-600 dark:bg-slate-800"
                checked={directOnly}
                onChange={(e) => update({ direct: e.target.checked ? "1" : null, page: null })}
              />
              Direct reports only
            </label>
          </section>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <KpiCard
              label={directOnly ? "Direct reports" : "People in line"}
              value={t.people}
              hint={`${t.direct} direct · ${t.depth} ${t.depth === 1 ? "level" : "levels"}`}
              info="Everyone who reports to this manager, directly or through others, from the collected manager attribute. Deleted accounts are left out."
            />
            <KpiCard
              label="Licensed"
              value={t.licensed}
              hint={`${pct(t.licensed, t.people)} of people`}
              info="People in the line with at least one licence assigned."
            />
            <KpiCard
              label="Signed in last 30 days"
              value={team.sign_in_activity.available ? t.signed_in_30_days : "—"}
              hint={
                team.sign_in_activity.available
                  ? `${pct(t.signed_in_30_days, t.people)} of people`
                  : team.sign_in_activity.reason ?? "Sign-in activity isn't collected"
              }
              info="Any interactive, non-interactive or successful sign-in in the last 30 days. Needs Microsoft Entra ID P1 or P2 and AuditLog.Read.All."
            />
            <KpiCard
              label="With devices"
              value={t.with_devices}
              hint={`${t.devices} ${t.devices === 1 ? "device" : "devices"}`}
              info="People in the line who own or are the registered user of at least one current Entra ID device."
            />
          </div>

          <section className="card overflow-hidden">
            <div className="flex flex-wrap items-end justify-between gap-3 px-5 pt-5">
              <h2 className="text-lg font-semibold">
                {directOnly ? "Direct reports" : "Reporting line"}
              </h2>
              <input
                className="input w-full max-w-xs"
                type="search"
                placeholder="Search names"
                aria-label="Search names in this line"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
            </div>

            {team.items.length === 0 ? (
              <div className="p-5">
                {qParam ? (
                  <EmptyState title="No one matches">Try another name.</EmptyState>
                ) : (
                  <EmptyState title={`No one reports to ${name} in the collected data`}>
                    The reporting line comes from each person's manager in Microsoft Entra ID,
                    collected by Users.
                  </EmptyState>
                )}
              </div>
            ) : (
              <>
                <div className={`mt-4 overflow-x-auto ${loading ? "opacity-60" : ""}`}>
                  <table className="w-full text-left text-sm">
                    <thead className="border-y border-slate-200 bg-slate-50 text-xs uppercase tracking-wide text-slate-500 dark:border-slate-700 dark:bg-slate-900/40 dark:text-slate-400">
                      <tr>
                        <th className={TH}>Name</th>
                        <th className={TH}>Level</th>
                        <th className={TH}>Job title</th>
                        <th className={TH}>Department</th>
                        <th className={TH}>Licences</th>
                        <th className={TH}>Last sign-in</th>
                        <th className={TH}>Devices</th>
                        <th className={TH}>Team</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 dark:divide-slate-700">
                      {team.items.map((m) => (
                        <tr key={m.id}>
                          <td className={TD}>
                            <Link
                              to={`/users/${m.id}`}
                              className="font-medium text-brand-700 hover:underline dark:text-brand-300"
                            >
                              {m.display_name || m.user_principal_name || m.id}
                            </Link>
                            {m.user_principal_name && (
                              <div className="text-xs text-slate-500 dark:text-slate-400">
                                {m.user_principal_name}
                              </div>
                            )}
                            <div className="mt-1 flex flex-wrap gap-1">
                              {m.account_enabled === false && <Badge mark="○">Disabled</Badge>}
                              {(m.user_type || "").toLowerCase() === "guest" && (
                                <Badge mark="◇">Guest</Badge>
                              )}
                            </div>
                          </td>
                          <td className={`${TD} whitespace-nowrap`}>
                            {m.level === 1 ? "Direct" : `Level ${m.level}`}
                            {m.level > 1 && m.reports_to && (
                              <div className="text-xs text-slate-500 dark:text-slate-400">
                                Reports to{" "}
                                <button
                                  type="button"
                                  className="text-brand-700 hover:underline dark:text-brand-300"
                                  onClick={() => pick(m.reports_to!.id)}
                                >
                                  {m.reports_to.display_name || "their manager"}
                                </button>
                              </div>
                            )}
                          </td>
                          <td className={`${TD} text-slate-600 dark:text-slate-300`}>
                            {m.job_title || "—"}
                          </td>
                          <td className={`${TD} text-slate-600 dark:text-slate-300`}>
                            {m.department || "—"}
                          </td>
                          <td className={`${TD} text-slate-600 dark:text-slate-300`}>
                            <Licences m={m} />
                          </td>
                          <td className={TD}>
                            <SignIn m={m} />
                          </td>
                          <td className={`${TD} text-slate-600 dark:text-slate-300`}>
                            <Devices m={m} />
                          </td>
                          <td className={`${TD} whitespace-nowrap`}>
                            {m.direct_report_count > 0 ? (
                              <button
                                type="button"
                                className="text-brand-700 hover:underline dark:text-brand-300"
                                onClick={() => pick(m.id)}
                              >
                                View team ({m.direct_report_count})
                              </button>
                            ) : (
                              <span className="text-slate-400 dark:text-slate-500">—</span>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-3 text-sm text-slate-600 dark:text-slate-300">
                  <span>
                    Showing {first}–{last} of {team.total}
                  </span>
                  <div className="flex gap-2">
                    <button
                      type="button"
                      className="btn-secondary"
                      disabled={page <= 1}
                      onClick={() => update({ page: page > 2 ? String(page - 1) : null })}
                    >
                      Previous
                    </button>
                    <button
                      type="button"
                      className="btn-secondary"
                      disabled={last >= team.total}
                      onClick={() => update({ page: String(page + 1) })}
                    >
                      Next
                    </button>
                  </div>
                </div>
              </>
            )}
          </section>
        </>
      )}
    </div>
  );
}
