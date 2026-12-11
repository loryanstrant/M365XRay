import { useEffect, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { ManagerList, SignInState, TeamMember, TeamView } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import EmptyState from "../components/EmptyState";
import type { FootprintColumn } from "../api/footprint";
import { FootprintCell, FootprintNotice, GapCards } from "../components/Footprint";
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

type Dir = "asc" | "desc";

/** A sortable column header: a button inside a th that carries aria-sort. */
function SortTh({
  label,
  col,
  sort,
  dir,
  onSort,
  right,
}: {
  label: string;
  col: string;
  sort: string;
  dir: Dir;
  onSort: (col: string) => void;
  right?: boolean;
}) {
  const active = sort === col;
  return (
    <th
      scope="col"
      className={`${TH} ${right ? "text-right" : ""}`}
      aria-sort={active ? (dir === "asc" ? "ascending" : "descending") : "none"}
    >
      <button
        type="button"
        className="inline-flex items-center gap-1 font-medium uppercase tracking-wide hover:text-slate-900 dark:hover:text-white"
        onClick={() => onSort(col)}
      >
        {label}
        <span aria-hidden className="text-slate-400">
          {active ? (dir === "asc" ? "▲" : "▼") : "↕"}
        </span>
        <span className="sr-only">
          {active ? (dir === "asc" ? "sorted ascending" : "sorted descending") : "sort"}
        </span>
      </button>
    </th>
  );
}

const SELECT = "input w-auto max-w-[14rem]";

/** Footprint filter choices, as the server's `fp=column:op` values. The photo is a three-state value. */
function footprintOps(c: FootprintColumn): [string, string][] {
  if (c.unit === "state") {
    return [
      ["present", "● Has a photo"],
      ["absent", "○ No photo"],
      ["unknown", "– Unknown"],
      ["unread", "Not read"],
    ];
  }
  return [
    ["none", "None (0)"],
    ["some", "1 or more"],
    ["read", "Has a figure"],
    ["unread", "Not read"],
  ];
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
  const [sort, setSort] = useState("display_name");
  const [dir, setDir] = useState<Dir>("asc");
  const [department, setDepartment] = useState("");
  const [page, setPage] = useState(1);
  const [departments, setDepartments] = useState<string[]>([]);
  const onSort = (col: string) => {
    if (col === sort) setDir(dir === "asc" ? "desc" : "asc");
    else {
      setSort(col);
      setDir(col === "direct_reports" ? "desc" : "asc");
    }
    setPage(1);
  };

  useEffect(() => {
    let live = true;
    const params = new URLSearchParams({
      page: String(page),
      page_size: String(PAGE_SIZE),
      sort,
      order: dir,
    });
    if (q) params.set("q", q);
    if (department) params.set("department", department);
    api<ManagerList>(`/inventory/managers?${params}`)
      .then((d) => {
        if (!live) return;
        setData(d);
        setDepartments(d.facets.departments);
        setError(null);
      })
      .catch((e) => live && setError(e instanceof Error ? e.message : "Couldn't load managers"));
    return () => {
      live = false;
    };
  }, [q, demoLoaded, sort, dir, department, page]);
  useEffect(() => setPage(1), [q]);

  return (
    <section className="card overflow-hidden">
      <div className="flex flex-wrap items-end justify-between gap-3 px-5 pt-5">
        <div>
          <h2 className="text-lg font-semibold">Choose a manager</h2>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            Everyone with at least one direct report in the collected data, A to Z by name.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select
            className={SELECT}
            aria-label="Filter by department"
            value={department}
            onChange={(e) => {
              setDepartment(e.target.value);
              setPage(1);
            }}
          >
            <option value="">All departments</option>
            {departments.map((d) => (
              <option key={d} value={d}>
                {d}
              </option>
            ))}
          </select>
          <input
            className="input w-full max-w-xs"
            type="search"
            placeholder="Search managers"
            aria-label="Search managers"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
      </div>
      {error && (
        <div className="m-5 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">
          {error}
        </div>
      )}
      {data && data.items.length === 0 && (
        <div className="p-5">
          <EmptyState title={q || department ? "No managers match" : "No managers yet"}>
            {q || department
              ? "Try another name, user principal name or department."
              : "Managers appear once Users has run and collected each person's manager."}
          </EmptyState>
        </div>
      )}
      {data && data.items.length > 0 && (
        <div className="mt-4 overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-y border-slate-200 bg-slate-50 text-xs uppercase tracking-wide text-slate-500 dark:border-slate-700 dark:bg-slate-900/40 dark:text-slate-400">
              <tr>
                <SortTh label="Name" col="display_name" sort={sort} dir={dir} onSort={onSort} />
                <SortTh label="Job title" col="job_title" sort={sort} dir={dir} onSort={onSort} />
                <SortTh label="Department" col="department" sort={sort} dir={dir} onSort={onSort} />
                <SortTh label="Direct reports" col="direct_reports" sort={sort} dir={dir} onSort={onSort} right />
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
          <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-3 text-sm text-slate-600 dark:text-slate-300">
            <span>
              Showing {(data.page - 1) * data.page_size + 1}–
              {Math.min(data.total, data.page * data.page_size)} of {data.total}
            </span>
            <div className="flex gap-2">
              <button
                type="button"
                className="btn-secondary"
                disabled={page <= 1}
                onClick={() => setPage(page - 1)}
              >
                Previous
              </button>
              <button
                type="button"
                className="btn-secondary"
                disabled={data.page * data.page_size >= data.total}
                onClick={() => setPage(page + 1)}
              >
                Next
              </button>
            </div>
          </div>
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
  const sort = params.get("sort") ?? "display_name";
  const dir: Dir = params.get("order") === "desc" ? "desc" : "asc";
  const deptParam = params.get("department") ?? "";
  const levelParam = params.get("level") ?? "";
  const signInParam = params.get("sign_in") ?? "";
  // Footprint filters, one per column: `fp=column:op`, applied on the server over the whole line.
  const fpParams = params.getAll("fp");
  const fpKey = fpParams.join("|");
  const fpOp = (key: string) => fpParams.find((f) => f.startsWith(`${key}:`))?.slice(key.length + 1) ?? "";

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
    update({
      manager: id, page: null, q: null, sort: null, order: null,
      department: null, level: null, sign_in: null, fp: null,
    });
  };
  const onSort = (col: string) => {
    if (col === sort) update({ order: dir === "asc" ? "desc" : null, sort: col === "display_name" ? null : col, page: null });
    // Numbers start high to low; names, the photo and text start A to Z.
    else update({ sort: col === "display_name" ? null : col, order: col.startsWith("fp_") && col !== "fp_photo" ? "desc" : null, page: null });
  };
  const setFp = (key: string, op: string) => {
    const next = new URLSearchParams(params);
    next.delete("fp");
    for (const f of fpParams) if (!f.startsWith(`${key}:`)) next.append("fp", f);
    if (op) next.append("fp", `${key}:${op}`);
    next.delete("page");
    setParams(next);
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
    qs.set("sort", sort);
    qs.set("order", dir);
    if (deptParam) qs.set("department", deptParam);
    if (levelParam) qs.set("level", levelParam);
    if (signInParam) qs.set("sign_in", signInParam);
    for (const f of fpKey ? fpKey.split("|") : []) qs.append("fp", f);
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
  }, [manager, directOnly, page, qParam, sort, dir, deptParam, levelParam, signInParam, fpKey, demoLoaded]);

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
            job, department, licences, last sign-in, devices and their Microsoft 365 footprint.
            Open a name for the full picture.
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

          <FootprintNotice state={team.footprint_state} />
          <GapCards summary={team.footprint_summary} />

          <section className="card overflow-hidden">
            <div className="flex flex-wrap items-end justify-between gap-3 px-5 pt-5">
              <h2 className="text-lg font-semibold">
                {directOnly ? "Direct reports" : "Reporting line"}
              </h2>
              <div className="flex flex-wrap items-center gap-2">
                <select
                  className={SELECT}
                  aria-label="Filter by department"
                  value={deptParam}
                  onChange={(e) => update({ department: e.target.value || null, page: null })}
                >
                  <option value="">All departments</option>
                  {team.facets.departments.map((d) => (
                    <option key={d} value={d}>
                      {d}
                    </option>
                  ))}
                </select>
                {!directOnly && team.facets.levels.length > 1 && (
                  <select
                    className={SELECT}
                    aria-label="Filter by level"
                    value={levelParam}
                    onChange={(e) => update({ level: e.target.value || null, page: null })}
                  >
                    <option value="">All levels</option>
                    {team.facets.levels.map((l) => (
                      <option key={l} value={String(l)}>
                        {l === 1 ? "Direct" : `Level ${l}`}
                      </option>
                    ))}
                  </select>
                )}
                <select
                  className={SELECT}
                  aria-label="Filter by last sign-in"
                  value={signInParam}
                  onChange={(e) => update({ sign_in: e.target.value || null, page: null })}
                >
                  <option value="">Any sign-in</option>
                  {team.facets.sign_in.map((v) => (
                    <option key={v} value={v}>
                      {SIGN_IN[v].mark} {SIGN_IN[v].word}
                    </option>
                  ))}
                </select>
                <input
                  className="input w-full max-w-xs"
                  type="search"
                  placeholder="Search names"
                  aria-label="Search names in this line"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                />
              </div>
            </div>

            {team.items.length === 0 ? (
              <div className="p-5">
                {qParam || deptParam || levelParam || signInParam || fpParams.length ? (
                  <EmptyState title="No one matches">Try another name or filter.</EmptyState>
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
                        <SortTh label="Name" col="display_name" sort={sort} dir={dir} onSort={onSort} />
                        <SortTh label="Level" col="level" sort={sort} dir={dir} onSort={onSort} />
                        <SortTh label="Job title" col="job_title" sort={sort} dir={dir} onSort={onSort} />
                        <SortTh label="Department" col="department" sort={sort} dir={dir} onSort={onSort} />
                        <th className={TH}>Licences</th>
                        <th className={TH}>Last sign-in</th>
                        <th className={TH}>Devices</th>
                        <th className={TH}>Team</th>
                        {(team.footprint_columns ?? []).map((c) => (
                          <SortTh key={c.key} label={c.label} col={`fp_${c.key}`} sort={sort} dir={dir} onSort={onSort} />
                        ))}
                      </tr>
                      <tr className="normal-case">
                        <td className="px-4 pb-2" colSpan={8}>
                          <span className="text-xs text-slate-500 dark:text-slate-400">Filter footprint columns:</span>
                        </td>
                        {(team.footprint_columns ?? []).map((c) => (
                          <td key={c.key} className="px-4 pb-2">
                            {c.available ? (
                              <select
                                className="input w-auto max-w-[9rem] py-1 text-xs"
                                aria-label={`Filter by ${c.label}`}
                                value={fpOp(c.key)}
                                onChange={(e) => setFp(c.key, e.target.value)}
                              >
                                <option value="">Any</option>
                                {footprintOps(c).map(([v, l]) => (
                                  <option key={v} value={v}>
                                    {l}
                                  </option>
                                ))}
                              </select>
                            ) : (
                              <span className="text-xs text-slate-400 dark:text-slate-500">Not collected</span>
                            )}
                          </td>
                        ))}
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
                          {(team.footprint_columns ?? []).map((c) => (
                            <td key={c.key} className={`${TD} text-slate-600 dark:text-slate-300`}>
                              <FootprintCell column={c} value={m.footprint?.[c.key]} />
                            </td>
                          ))}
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
