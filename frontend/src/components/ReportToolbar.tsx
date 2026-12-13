import { useId, useState, type ReactNode, type RefObject } from "react";
import InventoryColumns from "./InventoryColumns";

type ReportColumn = { key: string; header: string };
type ColumnConfig = { initiallyHidden: string[]; fixed: string[] };

// Some inventories prepend Preview to the identity; Classic tables also have
// dedicated drill-through buttons. Unlabelled action cells aren't picker options.
const actionKeys = new Set(["preview", "detail", "details", "show", "link", "contents", "action", "actions"]);

export function useReportColumns<C extends ReportColumn>(columns: C[], config?: ColumnConfig) {
  const [hidden, setHidden] = useState<string[] | null>(null);
  const identity = columns.find((c) => c.header && !actionKeys.has(c.key));
  const required = columns.filter((c) =>
    c === identity || c.key === "name" || !c.header || actionKeys.has(c.key) || config?.fixed.includes(c.key),
  ).map((c) => c.key);
  const excluded = hidden ?? config?.initiallyHidden ?? [];
  const visible = columns.filter((c) => required.includes(c.key) || !excluded.includes(c.key));
  const picker = (config || columns.length >= 3) && required.length < columns.length ? (
    <InventoryColumns
      columns={columns}
      required={required}
      visible={visible.map((c) => c.key)}
      onChange={(keys) => setHidden(keys && columns.map((c) => c.key).filter((key) => !keys.includes(key)))}
    />
  ) : null;
  return { visible, picker };
}

export interface ReportFilter {
  key: string;
  label: string;
  /** Omit for a contains-text field. An empty array is still a select. */
  options?: [string, string][];
}

interface Props {
  search: string;
  searchPlaceholder?: string;
  onSearch: (value: string) => void;
  filters: ReportFilter[];
  values: Record<string, string>;
  onFilter: (key: string, value: string) => void;
  onClear: () => void;
  picker?: ReactNode;
  hiddenSort?: string;
  compact?: boolean;
}

export default function ReportToolbar({
  search, searchPlaceholder, onSearch, filters, values, onFilter, onClear, picker, hiddenSort, compact,
}: Props) {
  const id = useId();
  const [panel, setPanel] = useState<"filters" | "columns" | null>(null);
  const count = filters.filter((f) => values[f.key]?.trim()).length;
  const hasFilters = filters.length > 0;
  return (
    <div
      className="min-w-0"
      onKeyDown={(event) => {
        if (event.key !== "Escape" || !panel) return;
        event.stopPropagation();
        document.getElementById(`${id}-${panel}-toggle`)?.focus();
        setPanel(null);
      }}
    >
      <div className={compact ? "p-4" : "px-4 pb-4 sm:px-5"}>
        <div className="flex flex-wrap items-center gap-2 sm:gap-3">
          {searchPlaceholder && (
            <label className="relative min-w-0 basis-full sm:flex-[1_1_11rem]">
              <svg aria-hidden width="17" height="17" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.5" className="muted pointer-events-none absolute left-3 top-2.5">
                <circle cx="8" cy="8" r="6" /><path d="m13 13 5 5" />
              </svg>
              <input
                type="search"
                className="input pl-9"
                aria-label={searchPlaceholder.replace(/…$/, "")}
                placeholder={searchPlaceholder}
                value={search}
                onChange={(e) => onSearch(e.target.value)}
              />
            </label>
          )}
          {(["filters", "columns"] as const).map((key) =>
            (key === "filters" ? hasFilters : !!picker) && (
              <button
                key={key}
                type="button"
                id={`${id}-${key}-toggle`}
                aria-controls={`${id}-${key}`}
                aria-expanded={panel === key}
                className="btn-secondary inline-flex flex-auto items-center justify-center gap-2 px-3 aria-expanded:bg-slate-100 sm:flex-initial dark:aria-expanded:bg-slate-700"
                onClick={() => setPanel(panel === key ? null : key)}
              >
                <svg aria-hidden width="16" height="16" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.6">
                  <path d={key === "filters" ? "M2 3h16l-6.5 8v6l-3-1v-5Z" : "M2 3h16v14H2ZM7 3v14m6-14v14"} />
                </svg>
                {key === "filters" ? `Filters${count ? ` (${count})` : ""}` : "Columns"}
              </button>
            ),
          )}
          {(count > 0 || search !== "") && (
            <button type="button" className="py-2 text-sm font-semibold text-brand-700 hover:underline dark:text-brand-300" onClick={onClear}>
              Clear filters
            </button>
          )}
        </div>
        {hiddenSort && <p className="muted mt-2 text-xs">Sorted by {hiddenSort}</p>}
      </div>
      <div id={`${id}-columns`} hidden={panel !== "columns"}>
        {panel === "columns" && picker}
      </div>
      <div id={`${id}-filters`} hidden={panel !== "filters"}>
        {panel === "filters" && hasFilters && (
          <div className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,10rem),1fr))] gap-3 px-4 pb-4 sm:px-5">
            {filters.map(({ key, label, options }) => {
              const value = values[key] ?? "";
              const field = {
                className: "input mt-1 min-w-0",
                "aria-label": `Filter by ${label}`,
                value,
              };
              return (
                <label key={key} className="muted block min-w-0 text-xs font-medium [overflow-wrap:anywhere]">
                  {label}
                  {options ? (
                    <select {...field} onChange={(e) => onFilter(key, e.target.value)}>
                      <option value="">All</option>
                      {value && !options.some(([v]) => v === value) && <option value={value}>{value}</option>}
                      {options.map(([v, text]) => <option key={v} value={v}>{text}</option>)}
                    </select>
                  ) : (
                    <input {...field} placeholder="Contains…" onChange={(e) => onFilter(key, e.target.value)} />
                  )}
                </label>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}

export function ReportPagination({ page, pages, total, onPage, table }: {
  page: number;
  pages: number;
  total: number;
  onPage: (page: number) => void;
  table: RefObject<HTMLTableElement>;
}) {
  if (pages <= 1) return null;
  function go(next: number) {
    onPage(next);
    table.current?.focus({ preventScroll: true });
    table.current?.scrollIntoView({ block: "start", inline: "nearest" });
  }
  return (
    <div className="muted flex flex-wrap items-center justify-between gap-3 px-4 py-3 text-sm sm:px-5">
      <span role="status" className="tabular-nums">
        Page {page} of {pages} · {total.toLocaleString()} rows
      </span>
      <div className="flex flex-wrap gap-2">
        <button type="button" className="btn-secondary" disabled={page <= 1} onClick={() => go(page - 1)}>
          Previous
        </button>
        <button type="button" className="btn-secondary" disabled={page >= pages} onClick={() => go(page + 1)}>
          Next
        </button>
      </div>
    </div>
  );
}
