import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";

// THE table component. AGENTS.md "Every table" rule: every table is sorted
// alphabetically by default, offers column sorting, and offers filtering. New
// pages should use this rather than a hand-written <table>:
//
//   <DataTable columns={cols} rows={rows} getRowKey={(r) => r.id} />
//
// With no further props it sorts by the first text column A-Z (set
// `initialSort` to override, e.g. newest first for a log), makes every
// sortable header clickable, and shows a filter bar: a text search across all
// columns plus a drop-down for each column marked `filter: "select"` (type,
// state, ...). Pass `toolbar={false}` only for a table that is genuinely a
// fixed two-row summary. Rows paged on the server (Users, Groups, Devices,
// Guests, Managers) cannot use this: they send `sort`/`order` and filter
// parameters to the API instead; follow the same defaults.
//
// A reusable, type-aware sortable table. Every column can be sorted in both
// directions according to its type: text sorts alphabetically, number sorts
// numerically, and date sorts chronologically (newest/oldest). Empty values
// (null / undefined / "") always sort to the bottom regardless of direction.
//
// Tables of people or other long lists can also opt into a row of per-column
// filter boxes by passing `filterable`. It is opt-in rather than automatic
// because most tables here are short summaries where a filter row is noise —
// but a directory of a few thousand users is unusable without one.

export type ColumnType = "text" | "number" | "date";
export type SortDir = "asc" | "desc";

export interface Column<Row> {
  key: string;
  header: string;
  /** Value type — drives the sort comparator. Defaults to "text". */
  type?: ColumnType;
  /** Raw value used for sorting. Omit to make the column non-sortable. */
  accessor?: (row: Row) => string | number | null | undefined;
  /** Custom cell content. Defaults to the accessor value ("—" when empty). */
  render?: (row: Row) => ReactNode;
  align?: "left" | "right" | "center";
  /** Force-disable sorting even when an accessor is present. */
  sortable?: boolean;
  /** Extra classes for the body cell. */
  className?: string;
  /** Long text (a brief, a title): the column takes whatever width the others
   *  leave and its content truncates, instead of pushing the table wider than
   *  its card. Render the content with `block truncate` (or `min-w-0` flex). */
  fill?: boolean;
  /** With several fill columns, each one's share of the spare width as a
   *  Tailwind width class (e.g. "w-1/4"). Defaults to all of it. */
  fillShare?: string;
  /** Exclude this column from the filter row (only relevant when the table
   *  is filterable). Defaults to filterable when the column has an accessor. */
  filterable?: boolean;
  /** "select": filter from a drop-down of the column's values instead of
   *  typing. Suits columns with a short list of repeated values. */
  filter?: "text" | "select";
  /** Pair two adjacent values visually while keeping both headers sortable. */
  pairWith?: string;
}

/** Drop-down value meaning "the column is empty". */
const NOT_SET = "\u0000not-set";

// w-0 + min-w-full: the box fills its column but never sets the column's
// width. A drop-down otherwise sizes itself to its longest option.
const FILTER_CLASS =
  "w-0 min-w-full rounded border border-slate-200 bg-white px-2 py-1 text-xs font-normal normal-case tracking-normal text-slate-700 outline-none focus:border-brand-400 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-200";

export interface SortState {
  key: string;
  dir: SortDir;
}

interface Props<Row> {
  columns: Column<Row>[];
  rows: Row[];
  getRowKey: (row: Row, index: number) => string | number;
  initialSort?: SortState;
  emptyMessage?: string;
  rowClassName?: (row: Row) => string;
  onRowClick?: (row: Row) => void;
  /** When set, the table body scrolls within this height and the header sticks
   * to the top — keeps long tables from pushing the page scrollbar away.
   *
   * A number is pixels; a string is any CSS length, which is the useful form.
   * A fixed pixel cap hides rows behind an inner scrollbar even when the
   * viewport has room to show them — on a run log that means a failed run can
   * sit below an invisible fold on a page that is otherwise half empty. Prefer
   * a viewport-relative value, with a floor: a bare calc() goes negative on a
   * short window and a negative max-height clamps to zero, collapsing the
   * table entirely. */
  maxBodyHeight?: number | string;
  /** Show a per-column filter row, and a "N of M rows" count beneath. */
  filterable?: boolean;
  /** The filter bar: text search plus a drop-down per `filter: "select"`
   *  column. On by default (the "Every table" rule); `false` to hide it. */
  toolbar?: boolean;
  /** Placeholder for the search box, e.g. "Search collectors". */
  searchPlaceholder?: string;
  /** Skip the alphabetical default (rows stay in the order given). Only for
   *  tables whose order is meaningful, e.g. a ranked list. */
  keepOrder?: boolean;
  /** Denser toolbar, sentence-case headers and rows for narrow inventory views. */
  compact?: boolean;
  /** Opt in to a local visibility picker. Hidden values remain searchable. */
  columnPicker?: { initiallyHidden: string[]; fixed: string[] };
  footer?: (visible: number, total: number) => ReactNode;
}

