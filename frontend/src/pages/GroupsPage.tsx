import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, ApiError } from "../api/client";
import {
  GROUP_TYPE_LABEL,
  OWNERS_NOT_SUPPORTED_NOTE,
  type GroupFreshness,
  type GroupListResponse,
  type GroupSortKey,
  type GroupType,
  type HubFilterFacet,
} from "../api/groups";
import { getConcern, type ConcernCheck } from "../api/concerns";
import GroupPreview, { activityDate, groupPath, type PreviewGroup } from "../components/GroupPreview";
import InventoryColumns from "../components/InventoryColumns";
import { PreviewLayout } from "../components/InventoryPreview";
import { ACTIVITY_STATE_LOOK } from "../components/GroupActivityState";
import EmptyState from "../components/EmptyState";
import InfoTip from "../components/InfoTip";
import KpiCard from "../components/KpiCard";
import PersonFilterChip from "../components/PersonFilterChip";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { fmtDate, fmtDateTime } from "../lib/format";
import { stateLook } from "../lib/runStatus";

const PAGE_SIZE = 50;
const DEFAULT_COLUMNS = ["name", "visibility", "members", "guests", "last_active"];

// Filters live in the query string so a filtered view is a shareable link.
const FILTER_KEYS = [
  "q",
  "type",
  "team",
  "engage",
  "dynamic",
  "visibility",
  "no_owners",
  "has_guests",
  "hidden_address_list",
  "hidden_outlook",
  "has_description",
  "has_shared_channels",
  "activity_state",
  "hub",
  "concern",
  "owner",
  "sort",
  "dir",
  "page",
] as const;

/** New sorts start in the most useful direction: names A→Z, numbers/dates high→low. */
const DEFAULT_DIR: Record<GroupSortKey, "asc" | "desc"> = {
  display_name: "asc",
  group_type: "asc",
  created: "desc",
  owners: "desc",
  members: "desc",
  guests: "desc",
  visibility: "asc",
  features: "desc",
  hub: "asc",
};

const TYPE_TONE: Record<GroupType, string> = {
  m365: "bg-brand-50 text-brand-700 dark:bg-brand-900/40 dark:text-brand-300",
  security: "bg-slate-100 text-slate-700 dark:bg-slate-700 dark:text-slate-200",
  mail_security: "bg-violet-50 text-violet-700 dark:bg-violet-900/40 dark:text-violet-300",
  distribution: "bg-teal-50 text-teal-700 dark:bg-teal-900/40 dark:text-teal-300",
};

const TYPE_MARK: Record<GroupType, string> = {
  m365: "◆",
  security: "■",
  mail_security: "▣",
  distribution: "✉",
};

export function GroupTypeBadge({ type }: { type: GroupType | string | null | undefined }) {
  if (!type) return <span className="text-slate-400 dark:text-slate-500">—</span>;
  const t = type as GroupType;
  return (
    <span
      className={`inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ${
        TYPE_TONE[t] ?? "bg-slate-100 text-slate-700 dark:bg-slate-700 dark:text-slate-200"
      }`}
    >
      <span aria-hidden>{TYPE_MARK[t] ?? "○"}</span>
      {GROUP_TYPE_LABEL[t] ?? type}
    </span>
  );
}

/** A yes/no cell: a tick and the word, or a dash. */
function YesCell({ on, word }: { on: boolean; word: string }) {
  return on ? (
    <span className="inline-flex items-center gap-1 whitespace-nowrap text-emerald-700 dark:text-emerald-400">
      <span aria-hidden>✓</span>
      {word}
    </span>
  ) : (
    <span className="text-slate-400 dark:text-slate-500" aria-label={`Not ${word.toLowerCase()}`}>
      —
    </span>
  );
}

function count(n: number | null | undefined): string {
  return n === null || n === undefined ? "—" : n.toLocaleString();
}

