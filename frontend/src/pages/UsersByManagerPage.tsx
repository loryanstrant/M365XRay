import { useEffect, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { ManagerList, SignInState, TeamMember, TeamView } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import EmptyState from "../components/EmptyState";
import type { FootprintColumn } from "../api/footprint";
import { FootprintCell, FootprintNotice, GapCards, drillTarget, formatValue } from "../components/Footprint";
import KpiCard from "../components/KpiCard";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { DirectorySummary, DirectoryTools, useDirectoryColumns, useResultStart } from "./DirectoryTools";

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

const MANAGER_COLUMNS = [
  { key: "display_name", header: "Name" },
  { key: "job_title", header: "Job title" },
  { key: "department", header: "Department" },
  { key: "direct_reports", header: "Direct reports" },
];
const TEAM_COLUMNS = [
  { key: "display_name", header: "Name" },
  { key: "department", header: "Department" },
  { key: "level", header: "Level" },
  { key: "sign_in", header: "Last sign-in" },
  { key: "team", header: "Team" },
];

/** The team response includes a bounded device sample even without inventory access. */
function TeamDevices({ member, count }: { member: TeamMember; count: number }) {
  const devices = member.devices ?? [];
  return (
    <details>
      <summary className="cursor-pointer whitespace-nowrap tabular-nums text-brand-700 hover:underline dark:text-brand-300">
        {count.toLocaleString()}
        <span className="sr-only"> devices for {member.display_name || member.user_principal_name || member.id}</span>
      </summary>
      <ul className="mt-2 min-w-40 space-y-1 text-xs">
        {devices.map((d) => (
          <li key={d.id} className="[overflow-wrap:anywhere]">
            {d.display_name || "Unnamed device"}{d.operating_system && ` · ${d.operating_system}`}
          </li>
        ))}
      </ul>
      {devices.length < member.device_count && (
        <p className="muted mt-1 text-xs">Showing {devices.length} of {member.device_count} devices in this view.</p>
      )}
      {!devices.length && <p className="muted mt-1 text-xs">Device details aren’t available in this view.</p>}
    </details>
  );
}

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
  const { columns, chooser, shown, hiddenSort } = useDirectoryColumns(MANAGER_COLUMNS, sort);
  const results = useResultStart(page);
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
    <section className="card min-w-0">
      <div className="p-4 sm:px-5">
        <h2 className="text-lg font-semibold">Choose a manager</h2>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Everyone with at least one direct report in the collected data, A to Z by name.
        </p>
      </div>
      <DirectoryTools
        id="manager"
        search={search}
        setSearch={setSearch}
        placeholder="Search managers"
        filterCount={department ? 1 : 0}
        clear={department || search ? () => { setSearch(""); setDepartment(""); setPage(1); } : undefined}
        chooser={chooser}
        hiddenSort={hiddenSort}
        dir={dir}
      >
        <label className="muted text-xs font-medium">
          Department
          <select
            className="input mt-1"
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
        </label>
      </DirectoryTools>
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
        <>
        <div ref={results} className="overflow-x-auto" role="region" aria-label="Manager results" tabIndex={0}>
          <table className="w-full text-left text-sm" aria-label="Managers">
            <thead className="border-y border-slate-200 bg-slate-50 text-xs uppercase tracking-wide text-slate-500 dark:border-slate-700 dark:bg-slate-900/40 dark:text-slate-400">
              <tr>
                {columns.map((c) => (
                  <SortTh key={c.key} label={c.header} col={c.key} sort={sort} dir={dir} onSort={onSort} right={c.key === "direct_reports"} />
                ))}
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
                  {shown("job_title") && <td className={`${TD} text-slate-600 dark:text-slate-300`}>{m.job_title || "—"}</td>}
                  {shown("department") && <td className={`${TD} text-slate-600 dark:text-slate-300`}>{m.department || "—"}</td>}
                  {shown("direct_reports") && <td className={`${TD} text-right tabular-nums`}>{m.direct_report_count}</td>}
                  <td className={`${TD} text-right`}>
                    <button type="button" className="btn-secondary" onClick={() => onPick(m.id)}>
                      View team
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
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
        </>
      )}
    </section>
  );
}

