import { useEffect, useRef, useState, type MouseEvent, type ReactNode } from "react";
import { useLocation } from "react-router-dom";
import type { ServerColumn } from "./ServerList";

/** Keep the existing ServerList in charge of queries and paging on both inventories. */
export function useSiteAppPreview<T extends { id: string }>(
  id: string, refreshKey: unknown, label: (row: T) => string | null,
) {
  const [selected, setSelected] = useState<T | null>(null);
  const returnFocus = useRef<HTMLButtonElement>(null);
  const { search } = useLocation();
  const clear = () => setSelected(null);
  useEffect(() => setSelected(null), [search, refreshKey]);

  const column: ServerColumn<T> = {
    key: "preview",
    header: "Preview",
    render: (row) => {
      const name = label(row);
      if (!name) return null;
      const expanded = selected?.id === row.id;
      return (
        <button
          type="button"
          data-preview
          ref={expanded ? returnFocus : undefined}
          aria-expanded={expanded}
          aria-controls={expanded ? id : undefined}
          aria-label={`Preview ${name}`}
          title={`Preview ${name}`}
          onClick={() => setSelected(expanded ? null : row)}
          className="mx-auto grid h-8 w-8 place-items-center rounded-lg text-brand-700 hover:bg-brand-100 aria-expanded:bg-brand-100 aria-expanded:ring-2 dark:text-brand-300 dark:hover:bg-brand-900 dark:aria-expanded:bg-brand-900"
        >
          <svg aria-hidden width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7">
            <path d="M2 12Q12 -3 22 12Q12 27 2 12Z" />
            <circle cx="12" cy="12" r="3" />
          </svg>
        </button>
      );
    },
  };

  // Clear immediately on search, filters, sort or paging, even if the next request fails.
  const listProps = {
    onChangeCapture: clear,
    onClick(event: MouseEvent<HTMLDivElement>) {
      const target = event.target as Element;
      if (target.closest("a, [data-preview]")) return;
      if (target.closest("button")) return clear();
      target.closest("tbody tr")?.querySelector<HTMLButtonElement>("[data-preview]")?.click();
    },
    className: "[&_tr:has([data-preview])]:cursor-pointer [&_tr:has([aria-expanded=true])]:bg-brand-50 dark:[&_tr:has([aria-expanded=true])]:bg-brand-900/50",
  };
  return { selected, column, listProps, panelProps: { id, returnFocus, onClose: clear }, clear };
}

export function PreviewField({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-3 border-b border-slate-200 py-2 dark:border-slate-700">
      <dt className="muted">{label}</dt>
      <dd className="min-w-0 text-right font-medium">{children}</dd>
    </div>
  );
}