/** "Collected …" plus the last run's outcome as shape + word. */
export function FreshnessLine({ freshness, what }: { freshness: GroupFreshness | undefined; what: string }) {
  if (!freshness) return null;
  const last = freshness.last_run_status ? stateLook(freshness.last_run_status) : null;
  return (
    <p className="text-xs text-slate-500 dark:text-slate-400">
      {freshness.collected_at ? `Collected ${fmtDateTime(freshness.collected_at)}` : `${what} not collected yet`}
      {last && (
        <>
          {" · Last run "}
          <span className={last.tone}>
            <span aria-hidden>{last.mark}</span> {last.word.toLowerCase()}
          </span>
          {freshness.last_run_at && ` ${fmtDateTime(freshness.last_run_at)}`}
        </>
      )}
    </p>
  );
}

/** Warn when the last run didn't succeed; the figures are from the last good one. */
export function LastRunWarning({ freshness, what }: { freshness: GroupFreshness | undefined; what: string }) {
  const s = freshness?.last_run_status;
  if (!freshness || !(s === "failed" || s === "partial" || s === "skipped")) return null;
  const last = stateLook(s);
  return (
    <EmptyState title={`The last ${what} run: ${last.mark} ${last.word}`}>
      {freshness.last_run_reason ?? "See Run history for details."}
      {freshness.collected_at && " The figures below are from the last successful collection."}
      {freshness.setup_link && (
        <>
          {" "}
          <a href={freshness.setup_link} className="font-semibold underline">
            How to fix it
          </a>
        </>
      )}
    </EmptyState>
  );
}

function TriSelect({
  label,
  value,
  onChange,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
}) {
  return (
    <label className="block text-xs font-medium text-slate-500 dark:text-slate-400">
      {label}
      <select className="input mt-1" value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">Any</option>
        <option value="true">Yes</option>
        <option value="false">No</option>
      </select>
    </label>
  );
}

/**
 * Multi-select hub filter (issue #154): any number of hubs and "No hub", kept in the URL as `hub=id,id,none`.
 * When hubs are not collected it shows the reason instead of an empty list.
 */
function HubFilter({
  facet,
  value,
  onChange,
}: {
  facet: HubFilterFacet | undefined;
  value: string;
  onChange: (v: string) => void;
}) {
  const chosen = value ? value.split(",").filter(Boolean) : [];
  if (!facet) return null;
  if (!facet.available) {
    return (
      <div className="block text-xs font-medium text-slate-500 dark:text-slate-400">
        Hub
        <p className="mt-1 rounded-lg bg-slate-50 px-3 py-2 text-xs font-normal text-slate-500 dark:bg-slate-900/40 dark:text-slate-400">
          {facet.reason}
        </p>
      </div>
    );
  }
  const toggle = (id: string) => {
    const next = chosen.includes(id) ? chosen.filter((c) => c !== id) : [...chosen, id];
    onChange(next.join(","));
  };
  return (
    <details className="relative block text-xs font-medium text-slate-500 dark:text-slate-400">
      <summary className="cursor-pointer list-none">
        Hub
        <span className="input mt-1 block truncate">{chosen.length === 0 ? "Any" : `${chosen.length} selected`}</span>
      </summary>
      <div className="relative z-10 mt-1 max-h-64 overflow-auto rounded-lg border border-slate-200 bg-white p-2 shadow-lg dark:border-slate-600 dark:bg-slate-800">
        {[{ id: "none", name: "No hub", groups: null as number | null }, ...facet.options].map((o) => (
          <label key={o.id} className="flex items-center gap-2 px-1 py-1 text-sm font-normal text-slate-700 dark:text-slate-200">
            <input
              type="checkbox"
              className="h-4 w-4 rounded border-slate-300 dark:border-slate-600"
              checked={chosen.includes(o.id)}
              onChange={() => toggle(o.id)}
            />
            <span className="min-w-0 flex-1 truncate">{o.name}</span>
            {o.groups !== null && <span className="tabular-nums text-slate-400 dark:text-slate-500">{o.groups}</span>}
          </label>
        ))}
      </div>
    </details>
  );
}

interface Col {
  key: string;
  header: string;
  sort?: GroupSortKey;
  align?: "right";
  render: (g: PreviewGroup) => ReactNode;
}

