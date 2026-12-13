import { useEffect, useRef, useState, type ComponentProps, type ReactNode } from "react";
import InventoryColumns from "../components/InventoryColumns";

type Chooser = ComponentProps<typeof InventoryColumns>;

/** Keep the identity column and the table's original ordering, including after Show all. */
export function useDirectoryColumns<C extends { key: string; header: string; sort?: string }>(
  all: C[], sort: string, options: { defaultHidden?: string; action?: string } = {},
) {
  const [keys, setKeys] = useState<string[] | null>(null);
  const required = options.action ? [all[0].key, options.action] : [all[0].key];
  const shown = (key: string) => required.includes(key) || (keys ? keys.includes(key) : key !== options.defaultHidden);
  const columns = all.filter((c) => shown(c.key));
  const chooser: Chooser = { columns: all, required, visible: columns.map((c) => c.key), onChange: setKeys };
  const hiddenSort = all.find((c) => (c.sort ?? c.key) === sort && !shown(c.key));
  return { columns, chooser, shown, hiddenSort };
}

/** Paging a long list should return to the first row, not strand the reader at the footer. */
export function useResultStart(page: number) {
  const results = useRef<HTMLDivElement>(null);
  const previous = useRef(page);
  useEffect(() => {
    const region = results.current;
    if (previous.current !== page && region && region.getBoundingClientRect().top < 0) {
      region.focus({ preventScroll: true });
      region.scrollIntoView({ block: "start" });
    }
    previous.current = page;
  }, [page]);
  return results;
}

export function DirectorySummary({ title, children }: { title: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <details className="min-w-0" onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary className="muted cursor-pointer text-sm font-medium">{title}</summary>
      {open && <div className="mt-3 space-y-4">{children}</div>}
    </details>
  );
}

interface Props {
  id: string;
  search: string;
  setSearch: (text: string) => void;
  placeholder: string;
  searchLabel?: string;
  maxLength?: number;
  filterCount: number;
  clear?: () => void;
  clearLabel?: string;
  status?: ReactNode;
  chooser: Chooser;
  hiddenSort?: { header: string } | false;
  dir: "asc" | "desc";
  children: ReactNode;
}

export function DirectoryTools({
  id, search, setSearch, placeholder, searchLabel, maxLength, filterCount, clear, clearLabel,
  status, chooser, hiddenSort, dir, children,
}: Props) {
  const [panel, setPanel] = useState<"filters" | "columns" | null>(null);
  return (
    <>
      <div className="space-y-3 px-4 pb-4 sm:px-5">
        {(status || clear) && (
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
            {status}
            {clear && (
              <button type="button" className="ml-auto font-semibold text-brand-700 hover:underline dark:text-brand-300" onClick={clear}>
                {clearLabel ?? "Clear filters"}
              </button>
            )}
          </div>
        )}
        <div className="flex flex-wrap items-center gap-2 sm:gap-3">
          <label className="relative min-w-0 basis-full sm:flex-1">
            <span className="sr-only">{searchLabel ?? placeholder}</span>
            <svg aria-hidden width="17" height="17" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.5" className="muted pointer-events-none absolute left-3 top-2.5">
              <circle cx="8" cy="8" r="6" /><path d="m13 13 5 5" />
            </svg>
            <input
              type="search"
              className="input pl-9"
              placeholder={placeholder}
              value={search}
              maxLength={maxLength}
              onChange={(e) => setSearch(e.target.value)}
            />
          </label>
          {(["filters", "columns"] as const).map((key) => (
            <button
              key={key}
              type="button"
              aria-expanded={panel === key}
              aria-controls={`${id}-${key}`}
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
      <div hidden={panel !== "columns"} id={`${id}-columns`}>
        <InventoryColumns {...chooser} />
      </div>
      <div
        id={`${id}-filters`}
        className={`${panel === "filters" ? "grid" : "hidden"} grid-cols-[repeat(auto-fill,minmax(min(100%,11rem),1fr))] gap-3 px-4 pb-5 sm:px-5 [&>label]:min-w-0`}
      >
        {children}
      </div>
    </>
  );
}
