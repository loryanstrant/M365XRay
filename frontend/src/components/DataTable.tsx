import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import ReportToolbar, { ReportPagination, useReportColumns, type ReportFilter } from "./ReportToolbar";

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
// `filterable` adds per-column text fields alongside any declared selects.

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
  /** Exclude this column from the filter panel. Does not affect global search. */
  filterable?: boolean;
  /** "select": filter from a drop-down of the column's values instead of
   *  typing. Suits columns with a short list of repeated values. */
  filter?: "text" | "select";
  /** Pair two adjacent values visually while keeping both headers sortable. */
  pairWith?: string;
}

/** Drop-down value meaning "the column is empty". */
const NOT_SET = "\u0000not-set";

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
  /** @deprecated Kept for callers; paging replaces nested vertical scrolling. */
  maxBodyHeight?: number | string;
  /** Maximum rendered rows per page, after filtering and sorting. */
  pageSize?: number;
  /** Offer per-column filters and a "N of M rows" count beneath. */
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
  /** Override picker defaults. Hidden values remain searchable and filterable. */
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
  pageSize = 25,
  filterable,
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
  const [requestedPage, setPage] = useState(1);
  const table = useRef<HTMLTableElement>(null);
  const { visible, picker } = useReportColumns(columns, columnPicker);
  const showBar = toolbar || filterable;
  const hiddenSort = sort && !visible.some((c) => c.key === sort.key) && columns.find((c) => c.key === sort.key);
  // Don't add secondary controls to tiny summaries. Never hide a user's
  // selections if a parent slicer or refresh reduces the number of rows.
  const report = !!columnPicker || filterable || columns.length >= 5 || (columns.length >= 3 && rows.length > 2);
  const offerText = filterable ?? (report && !columns.some((c) => c.filter && c.accessor && c.filterable !== false));
  const filterColumns = columns.filter((c) =>
    c.accessor && c.filterable !== false && (offerText || c.filter || filters[c.key]),
  );

  // Case-insensitive substring per column (exact value for drop-downs), ANDed
  // across columns — the same behaviour people expect from a spreadsheet filter.
  const filteredRows = useMemo(() => {
    if (!showBar) return rows;
    const active = columns.filter((c) => c.accessor && c.filterable !== false && filters[c.key]?.trim());
    const needle = toolbar ? search.trim().toLowerCase() : "";
    if (active.length === 0 && !needle) return rows;
    return rows.filter((row) => {
      if (
        needle &&
        !columns.some((c) => c.accessor && String(c.accessor(row) ?? "").toLowerCase().includes(needle))
      )
        return false;
      return active.every((col) => {
        const term = filters[col.key];
        const value = String(col.accessor?.(row) ?? "");
        if (col.filter === "select") return term === NOT_SET ? value === "" : value === term;
        return value.toLowerCase().includes(term.trim().toLowerCase());
      });
    });
  }, [rows, columns, filters, search, showBar, toolbar]);

  // The choices for each drop-down filter: every value in the column, sorted.
  const choices = useMemo(() => {
    const out: Record<string, [string, string][]> = {};
    if (!showBar) return out;
    for (const col of columns) {
      if (col.filter !== "select" || !col.accessor || col.filterable === false) continue;
      const seen = new Set<string>();
      let blank = false;
      for (const row of rows) {
        const v = String(col.accessor(row) ?? "");
        if (v) seen.add(v);
        else blank = true;
      }
      out[col.key] = [...seen].sort((a, b) => a.localeCompare(b)).map((v) => [v, v]);
      if (blank) out[col.key].push([NOT_SET, "(Not set)"]);
    }
    return out;
  }, [rows, columns, showBar]);
  const fields: ReportFilter[] = filterColumns.map(({ key, header }) => {
    const options = choices[key];
    return {
      key, label: header,
      options: options && filters[key] === NOT_SET && !options.some(([v]) => v === NOT_SET)
        ? [...options, [NOT_SET, "(Not set)"]]
        : options,
    };
  });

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
    setPage(1);
    const type = col.type ?? "text";
    setSort((prev) =>
      prev && prev.key === col.key
        ? { key: col.key, dir: prev.dir === "asc" ? "desc" : "asc" }
        : { key: col.key, dir: defaultDir(type) },
    );
  }

  const alignClass = (a?: Column<Row>["align"]) =>
    a === "right" ? "text-right" : a === "center" ? "text-center" : "text-left";

  const anyFilter = search.trim() !== "" || fields.some((field) => filters[field.key]?.trim());
  const size = Number.isFinite(pageSize) ? Math.max(1, Math.floor(pageSize)) : 25;
  const pages = Math.max(1, Math.ceil(sortedRows.length / size));
  const page = Math.min(requestedPage, pages);
  const start = (page - 1) * size;
  useEffect(() => setPage((p) => Math.min(p, pages)), [pages]);

  return (
    <>
    {showBar && (
      <ReportToolbar
        search={search}
        searchPlaceholder={toolbar ? `${searchPlaceholder}…` : undefined}
        onSearch={(value) => { setSearch(value); setPage(1); }}
        filters={fields}
        values={filters}
        onFilter={(key, value) => { setFilters((f) => ({ ...f, [key]: value })); setPage(1); }}
        onClear={() => { setSearch(""); setFilters({}); setPage(1); }}
        picker={toolbar && (report || visible.length < columns.length) && picker}
        hiddenSort={hiddenSort ? `${hiddenSort.header} ${sort.dir === "asc" ? "ascending" : "descending"}` : undefined}
        compact={compact}
      />
    )}
    <div className="min-w-0 overflow-x-auto">
      <table ref={table} tabIndex={-1} className="w-full scroll-mt-20 text-sm">
        <thead>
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
                  scope="col"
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
        </thead>
        <tbody>
          {sortedRows.length === 0 ? (
            <tr>
              <td
                colSpan={visible.length}
                className="px-5 py-6 text-center text-slate-400 dark:text-slate-500"
              >
                {anyFilter && rows.length ? "Nothing matches these filters." : emptyMessage}
              </td>
            </tr>
          ) : (
            sortedRows.slice(start, start + size).map((row, i) => (
              <tr
                key={getRowKey(row, start + i)}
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
    <ReportPagination table={table} page={page} pages={pages} total={sortedRows.length} onPage={setPage} />
    {footer ? footer(sortedRows.length, rows.length) : showBar && rows.length > 0 && (anyFilter || (filterable && pages === 1)) && (
      <div role="status" className="muted px-5 py-3 text-xs">
        {sortedRows.length === rows.length
          ? `${rows.length.toLocaleString()} rows`
          : `${sortedRows.length.toLocaleString()} of ${rows.length.toLocaleString()} rows`}
      </div>
    )}
    </>
  );
}

function SortIcon({ state }: { state: "asc" | "desc" | "none" }) {
  const activeCls = "text-brand-600 dark:text-brand-400";
  const idleCls = "text-slate-300 dark:text-slate-600";
  return (
    <span aria-hidden className="inline-flex flex-col text-[8px] leading-[8px]">
      <span className={state === "asc" ? activeCls : idleCls}>▲</span>
      <span className={state === "desc" ? activeCls : idleCls}>▼</span>
    </span>
  );
}