export default function GroupsPage() {
  const { demoLoaded } = useDemoStatus();
  const [params, setParams] = useSearchParams();
  const [data, setData] = useState<GroupListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [forbidden, setForbidden] = useState(false);
  const [panel, setPanel] = useState<"filters" | "columns" | null>(null);
  const [check, setCheck] = useState<ConcernCheck | null>(null);
  const [checkError, setCheckError] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  const results = useRef<HTMLDivElement>(null);

  const get = (k: string) => params.get(k) ?? "";
  const concern = get("concern");
  useEffect(() => {
    setCheck(null);
    setCheckError(false);
    if (!concern || demoLoaded === null) return;
    let live = true;
    getConcern(concern)
      .then((result) => live && setCheck(result))
      .catch(() => live && setCheckError(true));
    return () => { live = false; };
  }, [concern, demoLoaded]);
  const concernTitle = check?.title || concern;
  const sort = (get("sort") || "display_name") as GroupSortKey;
  const dir = (get("dir") || DEFAULT_DIR[sort] || "asc") as "asc" | "desc";
  const page = Math.max(1, Number(get("page")) || 1);

  // Search box is local while typing; it reaches the URL after a pause.
  const [search, setSearch] = useState(get("q"));
  useEffect(() => {
    setSearch(params.get("q") ?? "");
    // Only when the URL changes from outside (back/forward, a shared link).
  }, [params.get("q")]);

  function update(changes: Record<string, string | null>, listChange = true) {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        for (const [k, v] of Object.entries(changes)) {
          if (v === null || v === "") next.delete(k);
          else next.set(k, v);
        }
        if (listChange) {
          if (!("page" in changes)) next.delete("page");
          next.delete("preview");
        }
        return next;
      },
      { replace: true },
    );
  }

  useEffect(() => {
    const t = setTimeout(() => {
      if (search.trim() !== (params.get("q") ?? "")) update({ q: search.trim() || null });
    }, 350);
    return () => clearTimeout(t);
  }, [search, params]);

  const query = useMemo(() => {
    const q = new URLSearchParams();
    for (const k of FILTER_KEYS) {
      const v = params.get(k);
      if (v) q.set(k, v);
    }
    q.set("sort", sort);
    q.set("dir", dir);
    q.set("page", String(page));
    q.set("page_size", String(PAGE_SIZE));
    return q.toString();
  }, [params, sort, dir, page]);

  useEffect(() => {
    if (demoLoaded === null) return;
    const controller = new AbortController();
    const { signal } = controller;
    setLoading(true);
    setForbidden(false);
    setError(null);
    api<GroupListResponse>(`/inventory/groups?${query}`, { signal })
      .then((d) => {
        if (signal.aborted) return;
        setData(d);
        if (results.current) results.current.scrollTop = 0;
      })
      .catch((e) => {
        if (signal.aborted) return;
        if (e instanceof ApiError && e.status === 403) {
          setData(null);
          setForbidden(true);
        }
        else setError(e instanceof Error ? e.message : "Couldn't load groups");
      })
      .finally(() => !signal.aborted && setLoading(false));
    return () => controller.abort();
  }, [query, demoLoaded]);

  const summary = data?.summary;
  const fresh = data?.freshness;
  const total = data?.total ?? 0;
  const from = total === 0 ? 0 : (page - 1) * PAGE_SIZE + 1;
  const to = Math.min(total, page * PAGE_SIZE);
  const lastPage = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const anyFilter = FILTER_KEYS.some((k) => !["sort", "dir", "page"].includes(k) && params.get(k));
  const filterCount = FILTER_KEYS.filter((k) => !["q", "owner", "concern", "sort", "dir", "page"].includes(k) && get(k)).length;
  const selected = !loading && !error ? data?.items.find((row) => row.id === get("preview")) : undefined;
  const visible = get("columns") ? get("columns").split(",") : DEFAULT_COLUMNS;

  function preview(id: string) {
    if (loading || error) return;
    update({ preview: id === selected?.id ? null : id }, false);
  }

  function clearFilters() {
    setSearch("");
    update(Object.fromEntries(FILTER_KEYS.filter((k) => k !== "sort" && k !== "dir").map((k) => [k, null])));
  }

  function onSort(key: GroupSortKey) {
    if (key === sort) update({ sort: key, dir: dir === "asc" ? "desc" : "asc" });
    else update({ sort: key, dir: DEFAULT_DIR[key] });
  }

  const allColumns: Col[] = [
    {
      key: "name",
      header: "Name",
      sort: "display_name",
      render: (g) => (
        <div className="w-0 min-w-full">
          <button
            ref={selected?.id === g.id ? trigger : undefined}
            type="button"
            aria-expanded={selected?.id === g.id}
            aria-controls={selected?.id === g.id ? "group-preview" : undefined}
            disabled={loading || !!error}
            onClick={() => preview(g.id)}
            title={g.display_name || g.mail || undefined}
            className="block w-full scroll-mt-12 truncate rounded text-left font-semibold text-brand-700 hover:underline dark:text-brand-300"
          >
            <span className="sr-only">Preview </span>{g.display_name || g.mail || "(No name)"}
          </button>
          {g.mail && g.display_name && !selected && (
            <div className="truncate text-xs text-slate-500 dark:text-slate-400" title={g.mail}>
              {g.mail}
            </div>
          )}
        </div>
      ),
    },
    { key: "type", header: "Type", sort: "group_type", render: (g) => <GroupTypeBadge type={g.group_type} /> },
    {
      // Team, Viva Engage and Dynamic as one column of ticked words: three
      // mostly-empty columns made the table wider than the page.
      key: "features",
      header: "Team · Engage · Dynamic",
      sort: "features",
      render: (g) =>
        g.is_team || g.is_viva_engage || g.is_dynamic ? (
          <div className="flex flex-wrap gap-x-3 gap-y-1">
            {g.is_team && <YesCell on word="Team" />}
            {g.is_viva_engage && <YesCell on word="Viva Engage" />}
            {g.is_dynamic && <YesCell on word="Dynamic" />}
          </div>
        ) : (
          <span className="text-slate-300 dark:text-slate-600">—</span>
        ),
    },
    {
      key: "visibility",
      header: "Visibility",
      sort: "visibility",
      render: (g) => <span className="whitespace-nowrap">{visibilityLabel(g.visibility)}</span>,
    },
    {
      key: "owners",
      header: "Owners",
      sort: "owners",
      align: "right",
      render: (g) =>
        !g.owners_supported ? (
          <span className="inline-flex items-center whitespace-nowrap text-slate-400 dark:text-slate-500">
            n/a
            <InfoTip label="Why owners aren't shown">{OWNERS_NOT_SUPPORTED_NOTE}</InfoTip>
          </span>
        ) : g.owner_count === 0 ? (
          <span className="inline-flex items-center gap-1 whitespace-nowrap text-amber-700 dark:text-amber-400">
            <span aria-hidden>▲</span>0 · none
          </span>
        ) : (
          count(g.owner_count)
        ),
    },
    {
      key: "hub",
      header: "Hub",
      sort: "hub",
      render: (g) =>
        g.hub ? (
          <span className="whitespace-nowrap" title="The hub the group's SharePoint site belongs to">
            {g.hub.name}
          </span>
        ) : (
          <span className="text-slate-400 dark:text-slate-500">—</span>
        ),
    },
    { key: "members", header: "Members", sort: "members", align: "right", render: (g) => count(g.member_count) },
    { key: "guests", header: "Guests", sort: "guests", align: "right", render: (g) => count(g.guest_count) },
    {
      // The groups API supplies this date but does not accept it as a sort key.
      key: "last_active",
      header: "Last active",
      align: "right",
      render: (g) => (
        <span className="whitespace-nowrap" title={g.activity_reason || undefined}>
          {activityDate(g.last_activity_at, true)}
        </span>
      ),
    },
    {
      key: "created",
      header: "Created",
      sort: "created",
      align: "right",
      render: (g) => <span className="whitespace-nowrap">{fmtDate(g.created_date_time)}</span>,
    },
  ];
  const columns = allColumns.filter((c) => c.key === "name" || visible.includes(c.key));
  const hiddenSort = !columns.some((c) => c.sort === sort) && allColumns.find((c) => c.sort === sort);

  return (
    <div className="min-w-0 space-y-5">
      {concern && (
        <nav aria-label="Concern" className="muted flex flex-wrap items-center gap-x-4 gap-y-1 text-sm font-medium">
          <Link
            to={`/concerns?check=${encodeURIComponent(concern)}`}
            className="text-brand-700 hover:underline dark:text-brand-300"
          >
            <span aria-hidden>← </span><span className="sr-only">Back to </span>Concerns
          </Link>
          <span aria-hidden>›</span>
          <span className="[overflow-wrap:anywhere]">{concernTitle}</span>
          {check && <InfoTip label="Concern rule">{check.severity} severity · {check.rule}</InfoTip>}
          {checkError && <span role="status">Couldn’t load concern details.</span>}
          {!summary?.total && <button className="btn-secondary" type="button" onClick={() => update({ concern: null })}>Clear filter</button>}
        </nav>
      )}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-bold">Groups &amp; Teams</h1>
        <Link to="/group-activity" className="btn-secondary inline-flex items-center gap-3">
          <svg aria-hidden width="17" height="17" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.5">
            <path d="M2 2v16h16M5 13l5-6 3 3 5-7m-5 0h5v5" />
          </svg>
          Group activity
        </Link>
      </div>

      <PersonFilterChip param="owner" what="groups they own" />

      {error && (
        <div role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">
          {error}
          {anyFilter && <button type="button" className="ml-3 underline" onClick={clearFilters}>Clear filters</button>}
        </div>
      )}

      {forbidden && (
        <EmptyState title="Organisation-wide views aren't included in your access">
          Ask your administrator if you need the groups inventory.
        </EmptyState>
      )}

      {data && summary && summary.total === 0 && (
        <EmptyState title="No groups collected yet">
          This page fills in once the Groups collector has run. An administrator can run it from{" "}
          <Link to="/run-history" className="font-semibold underline">
            Run history
          </Link>{" "}
          or{" "}
          <Link to="/settings" className="font-semibold underline">
            Settings
          </Link>
          .
          {fresh?.last_run_status && fresh.last_run_reason && (
            <span className="mt-2 block">
              Last run: <span aria-hidden>{stateLook(fresh.last_run_status).mark}</span>{" "}
              {stateLook(fresh.last_run_status).word} — {fresh.last_run_reason}
            </span>
          )}
        </EmptyState>
      )}

      {data && summary && summary.total > 0 && (
        <>
          <LastRunWarning freshness={fresh} what="Groups" />

          <PreviewLayout preview={selected && (
            <GroupPreview
              key={selected.id}
              row={selected}
              visibility={selected.visibility ? visibilityLabel(selected.visibility) : "Visibility not set"}
              returnFocus={trigger}
              onClose={() => update({ preview: null }, false)}
            />
          )}>
          <section className="card min-w-0" aria-label="Group results">
            <div className="space-y-4 p-4 sm:p-5">
              <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
                {concern && (
                  <button
                    type="button"
                    aria-label={`Remove filter: ${concernTitle}`}
                    className="inline-flex max-w-full items-center gap-3 rounded-lg bg-brand-100 px-3 py-1 text-left text-xs font-semibold text-brand-800 hover:bg-brand-200 dark:bg-brand-900/70 dark:text-brand-200 dark:hover:bg-brand-800"
                    onClick={() => update({ concern: null })}
                  >
                    <span className="[overflow-wrap:anywhere]">{concernTitle}</span><span aria-hidden>×</span>
                  </button>
                )}
                <span className="muted tabular-nums" role="status">
                  {anyFilter && `${count(total)} of `}{count(summary.total)} groups
                </span>
                {anyFilter && (
                  <button type="button" className="ml-auto font-semibold text-brand-700 hover:underline dark:text-brand-300" onClick={clearFilters}>
                    {concern && !filterCount && !get("owner") && !get("q") ? "Clear filter" : "Clear filters"}
                  </button>
                )}
              </div>
              <div className="flex flex-wrap items-center gap-2 sm:gap-3">
                <label className="relative min-w-0 basis-full sm:flex-1">
                  <span className="sr-only">Search groups by name or email address</span>
                  <svg aria-hidden width="17" height="17" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.5" className="muted pointer-events-none absolute left-3 top-2.5">
                    <circle cx="8" cy="8" r="6" /><path d="m13 13 5 5" />
                  </svg>
                  <input
                    type="search"
                    className="input pl-9"
                    placeholder={anyFilter ? "Search these groups" : "Search groups"}
                    value={search}
                    maxLength={200}
                    onChange={(e) => setSearch(e.target.value)}
                  />
                </label>
                {(["filters", "columns"] as const).map((key) => (
                  <button
                    key={key}
                    type="button"
                    aria-expanded={panel === key}
                    aria-controls={`group-${key}`}
                    className="btn-secondary inline-flex flex-auto items-center justify-center gap-2 px-3 aria-expanded:bg-slate-100 sm:flex-initial dark:aria-expanded:bg-slate-700"
                    onClick={() => setPanel(panel === key ? null : key)}
                  >
                    <svg aria-hidden width="16" height="16" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.6">
                      <path d={key === "filters" ? "M2 3h16l-6.5 8v6l-3-1v-5Z" : "M2 3h16v14H2ZM7 3v14m6-14v14"} />
                    </svg>
                    {key === "filters" ? `Filters${filterCount ? ` (${filterCount})` : ""}` : "Columns"}
                  </button>
                ))}
              </div>
              {hiddenSort && <p className="muted text-xs">Sorted by {hiddenSort.header} {dir === "asc" ? "↑" : "↓"}</p>}
            </div>
            <div hidden={panel !== "columns"} id="group-columns">
              <InventoryColumns
                columns={allColumns}
                required="name"
                visible={columns.map((c) => c.key)}
                onChange={(keys) => update({ columns: keys?.join(",") ?? null }, false)}
              />
            </div>
            <div
              id="group-filters"
              className={`${panel === "filters" ? "grid" : "hidden"} grid-cols-[repeat(auto-fit,minmax(min(100%,10rem),1fr))] gap-3 px-4 pb-5 sm:px-5`}
            >
              <label className="block text-xs font-medium text-slate-500 dark:text-slate-400">
                Type
                <select className="input mt-1" value={get("type")} onChange={(e) => update({ type: e.target.value })}>
                  <option value="">Any</option>
                  {(Object.keys(GROUP_TYPE_LABEL) as GroupType[]).map((t) => (
                    <option key={t} value={t}>
                      {GROUP_TYPE_LABEL[t]}
                    </option>
                  ))}
                </select>
              </label>
              <TriSelect label="Team" value={get("team")} onChange={(v) => update({ team: v })} />
              <TriSelect label="Viva Engage" value={get("engage")} onChange={(v) => update({ engage: v })} />
              <TriSelect label="Dynamic" value={get("dynamic")} onChange={(v) => update({ dynamic: v })} />
              <label className="muted block text-xs font-medium">
                Activity
                <select className="input mt-1" value={get("activity_state")} onChange={(e) => update({ activity_state: e.target.value })}>
                  <option value="">Any</option>
                  {Object.entries(ACTIVITY_STATE_LOOK).map(([key, { word }]) => <option key={key} value={key}>{word}</option>)}
                </select>
              </label>
              <label className="block text-xs font-medium text-slate-500 dark:text-slate-400">
                Visibility
                <select
                  className="input mt-1"
                  value={get("visibility")}
                  onChange={(e) => update({ visibility: e.target.value })}
                >
                  <option value="">Any</option>
                  <option value="Public">Public</option>
                  <option value="Private">Private</option>
                  <option value="HiddenMembership">Hidden membership</option>
                </select>
              </label>
              <TriSelect
                label="Hidden from address list"
                value={get("hidden_address_list")}
                onChange={(v) => update({ hidden_address_list: v })}
              />
              <TriSelect
                label="Hidden from Outlook"
                value={get("hidden_outlook")}
                onChange={(v) => update({ hidden_outlook: v })}
              />
              <TriSelect
                label="Has a description"
                value={get("has_description")}
                onChange={(v) => update({ has_description: v })}
              />
              <TriSelect
                label="Has shared channels"
                value={get("has_shared_channels")}
                onChange={(v) => update({ has_shared_channels: v })}
              />
              <HubFilter facet={data.hub_filter} value={get("hub")} onChange={(v) => update({ hub: v })} />
              <div className="flex flex-col justify-end gap-1.5 pb-1 text-sm text-slate-700 dark:text-slate-200">
                <label className="inline-flex items-center gap-2">
                  <input
                    type="checkbox"
                    className="h-4 w-4 rounded border-slate-300 dark:border-slate-600"
                    checked={get("no_owners") === "true"}
                    onChange={(e) => update({ no_owners: e.target.checked ? "true" : null })}
                  />
                  No owners
                </label>
                <label className="inline-flex items-center gap-2">
                  <input
                    type="checkbox"
                    className="h-4 w-4 rounded border-slate-300 dark:border-slate-600"
                    checked={get("has_guests") === "true"}
                    onChange={(e) => update({ has_guests: e.target.checked ? "true" : null })}
                  />
                  Contains guests
                </label>
              </div>
            </div>

            <div
              ref={results}
              className={`max-h-[clamp(18rem,54dvh,38rem)] overflow-auto ${loading ? "opacity-60" : ""}`}
              aria-busy={loading}
              aria-label="Groups"
              role="region"
              tabIndex={0}
            >
              <table className="w-full text-sm" aria-label="Groups and Teams">
                <thead className="sticky top-0 z-10">
                  <tr className="bg-slate-100 text-xs text-slate-600 dark:bg-slate-700 dark:text-slate-200">
                    {columns.map((c) => {
                      const active = c.sort === sort;
                      return (
                        <th
                          key={c.key}
                          scope="col"
                          aria-sort={active ? (dir === "asc" ? "ascending" : "descending") : undefined}
                          className={`whitespace-nowrap px-2 py-3 font-semibold first:pl-5 ${c.align === "right" ? "text-right" : "text-left"}`}
                        >
                          {c.sort ? (
                            <button
                              type="button"
                              onClick={() => onSort(c.sort!)}
                              className={`inline-flex items-center gap-1 hover:underline ${
                                c.align === "right" ? "flex-row-reverse" : ""
                              } ${active ? "text-brand-700 dark:text-brand-200" : ""}`}
                            >
                              <span>{c.header}</span>
                              <SortIcon state={active ? dir : "none"} />
                            </button>
                          ) : (
                            <span>{c.header}</span>
                          )}
                        </th>
                      );
                    })}
                    <th scope="col"><span className="sr-only">Full details</span></th>
                  </tr>
                </thead>
                <tbody>
                  {data.items.length === 0 ? (
                    <tr>
                      <td colSpan={columns.length + 1} className="muted px-5 py-6 text-center">
                        No groups match these filters.
                      </td>
                    </tr>
                  ) : (
                    data.items.map((g) => (
                      <tr
                        key={g.id}
                        onClick={(event) => {
                          if (!(event.target as Element).closest("a, button, [role=tooltip]")) preview(g.id);
                        }}
                        className={`cursor-pointer border-b border-slate-200 dark:border-slate-700 ${
                          g.id === selected?.id
                            ? "bg-brand-100 shadow-[inset_3px_0_0_currentColor] text-brand-600 dark:bg-brand-900/70 dark:text-brand-300"
                            : "hover:bg-slate-50 dark:hover:bg-slate-700/60"
                        }`}
                      >
                        {columns.map((c) => (
                          <td
                            key={c.key}
                            className={`px-2 py-2.5 align-middle text-slate-800 first:w-full first:min-w-[10rem] first:pl-5 dark:text-slate-100 ${
                              c.align === "right" ? "text-right tabular-nums" : ""
                            }`}
                          >
                            {c.render(g)}
                          </td>
                        ))}
                        <td className="pr-2">
                          <Link
                            className="muted grid h-9 w-8 place-items-center rounded text-xl hover:bg-brand-50 hover:text-brand-700 dark:hover:bg-brand-800 dark:hover:text-brand-200"
                            to={groupPath(g.id)}
                            aria-label={`Open full details for ${g.display_name || g.mail || g.id}`}
                            title="Open full group details"
                          >
                            <span aria-hidden>›</span>
                          </Link>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 px-5 py-3 dark:border-slate-700">
              <span className="text-sm tabular-nums text-slate-500 dark:text-slate-400">
                {total === 0 ? "0 groups" : `${from.toLocaleString()}–${to.toLocaleString()} of ${total.toLocaleString()} groups`}
              </span>
              <div className="flex gap-2">
                <button
                  type="button"
                  className="btn-secondary px-3 py-1.5"
                  disabled={page <= 1 || loading}
                  onClick={() => update({ page: page - 1 > 1 ? String(page - 1) : null })}
                >
                  ‹ Previous
                </button>
                <button
                  type="button"
                  className="btn-secondary px-3 py-1.5"
                  disabled={page >= lastPage || loading}
                  onClick={() => update({ page: String(page + 1) })}
                >
                  Next ›
                </button>
              </div>
            </div>
          </section>
          </PreviewLayout>

          <FreshnessLine freshness={fresh} what="Groups" />
          <details>
            <summary className="muted cursor-pointer text-sm font-medium">Tenant group totals</summary>
            <div className="mt-3 grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-5 2xl:grid-cols-9">
              <KpiCard label="Groups" value={summary.total.toLocaleString()} info="Every group currently in the tenant." />
              <KpiCard
                label="Microsoft 365"
                value={summary.m365.toLocaleString()}
                info="Microsoft 365 (Unified) groups: the groups behind Teams, Viva Engage communities, Planner and shared mailboxes."
              />
              <KpiCard label="Security" value={summary.security.toLocaleString()} info="Security groups that aren't mail-enabled." />
              <KpiCard label="Distribution" value={summary.distribution.toLocaleString()} info="Distribution lists, managed in Exchange." />
              <KpiCard
                label="Mail-enabled security"
                value={summary.mail_security.toLocaleString()}
                info="Security groups that also have an email address. Managed in Exchange."
              />
              <KpiCard label="Teams" value={summary.teams.toLocaleString()} info="Microsoft 365 groups with a team in Microsoft Teams." />
              <KpiCard
                label="Viva Engage"
                value={summary.engage.toLocaleString()}
                info="Microsoft 365 groups that are Viva Engage (Yammer) communities."
              />
              <KpiCard
                label="Dynamic"
                value={summary.dynamic.toLocaleString()}
                info="Groups whose membership comes from a rule rather than being assigned."
              />
              <KpiCard
                label="No owners"
                value={summary.no_owners.toLocaleString()}
                hint={summary.no_owners > 0 ? "▲ Needs an owner" : undefined}
                info={`Microsoft 365 and security groups with no owner, so nobody is accountable for them. ${OWNERS_NOT_SUPPORTED_NOTE}`}
              />
            </div>
          </details>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Owners show as n/a for distribution and mail-enabled security groups. {OWNERS_NOT_SUPPORTED_NOTE}
          </p>
        </>
      )}

      {!data && loading && !error && !forbidden && (
        <div role="status" className="text-sm text-slate-500 dark:text-slate-400">Loading…</div>
      )}
    </div>
  );
}

export function visibilityLabel(v: string | null | undefined): string {
  if (!v) return "—";
  if (v === "HiddenMembership") return "Hidden membership";
  return v.charAt(0).toUpperCase() + v.slice(1);
}

function SortIcon({ state }: { state: "asc" | "desc" | "none" }) {
  const activeCls = "text-brand-600 dark:text-brand-400";
  const idleCls = "text-slate-300 dark:text-slate-600";
  return (
    <span className="inline-flex flex-col text-[8px] leading-[8px]" aria-hidden>
      <span className={state === "asc" ? activeCls : idleCls}>▲</span>
      <span className={state === "desc" ? activeCls : idleCls}>▼</span>
    </span>
  );
}
