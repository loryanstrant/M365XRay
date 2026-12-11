import { useEffect, useRef, useState, type ReactNode } from "react";
import { api } from "../api/client";

// A server-paged list: text search, a drop-down per low-cardinality column, click-to-sort
// headers, paging. Sorting and filtering happen on the server (AGENTS.md → "Every table").

export interface ServerColumn<T> {
  key: string;
  header: string;
  /** The server's sort key. Omit for a column that can't be sorted. */
  sort?: string;
  /** First click direction. Text starts A to Z; numbers and dates start high to low. */
  firstDir?: "asc" | "desc";
  render: (row: T) => ReactNode;
}

export interface ServerFilter {
  key: string;
  label: string;
  options: [string, string][];
}

interface Props<T> {
  endpoint: string;
  columns: ServerColumn<T>[];
  filters: ServerFilter[];
  searchPlaceholder: string;
  rowKey: (row: T) => string;
  defaultSort: string;
  emptyMessage: string;
  pageSize?: number;
  /** Changes when the data behind the list may have (e.g. demo data loaded). */
  refreshKey?: unknown;
  /** Each response, so the page can show freshness and availability notes. */
  onData?: (data: { total: number } & Record<string, unknown>) => void;
  /** A filter to apply from outside (a KPI card), as key/value pairs. */
  external?: Record<string, string>;
  onClear?: () => void;
  /** Concerns check id: the list returns only the objects failing it. */
  concern?: string | null;
  /** Called when the drop-down filters change, so a page can keep them in the URL (drill-through links). */
  onValuesChange?: (values: Record<string, string>) => void;
}

export default function ServerList<T>({
  endpoint,
  columns,
  filters,
  searchPlaceholder,
  rowKey,
  defaultSort,
  emptyMessage,
  pageSize = 50,
  refreshKey,
  onData,
  external,
  onClear,
  concern,
  onValuesChange,
}: Props<T>) {
  const [query, setQuery] = useState("");
  const [q, setQ] = useState("");
  // Start from the outside filters (a drill-through link), so the first request is already filtered.
  const [values, setValues] = useState<Record<string, string>>(() => ({ ...external }));
  const onValuesChangeRef = useRef(onValuesChange);
  onValuesChangeRef.current = onValuesChange;
  useEffect(() => {
    onValuesChangeRef.current?.(values);
  }, [values]);
  const [sort, setSort] = useState<{ key: string; dir: "asc" | "desc" }>({ key: defaultSort, dir: "asc" });
  const [page, setPage] = useState(1);
  const [rows, setRows] = useState<T[] | null>(null);
  const [total, setTotal] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const onDataRef = useRef(onData);
  onDataRef.current = onData;

  useEffect(() => {
    const t = setTimeout(() => setQ(query), 300);
    return () => clearTimeout(t);
  }, [query]);

  // A KPI card sets filters from outside.
  useEffect(() => {
    if (external) setValues((v) => ({ ...v, ...external }));
  }, [external]);

  useEffect(() => setPage(1), [q, values, sort, concern]);

  useEffect(() => {
    let live = true;
    const params = new URLSearchParams();
    if (q) params.set("q", q);
    for (const [k, v] of Object.entries(values)) if (v) params.set(k, v);
    if (concern) params.set("concern", concern);
    params.set("sort", sort.key);
    params.set("order", sort.dir);
    params.set("page", String(page));
    params.set("page_size", String(pageSize));
    api<{ items: T[]; total: number } & Record<string, unknown>>(`${endpoint}?${params}`)
      .then((d) => {
        if (!live) return;
        setRows(d.items);
        setTotal(d.total);
        setError(null);
        onDataRef.current?.(d);
      })
      .catch((e) => live && setError(e instanceof Error ? e.message : "Couldn't load the list"));
    return () => {
      live = false;
    };
  }, [endpoint, q, values, sort, page, pageSize, refreshKey, concern]);

  const pages = Math.max(1, Math.ceil(total / pageSize));
  const active = q !== "" || Object.values(values).some(Boolean);

  return (
    <div>
      <div className="flex flex-wrap items-end gap-3 px-5 pb-4">
        <label className="text-xs text-slate-500 dark:text-slate-400">
          Search
          <input className="input mt-1 block w-56" value={query} placeholder={searchPlaceholder} onChange={(e) => setQuery(e.target.value)} />
        </label>
        {filters.map((f) => (
          <label key={f.key} className="text-xs text-slate-500 dark:text-slate-400">
            {f.label}
            <select
              className="input mt-1 block max-w-[14rem]"
              value={values[f.key] ?? ""}
              onChange={(e) => setValues((v) => ({ ...v, [f.key]: e.target.value }))}
            >
              <option value="">All</option>
              {f.options.map(([v, l]) => (
                <option key={v} value={v}>
                  {l}
                </option>
              ))}
            </select>
          </label>
        ))}
        {active && (
          <button
            type="button"
            className="btn-secondary"
            onClick={() => {
              setQuery("");
              setQ("");
              setValues({});
              onClear?.();
            }}
          >
            Clear filters
          </button>
        )}
      </div>
      {error && <p className="px-5 text-sm text-red-700 dark:text-red-400">{error}</p>}
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="border-y border-slate-200 bg-slate-50 text-xs uppercase tracking-wide text-slate-500 dark:border-slate-700 dark:bg-slate-800/60 dark:text-slate-400">
            <tr>
              {columns.map((c) => (
                <th key={c.key} scope="col" className="px-3 py-2 text-left">
                  {c.sort ? (
                    <button
                      type="button"
                      className="inline-flex items-center gap-1 font-semibold hover:text-slate-900 dark:hover:text-white"
                      onClick={() =>
                        setSort((s) =>
                          s.key === c.sort
                            ? { key: c.sort!, dir: s.dir === "asc" ? "desc" : "asc" }
                            : { key: c.sort!, dir: c.firstDir ?? "asc" },
                        )
                      }
                    >
                      {c.header}
                      <span aria-hidden className="text-slate-400">
                        {sort.key === c.sort ? (sort.dir === "asc" ? "▲" : "▼") : "↕"}
                      </span>
                      <span className="sr-only">
                        {sort.key === c.sort ? (sort.dir === "asc" ? "sorted ascending" : "sorted descending") : "sort"}
                      </span>
                    </button>
                  ) : (
                    <span className="font-semibold">{c.header}</span>
                  )}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 dark:divide-slate-700/60">
            {rows?.length === 0 && (
              <tr>
                <td colSpan={columns.length} className="px-3 py-6 text-center text-slate-500 dark:text-slate-400">
                  {active ? "Nothing matches these filters." : emptyMessage}
                </td>
              </tr>
            )}
            {rows?.map((r) => (
              <tr key={rowKey(r)} className="align-top hover:bg-slate-50 dark:hover:bg-slate-800/50">
                {columns.map((c) => (
                  <td key={c.key} className="px-3 py-2">
                    {c.render(r)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {total > pageSize && (
        <div className="flex items-center justify-between gap-3 px-5 pt-4 text-sm text-slate-500 dark:text-slate-400">
          <span>
            Page {page} of {pages} · {total.toLocaleString()} rows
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
    </div>
  );
}