/** The "direct reports / whole line" switch: two buttons, the pressed one is the current view. */
function LineSwitch({ directOnly, onChange }: { directOnly: boolean; onChange: (direct: boolean) => void }) {
  const base = "px-3 py-1.5 text-sm font-medium first:rounded-l-lg last:rounded-r-lg border border-slate-300 dark:border-slate-600";
  const on = "bg-brand-600 text-white dark:bg-brand-500";
  const off = "bg-white text-slate-700 hover:bg-slate-50 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700";
  return (
    <div role="group" aria-label="Show direct reports or the whole line" className="inline-flex">
      <button type="button" aria-pressed={directOnly} className={`${base} ${directOnly ? on : off}`} onClick={() => onChange(true)}>
        {directOnly ? "● " : "○ "}Direct reports
      </button>
      <button type="button" aria-pressed={!directOnly} className={`${base} -ml-px ${!directOnly ? on : off}`} onClick={() => onChange(false)}>
        {!directOnly ? "● " : "○ "}Whole line
      </button>
    </div>
  );
}

/** Users by manager: the manager picker (adoption) and one line's footprint table. */
export default function UsersByManagerPage() {
  return <TeamLine />;
}

/**
 * One reporting line with its footprint, sorted and filtered on the server. Users by manager shows it for any
 * manager the role may open; My team (`fixed="me"`) shows the signed-in manager's own line, direct reports first.
 */
