import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { searchPages, type PageEntry } from "../lib/pageSearch";
import ProductMark from "./ProductMark";

export function PageSearchBox({ entries, onOpened }: { entries: PageEntry[]; onOpened: () => void }) {
  const navigate = useNavigate();
  const dialog = useRef<HTMLDialogElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const results = useMemo(() => query.trim() ? searchPages(entries, query, entries.length) : entries, [entries, query]);
  const show = () => {
    dialog.current?.showModal();
    input.current?.focus();
    input.current?.select();
  };
  const open = (to: string, find?: string) => {
    dialog.current?.close();
    navigate(to, { state: find ? { find } : null });
    onOpened();
  };

  useEffect(() => {
    const shortcut = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.isComposing || e.altKey) return;
      const typing = e.target instanceof HTMLElement &&
        (e.target.isContentEditable || e.target.matches("input, textarea, select"));
      if (e.ctrlKey || e.metaKey ? e.key.toLowerCase() !== "k" : e.key !== "/" || typing) return;
      e.preventDefault();
      show();
    };
    window.addEventListener("keydown", shortcut);
    return () => window.removeEventListener("keydown", shortcut);
  }, []);

  useEffect(() => {
    dialog.current?.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: "nearest" });
  }, [active, results]);

  return (
    <div className="shrink-0 px-3 pb-4">
      <button type="button" onClick={show} aria-haspopup="dialog" aria-keyshortcuts="Control+k Meta+k"
        className="flex w-full items-center gap-2 rounded-xl border border-slate-200 px-3 py-2.5 text-sm text-slate-600 hover:border-brand-500 dark:border-slate-600 dark:text-slate-300">
        <svg aria-hidden viewBox="0 0 20 20" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="1.5">
          <circle cx="8" cy="8" r="7" /><path d="m13 13 6 6" />
        </svg>
        Search pages <kbd aria-hidden className="ml-auto font-sans text-xs">Ctrl K</kbd>
      </button>
      <dialog ref={dialog} aria-labelledby="page-search-title"
        onClose={() => { setQuery(""); setActive(0); }}
        onKeyDown={(e) => { if (e.key === "Escape") e.stopPropagation(); }}
        onClick={(e) => { if (e.target === e.currentTarget) dialog.current?.close(); }}
        className="m-auto w-[min(760px,94vw)] rounded-2xl bg-white p-0 text-slate-900 shadow-xl backdrop:bg-slate-900/35 dark:bg-slate-800 dark:text-white">
        <div className="flex max-h-[85dvh] flex-col px-4 py-5 sm:px-8 sm:py-6">
          <div className="mb-5 flex items-center justify-between">
            <h2 id="page-search-title" className="text-xl font-semibold">Search pages</h2>
            <button type="button" aria-label="Close page search" onClick={() => dialog.current?.close()} className="muted px-3 py-1 text-sm">Esc</button>
          </div>
          <input ref={input} id="page-search" role="combobox" aria-label="Search pages" autoComplete="off"
            aria-expanded={!!results.length} aria-controls="page-options" aria-autocomplete="list"
            aria-activedescendant={results[active] ? `page-option-${active}` : undefined}
            className="w-full rounded-xl border border-slate-300 bg-transparent px-5 py-3 text-lg focus:border-brand-500 focus:outline-none dark:border-slate-600 dark:focus:border-brand-400"
            value={query} onChange={(e) => { setQuery(e.target.value); setActive(0); }}
            onKeyDown={(e) => {
              if (e.nativeEvent.isComposing || !results.length) return;
              if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                e.preventDefault();
                setActive((n) => (n + (e.key === "ArrowDown" ? 1 : -1) + results.length) % results.length);
              } else if (e.key === "Enter" && results[active]) {
                e.preventDefault();
                open(results[active].to);
              }
            }} />
          <p role="status" className="muted py-5 text-xs font-medium uppercase">
            Pages　/　{results.length ? `${results.length} ${results.length === 1 ? "match" : "matches"}` : "No matching pages"}
          </p>
          <ul role="listbox" aria-label="Matching pages" id="page-options" className="-mx-2 min-h-0 space-y-1 overflow-y-auto">
            {results.map((entry, i) => (
              <li key={entry.to} role="option" aria-selected={active === i} id={`page-option-${i}`}
                onMouseMove={() => setActive(i)} onMouseDown={(e) => e.preventDefault()} onClick={() => open(entry.to)}
                className="flex cursor-pointer items-center gap-4 rounded-xl px-4 py-3 aria-selected:bg-brand-50 dark:aria-selected:bg-brand-900/40">
                <ProductMark entry={entry} className="h-7 w-7" />
                <span className="min-w-0 flex-1 font-medium [overflow-wrap:anywhere]">{entry.label}</span>
                <span className="muted hidden w-32 text-sm sm:block">{entry.area}</span>
                <span aria-hidden className="text-brand-600 dark:text-brand-300">›</span>
              </li>
            ))}
          </ul>
          <div className="mt-5 flex flex-wrap justify-between gap-2 border-t border-slate-200 pt-4 text-sm dark:border-slate-700">
            <span className="muted">↑ ↓　Navigate　　 Enter　Open page</span>
            {entries.some((entry) => entry.to === "/ask") &&
              <button type="button" onClick={() => open("/ask?tab=find", query.trim().slice(0, 200))} className="font-medium text-brand-700 dark:text-brand-300">Find an item in Ask →</button>}
          </div>
        </div>
      </dialog>
    </div>
  );
}