function isEmpty(v: string | number | null | undefined): boolean {
  return v === null || v === undefined || v === "";
}

function compareValues(
  a: string | number,
  b: string | number,
  type: ColumnType,
): number {
  if (type === "number") return Number(a) - Number(b);
  if (type === "date") return Date.parse(String(a)) - Date.parse(String(b));
  return String(a).localeCompare(String(b), undefined, {
    numeric: true,
    sensitivity: "base",
  });
}

// New columns start in the most useful direction: text A→Z, numbers/dates
// high→low (largest / newest first).
function defaultDir(type: ColumnType): SortDir {
  return type === "text" ? "asc" : "desc";
}

function defaultDisplay(v: string | number | null | undefined): ReactNode {
  return isEmpty(v) ? "—" : v;
}

export default function DataTable<Row>({
  columns,
  rows,
  getRowKey,
  initialSort,
  emptyMessage = "No data yet.",
  rowClassName,
  onRowClick,
  maxBodyHeight,
  filterable = false,
  toolbar = true,
  searchPlaceholder = "Search",
  keepOrder = false,
  compact = false,
  columnPicker,
  footer,
}: Props<Row>) {
  // Default order: the first sortable text column, A to Z.
  const defaultSort: SortState | null = (() => {
    if (initialSort) return initialSort;
    if (keepOrder) return null;
    const col = columns.find((c) => c.accessor && c.sortable !== false && (c.type ?? "text") === "text");
    return col ? { key: col.key, dir: "asc" } : null;
  })();
  const [sort, setSort] = useState<SortState | null>(defaultSort);
  const [filters, setFilters] = useState<Record<string, string>>({});
  const [search, setSearch] = useState("");
  const [hidden, setHidden] = useState(columnPicker?.initiallyHidden ?? []);
  const visible = columnPicker ? columns.filter((c) => !hidden.includes(c.key)) : columns;
  function changeColumns(next: string[]) {
    setHidden(next);
    if (sort && next.includes(sort.key)) setSort(defaultSort);
  }
  const showBar = toolbar || filterable;
  // Keep active filters accessible even after hiding their column.
  const selectCols = columns.filter((c) =>
    c.filter === "select" && c.accessor && c.filterable !== false &&
    (!columnPicker || !hidden.includes(c.key) || filters[c.key]),
  );

  // Case-insensitive substring per column (exact value for drop-downs), ANDed
  // across columns — the same behaviour people expect from a spreadsheet filter.
  const filteredRows = useMemo(() => {
    if (!showBar) return rows;
    const active = Object.entries(filters).filter(([, term]) => term.trim());
    const needle = search.trim().toLowerCase();
    if (active.length === 0 && !needle) return rows;
    return rows.filter((row) => {
      if (
        needle &&
        !columns.some((c) => c.accessor && String(c.accessor(row) ?? "").toLowerCase().includes(needle))
      )
        return false;
      return active.every(([key, term]) => {
        const col = columns.find((c) => c.key === key);
        if (!col?.accessor) return true;
        const value = String(col.accessor(row) ?? "");
        if (col.filter === "select") return term === NOT_SET ? value === "" : value === term;
        return value.toLowerCase().includes(term.trim().toLowerCase());
      });
    });
  }, [rows, columns, filters, search, showBar]);

  // The choices for each drop-down filter: every value in the column, sorted.
  const choices = useMemo(() => {
    const out: Record<string, { values: string[]; blank: boolean }> = {};
    if (!showBar) return out;
    for (const col of columns) {
      if (col.filter !== "select" || !col.accessor) continue;
      const seen = new Set<string>();
      let blank = false;
      for (const row of rows) {
        const v = String(col.accessor(row) ?? "");
        if (v) seen.add(v);
        else blank = true;
      }
      out[col.key] = { values: [...seen].sort((a, b) => a.localeCompare(b)), blank };
    }
    return out;
  }, [rows, columns, showBar]);

  const sortedRows = useMemo(() => {
    const rows = filteredRows;
    if (!sort) return rows;
    const col = columns.find((c) => c.key === sort.key);
    if (!col || !col.accessor) return rows;
    const accessor = col.accessor;
    const type = col.type ?? "text";
    const dir = sort.dir;
    return [...rows].sort((ra, rb) => {
      const va = accessor(ra);
      const vb = accessor(rb);
      const ea = isEmpty(va);
      const eb = isEmpty(vb);
      if (ea && eb) return 0;
      if (ea) return 1; // empties always last
      if (eb) return -1;
      const cmp = compareValues(va as string | number, vb as string | number, type);
      return dir === "asc" ? cmp : -cmp;
    });
  }, [filteredRows, sort, columns]);

  function toggle(col: Column<Row>) {
    const type = col.type ?? "text";
    setSort((prev) =>
      prev && prev.key === col.key
        ? { key: col.key, dir: prev.dir === "asc" ? "desc" : "asc" }
        : { key: col.key, dir: defaultDir(type) },
    );
  }

  const alignClass = (a?: Column<Row>["align"]) =>
    a === "right" ? "text-right" : a === "center" ? "text-center" : "text-left";

  const anyFilter = search.trim() !== "" || Object.values(filters).some((v) => v.trim());
  const searchInput = (
    <input
      type="search"
      value={search}
      onChange={(e) => setSearch(e.target.value)}
      placeholder={`${searchPlaceholder}…`}
      aria-label={searchPlaceholder}
      className={compact ? "input h-9 pl-9" : "input w-full max-w-xs"}
    />
  );

  return (
    <>
    {toolbar && (
      <div className={compact ? "flex flex-wrap items-center gap-2 p-4" : "flex flex-wrap items-end gap-3 px-5 pb-3"}>
        {compact ? (
          <div className="relative mr-auto min-w-0 max-w-xs flex-[1_1_11rem]">
            <svg aria-hidden="true" className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-slate-500 dark:text-slate-400" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <circle cx="10" cy="10" r="7" />
              <path d="m15 15 6 6" />
            </svg>
            {searchInput}
          </div>
        ) : searchInput}
        {!filterable &&
          selectCols.map((col) => (
            <label key={col.key} className="text-xs font-medium text-slate-500 dark:text-slate-400">
              <span className="sr-only">Filter by {col.header}</span>
              <select
                value={filters[col.key] ?? ""}
                onChange={(e) => setFilters((f) => ({ ...f, [col.key]: e.target.value }))}
                aria-label={`Filter by ${col.header}`}
                className={compact ? "input h-9 max-w-[12rem] py-1" : "input"}
              >
                <option value="">{col.header}: all</option>
                {columnPicker && filters[col.key] && filters[col.key] !== NOT_SET &&
                  !choices[col.key]?.values.includes(filters[col.key]) && (
                    <option value={filters[col.key]}>{filters[col.key]}</option>
                  )}
                {choices[col.key]?.values.map((v) => (
                  <option key={v} value={v}>
                    {v}
                  </option>
                ))}
                {(choices[col.key]?.blank || (columnPicker && filters[col.key] === NOT_SET)) && (
                  <option value={NOT_SET}>(Not set)</option>
                )}
              </select>
            </label>
          ))}
        {anyFilter && (
          <button
            type="button"
            className={compact ? "btn-secondary h-9 px-2 py-1 text-xs" : "btn-secondary"}
            onClick={() => {
              setSearch("");
              setFilters({});
            }}
          >
            Clear filters
          </button>
        )}
        {columnPicker && (
          <ColumnPicker
            columns={columns.filter((c) => !columnPicker.fixed.includes(c.key))}
            hidden={hidden}
            onChange={changeColumns}
            defaults={columnPicker.initiallyHidden}
          />
        )}
      </div>
    )}
    <div
      className="overflow-auto"
      style={
        maxBodyHeight
          ? {
              maxHeight:
                typeof maxBodyHeight === "number"
                  ? `${maxBodyHeight}px`
                  : maxBodyHeight,
            }
          : undefined
      }
    >
      <table className="w-full text-sm">
        <thead className={maxBodyHeight ? "sticky top-0 z-10" : undefined}>
          <tr className={compact
            ? "bg-slate-100 text-[13px] text-slate-600 dark:bg-slate-900 dark:text-slate-300"
            : "bg-white text-xs uppercase tracking-wide text-slate-400 dark:bg-slate-800 dark:text-slate-500"}>
            {visible.map((col, j) => {
              const canSort = col.sortable !== false && !!col.accessor;
              const active = sort?.key === col.key;
              const state: "asc" | "desc" | "none" = active ? sort!.dir : "none";
              const paired = col.pairWith && visible[j - 1]?.key === col.pairWith;
              return (
                <th
                  key={col.key}
                  aria-sort={
                    active ? (sort!.dir === "asc" ? "ascending" : "descending") : "none"
                  }
                  className={`${compact ? "whitespace-nowrap px-1.5 py-2 first:pl-4 last:pr-3 xl:px-3" : "px-3 py-3 first:pl-5 last:pr-5 2xl:px-5"} font-medium ${alignClass(col.align)}`}
                >
                  {paired && <span aria-hidden="true" className="mr-1">/</span>}
                  {canSort ? (
                    <button
                      type="button"
                      onClick={() => toggle(col)}
                      className={`group inline-flex items-center gap-1 ${compact ? "" : "uppercase tracking-wide"} transition-colors hover:text-slate-600 dark:hover:text-slate-300 ${
                        col.align === "right" ? "flex-row-reverse" : ""
                      } ${active ? "text-slate-600 dark:text-slate-300" : ""}`}
                    >
                      <span className={paired ? "lowercase" : undefined}>{col.header}</span>
                      {compact ? (
                        active && <span aria-hidden="true" className="text-brand-600 dark:text-brand-300">{state === "asc" ? "↑" : "↓"}</span>
                      ) : <SortIcon state={state} />}
                    </button>
                  ) : (
                    <span>{col.header}</span>
                  )}
                </th>
              );
            })}
          </tr>
          {filterable && (
            <tr className="bg-white dark:bg-slate-800">
              {visible.map((col) => {
                const canFilter = col.filterable !== false && !!col.accessor;
                return (
                  <th key={col.key} className="px-3 pb-3 first:pl-5 last:pr-5 2xl:px-5">
                    {canFilter && col.filter === "select" ? (
                      <select
                        value={filters[col.key] ?? ""}
                        onChange={(e) =>
                          setFilters((f) => ({ ...f, [col.key]: e.target.value }))
                        }
                        aria-label={`Filter by ${col.header}`}
                        className={`${FILTER_CLASS} pr-6`}
                      >
                        <option value="">All</option>
                        {choices[col.key]?.values.map((v) => (
                          <option key={v} value={v}>
                            {v}
                          </option>
                        ))}
                        {choices[col.key]?.blank && <option value={NOT_SET}>(Not set)</option>}
                      </select>
                    ) : canFilter ? (
                      <input
                        value={filters[col.key] ?? ""}
                        onChange={(e) =>
                          setFilters((f) => ({ ...f, [col.key]: e.target.value }))
                        }
                        placeholder="Filter…"
                        aria-label={`Filter by ${col.header}`}
                        className={FILTER_CLASS}
                      />
                    ) : null}
                  </th>
                );
              })}
            </tr>
          )}
        </thead>
        <tbody>
          {sortedRows.length === 0 ? (
            <tr>
              <td
                colSpan={visible.length}
                className="px-5 py-6 text-center text-slate-400 dark:text-slate-500"
              >
                {emptyMessage}
              </td>
            </tr>
          ) : (
            sortedRows.map((row, i) => (
              <tr
                key={getRowKey(row, i)}
                onClick={onRowClick ? () => onRowClick(row) : undefined}
                className={`border-t border-slate-100 dark:border-slate-700 ${
                  rowClassName?.(row) ?? ""
                }`}
              >
                {visible.map((col, j) => {
                  const numeric = col.type === "number" || col.type === "date";
                  const base =
                    j === 0
                      ? "font-medium text-slate-800 dark:text-slate-100"
                      : "text-slate-600 dark:text-slate-300";
                  return (
                    <td
                      key={col.key}
                      className={`${compact ? "px-1.5 py-2.5 first:pl-4 last:pr-3 xl:px-3" : "px-3 py-3 first:pl-5 last:pr-5 2xl:px-5"} ${base} ${numeric ? "tabular-nums" : ""} ${alignClass(
                        col.align,
                      )} ${col.fill ? `${col.fillShare ?? "w-full"} min-w-[6rem] max-w-0` : ""} ${col.className ?? ""}`}
                    >
                      {col.pairWith && visible[j - 1]?.key === col.pairWith && <span aria-hidden="true" className="mr-1">/</span>}
                      {col.render ? col.render(row) : defaultDisplay(col.accessor?.(row))}
                    </td>
                  );
                })}
              </tr>
            ))
          )}
        </tbody>
      </table>
    </div>
    {footer ? footer(sortedRows.length, rows.length) : showBar && rows.length > 0 && (filterable || anyFilter) && (
      <div className="px-5 py-3 text-xs text-slate-400 dark:text-slate-500">
        {sortedRows.length === rows.length
          ? `${rows.length.toLocaleString()} rows`
          : `${sortedRows.length.toLocaleString()} of ${rows.length.toLocaleString()} rows`}
      </div>
    )}
    </>
  );
}

