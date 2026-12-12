import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { useNavigate } from "react-router-dom";
import { searchPages, type PageEntry } from "../lib/pageSearch";

/**
 * The menu search under the logo. Typing shows matching pages in place of the
 * menu; Up and Down move, Enter opens, Escape clears. Ctrl+K (or / when you are
 * not typing somewhere else) jumps to the box from anywhere.
 */
export function PageSearchBox({
  value,
  onChange,
  results,
  onOpen,
}: {
  value: string;
  onChange: (value: string) => void;
  results: PageEntry[];
  onOpen: (entry: PageEntry) => void;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [active, setActive] = useState(0);
  const listId = useId();

  useEffect(() => setActive(0), [value]);

  useEffect(() => {
    const onKey = (e: globalThis.KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const typing =
        !!target && (target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName));
      if ((e.key === "k" || e.key === "K") && (e.ctrlKey || e.metaKey)) {
        e.preventDefault();
        inputRef.current?.focus();
        inputRef.current?.select();
      } else if (e.key === "/" && !typing && !e.ctrlKey && !e.metaKey && !e.altKey) {
        e.preventDefault();
        inputRef.current?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "ArrowDown" && results.length) {
      e.preventDefault();
      setActive((i) => (i + 1) % results.length);
    } else if (e.key === "ArrowUp" && results.length) {
      e.preventDefault();
      setActive((i) => (i - 1 + results.length) % results.length);
    } else if (e.key === "Enter" && results[active]) {
      e.preventDefault();
      onOpen(results[active]);
    } else if (e.key === "Escape" && value) {
      e.preventDefault();
      e.stopPropagation();
      onChange("");
    }
  };

  const showing = value.trim().length > 0;
  return (
    <div className={showing ? "flex min-h-0 flex-1 flex-col px-3 pb-3" : "px-3 pb-3"}>
      <label htmlFor="page-search" className="sr-only">
        Search pages
      </label>
      <div className="relative">
        <span
          aria-hidden
          className="pointer-events-none absolute inset-y-0 left-2.5 flex items-center text-slate-400 dark:text-slate-500"
        >
          ⌕
        </span>
        <input
          id="page-search"
          ref={inputRef}
          type="search"
          role="combobox"
          aria-expanded={showing}
          aria-controls={listId}
          aria-activedescendant={showing && results[active] ? `${listId}-${active}` : undefined}
          aria-autocomplete="list"
          autoComplete="off"
          spellCheck={false}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={onKeyDown}
          placeholder="Search pages"
          className="w-full rounded-lg border border-slate-200 bg-slate-50 py-1.5 pl-7 pr-12 text-sm text-slate-800 placeholder:text-slate-400 focus:border-brand-500 focus:bg-white focus:outline-none focus:ring-1 focus:ring-brand-500 dark:border-slate-600 dark:bg-slate-900 dark:text-slate-100 dark:placeholder:text-slate-500 dark:focus:bg-slate-900"
        />
        {!value && (
        <kbd
          aria-hidden
          className="pointer-events-none absolute inset-y-0 right-2 my-auto h-5 rounded border border-slate-200 px-1 text-[10px] leading-[18px] text-slate-400 dark:border-slate-600 dark:text-slate-500"
        >
          Ctrl K
        </kbd>
        )}
      </div>
      {showing && (
        <PageSearchResults id={listId} results={results} active={active} onHover={setActive} onOpen={onOpen} />
      )}
    </div>
  );
}

function PageSearchResults({
  id,
  results,
  active,
  onHover,
  onOpen,
}: {
  id: string;
  results: PageEntry[];
  active: number;
  onHover: (index: number) => void;
  onOpen: (entry: PageEntry) => void;
}) {
  if (results.length === 0) {
    return (
      <p id={id} role="status" className="mt-2 px-1 text-sm text-slate-500 dark:text-slate-400">
        ○ No pages match. Try another word, such as "licences" or "Intune".
      </p>
    );
  }
  return (
    <ul id={id} role="listbox" aria-label="Matching pages" className="mt-2 min-h-0 space-y-0.5 overflow-y-auto">
      {results.map((r, i) => (
        <li
          key={r.to}
          id={`${id}-${i}`}
          role="option"
          aria-selected={i === active}
          onMouseEnter={() => onHover(i)}
          onMouseDown={(e) => {
            // Keep focus handling simple: open on mouse down, before the input blurs.
            e.preventDefault();
            onOpen(r);
          }}
          className={`cursor-pointer rounded-lg px-3 py-1.5 ${
            i === active
              ? "bg-brand-50 text-brand-700 dark:bg-brand-900/30 dark:text-brand-300"
              : "text-slate-700 hover:bg-slate-50 dark:text-slate-200 dark:hover:bg-slate-700"
          }`}
        >
          <div className="text-sm font-medium leading-tight">{r.label}</div>
          <div className="text-xs text-slate-400 dark:text-slate-500">{r.area}</div>
        </li>
      ))}
    </ul>
  );
}

/** State and navigation for the box: the query, its results, and opening one. */
export function usePageSearch(entries: PageEntry[], onOpened?: () => void) {
  const [query, setQuery] = useState("");
  const navigate = useNavigate();
  const results = useMemo(() => searchPages(entries, query), [entries, query]);
  const open = (entry: PageEntry) => {
    setQuery("");
    navigate(entry.to);
    onOpened?.();
  };
  return { query, setQuery, results, open };
}