export function TeamLine({
  fixed,
  defaultDirect = false,
  title = "Users by manager",
  intro = "Pick a manager to see their reporting line and their team's Microsoft 365 footprint, person by person (the same figures as My team and User 360), with team totals under the table. Open a name for the full picture.",
}: {
  fixed?: "me";
  defaultDirect?: boolean;
  title?: string;
  intro?: string;
}) {
  const { user } = useAuth();
  const { demoLoaded } = useDemoStatus();
  const [params, setParams] = useSearchParams();
  const isAdoption = Boolean(user?.is_adoption);
  const isManager = Boolean(user?.is_manager);
  const isAdmin = Boolean(user?.is_admin);

  const manager = fixed ?? (params.get("manager") || (isAdoption ? null : "me"));
  const directParam = params.get("direct");
  const directOnly = directParam === null ? defaultDirect : directParam === "1";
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
  }, [manager, qParam]);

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
  const footprint = team?.footprint_columns ?? [];
  const { chooser, shown, hiddenSort } = useDirectoryColumns([
    ...TEAM_COLUMNS,
    ...footprint.map((c) => ({ key: `fp_${c.key}`, header: c.label })),
  ], sort, { action: "team" });
  const visibleFootprint = footprint.filter((c) => shown(`fp_${c.key}`));
  const filterCount = [deptParam, levelParam, signInParam, ...fpParams].filter(Boolean).length;
  const results = useResultStart(page);

  return (
    <div className="min-w-0 space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold">{title}</h1>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">{intro}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          {!fixed && isAdoption && isManager && manager !== "me" && (
            <button type="button" className="btn-secondary" onClick={() => pick("me")}>
              Your team
            </button>
          )}
          {!fixed && isAdoption && manager && (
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
            {(fixed ? [] : team.chain).map((c) => (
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
            <LineSwitch
              directOnly={directOnly}
              onChange={(d) => update({ direct: d ? "1" : "0", level: null, page: null })}
            />

          </section>

          <DirectorySummary title="Team totals and adoption gaps">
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

          <GapCards summary={team.footprint_summary} />
          </DirectorySummary>
          <FootprintNotice state={team.footprint_state} />

          <section className="card min-w-0 pt-4">
            <DirectoryTools
              id="team"
              search={search}
              setSearch={setSearch}
              placeholder="Search names"
              searchLabel="Search names in this line"
              filterCount={filterCount}
              clear={filterCount || qParam ? () => {
                setSearch("");
                update({ page: null, q: null, department: null, level: null, sign_in: null, fp: null });
              } : undefined}
              status={<h2 className="text-lg font-semibold">
                {directOnly ? "Direct reports" : "Reporting line"} ({team.total.toLocaleString()})
              </h2>}
              chooser={chooser}
              hiddenSort={hiddenSort}
              dir={dir}
            >
              <label className="muted text-xs font-medium">
                Department
                <select
                  className="input mt-1"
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
              </label>
              {!directOnly && (team.facets.levels.length > 1 || levelParam) && (
                <label className="muted text-xs font-medium">
                  Level
                  <select
                    className="input mt-1"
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
                </label>
              )}
              <label className="muted text-xs font-medium">
                Last sign-in
                <select
                  className="input mt-1"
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
              </label>
              {footprint.map((c) => (
                <label key={c.key} className="muted text-xs font-medium">
                  {c.label}
                  <select
                    className="input mt-1"
                    aria-label={`Filter by ${c.label}`}
                    disabled={!c.available && !fpOp(c.key)}
                    value={fpOp(c.key)}
                    onChange={(e) => setFp(c.key, e.target.value)}
                  >
                    <option value="">{c.available ? "Any" : "Not collected"}</option>
                    {footprintOps(c).map(([v, l]) => <option key={v} value={v} disabled={!c.available}>{l}</option>)}
                  </select>
                </label>
              ))}
            </DirectoryTools>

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
                <div ref={results} tabIndex={0} role="region" aria-label="Team results" aria-busy={loading} className={`overflow-x-auto ${loading ? "opacity-60" : ""}`}>
                  <table className="w-full text-left text-sm" aria-label="Team members">
                    <thead className="border-y border-slate-200 bg-slate-50 text-xs uppercase tracking-wide text-slate-500 dark:border-slate-700 dark:bg-slate-900/40 dark:text-slate-400">
                      <tr>
                        <SortTh label="Name" col="display_name" sort={sort} dir={dir} onSort={onSort} />
                        {shown("department") && <SortTh label="Department" col="department" sort={sort} dir={dir} onSort={onSort} />}
                        {shown("level") && <SortTh label="Level" col="level" sort={sort} dir={dir} onSort={onSort} />}
                        {shown("sign_in") && <th className={TH}>Last sign-in</th>}
                        <th className={TH}>Team</th>
                        {visibleFootprint.map((c) => (
                          <SortTh key={c.key} label={c.label} col={`fp_${c.key}`} sort={sort} dir={dir} onSort={onSort} />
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
                          {shown("department") && <td className={`${TD} text-slate-600 dark:text-slate-300`}>{m.department || "—"}</td>}
                          {shown("level") && <td className={`${TD} text-slate-600 dark:text-slate-300`}>
                            {m.level === 1 ? "Direct" : `Level ${m.level}`}
                          </td>}
                          {shown("sign_in") && <td className={`${TD} whitespace-nowrap`}>
                            <span className={SIGN_IN[m.sign_in_state].tone}>
                              <span aria-hidden>{SIGN_IN[m.sign_in_state].mark}</span> {SIGN_IN[m.sign_in_state].word}
                            </span>
                          </td>}
                          <td className={`${TD} whitespace-nowrap`}>
                            {m.direct_report_count > 0 && fixed && isAdoption ? (
                              <Link
                                to={`/managers?manager=${encodeURIComponent(m.id)}&direct=1`}
                                className="text-brand-700 hover:underline dark:text-brand-300"
                              >
                                View team ({m.direct_report_count})
                              </Link>
                            ) : m.direct_report_count > 0 ? (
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
                          {visibleFootprint.map((c) => {
                            const value = m.footprint?.[c.key];
                            return (
                              <td key={c.key} className={`${TD} text-slate-600 dark:text-slate-300`}>
                                {!isAdmin && c.key === "devices" && c.available && typeof value === "number" && value > 0 ? (
                                  <TeamDevices member={m} count={value} />
                                ) : (
                                  <FootprintCell column={c} value={value} to={drillTarget(c.key, m.id, { isAdoption, isAdmin })} />
                                )}
                              </td>
                            );
                          })}
                        </tr>
                      ))}
                    </tbody>
                    {team.footprint_summary?.totals && visibleFootprint.length > 0 && (
                      <tfoot className="border-t-2 border-slate-200 bg-slate-50 font-medium dark:border-slate-700 dark:bg-slate-900/40">
                        <tr>
                          <td className={TD} colSpan={TEAM_COLUMNS.filter((c) => shown(c.key)).length}>
                            Team total
                            <div className="text-xs font-normal text-slate-500 dark:text-slate-400">
                              Whole line, not just this page
                            </div>
                          </td>
                          {visibleFootprint.map((c) => {
                            const v = team.footprint_summary?.totals?.[c.key];
                            return (
                              <td key={c.key} className={`${TD} text-slate-700 dark:text-slate-200`}>
                                {!c.available ? (
                                  <span className="text-xs text-slate-400 dark:text-slate-500">Not collected</span>
                                ) : v === null || v === undefined ? (
                                  <span className="text-slate-400 dark:text-slate-500">—</span>
                                ) : (
                                  <span className="tabular-nums">{formatValue(c, v)}</span>
                                )}
                              </td>
                            );
                          })}
                        </tr>
                      </tfoot>
                    )}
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