function ColumnPicker<Row>({ columns, hidden, defaults, onChange }: {
  columns: Column<Row>[];
  hidden: string[];
  defaults: string[];
  onChange: (keys: string[]) => void;
}) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) return;
    function dismiss(event: Event) {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    }
    document.addEventListener("pointerdown", dismiss);
    document.addEventListener("focusin", dismiss);
    return () => {
      document.removeEventListener("pointerdown", dismiss);
      document.removeEventListener("focusin", dismiss);
    };
  }, [open]);

  return (
    <div
      className="relative"
      ref={root}
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          setOpen(false);
          trigger.current?.focus();
        }
      }}
    >
      <button
        type="button"
        className="btn-secondary inline-flex h-9 items-center gap-2 px-3 py-1 font-medium"
        ref={trigger}
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        <svg aria-hidden="true" width="16" height="16" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.6">
          <rect x="2" y="3" width="16" height="14" rx="1" />
          <path d="M7 3v14m6-14v14" />
        </svg>
        Columns
      </button>
      {open && (
        <div className="card absolute right-0 z-20 mt-1 max-h-[45vh] w-48 overflow-auto p-2 text-sm shadow-lg">
          {columns.map(({ key, header, filter }) => (
            <label key={key} className="flex cursor-pointer items-center gap-2 rounded px-2 py-1.5 hover:bg-slate-100 dark:hover:bg-slate-700">
              <input
                type="checkbox"
                className="h-4 w-4 accent-brand-600 dark:accent-brand-400"
                checked={!hidden.includes(key)}
                onChange={(e) => onChange(e.target.checked ? hidden.filter((k) => k !== key) : [...hidden, key])}
              />
              {header}
              {filter === "select" && <span className="muted ml-auto text-xs">+ filter</span>}
            </label>
          ))}
          <button type="button" className="px-2 py-1.5 text-brand-700 hover:underline dark:text-brand-300" onClick={() => onChange(defaults)}>
            Reset columns
          </button>
        </div>
      )}
    </div>
  );
}

function SortIcon({ state }: { state: "asc" | "desc" | "none" }) {
  const activeCls = "text-brand-600 dark:text-brand-400";
  const idleCls = "text-slate-300 dark:text-slate-600";
  return (
    <span className="inline-flex flex-col text-[8px] leading-[8px]">
      <span className={state === "asc" ? activeCls : idleCls}>▲</span>
      <span className={state === "desc" ? activeCls : idleCls}>▼</span>
    </span>
  );
}
