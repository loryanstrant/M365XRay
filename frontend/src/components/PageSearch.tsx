import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";
import { inventoryScopes, SEARCH_PAGE_SIZE, type InventoryPage } from "../lib/inventorySearch";
import { searchPages, type PageEntry } from "../lib/pageSearch";

function useInventorySearch(scopeId: string, query: string, page: number) {
  const { user, loading } = useAuth();
  const scopes = inventoryScopes(loading ? null : user);
  const scope = scopes.find((item) => item.id === scopeId);
  // Match by request identity, not just text: A → B → A must not reuse the first A.
  const request = useMemo(
    () => scope && query.length >= 2 && query.length <= 200 ? { scope, query, page, user } : null,
    [scope, query, page, user],
  );
  const [response, setResponse] = useState<{
    request: NonNullable<typeof request>;
    data?: InventoryPage;
  }>();

  useEffect(() => {
    setResponse(undefined);
    if (!request) return;
    const controller = new AbortController();
    const { signal } = controller;
    const timer = window.setTimeout(async () => {
      try {
        const data = await request.scope.search(request.query, request.page, signal);
        if (!signal.aborted) setResponse({ request, data });
      } catch {
        if (!signal.aborted) setResponse({ request });
      }
    }, 300);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [request]);

  const current = response?.request === request ? response : undefined;
  return { scopes, scope, data: current?.data, failed: !!current && !current.data };
}

/**
 * Pages are local and immediate. Only an explicit inventory scope searches the
 * server. Both modes use the same keyboard navigation and mobile drawer callback.
 */
export function PageSearchBox({
  value,
  onChange,
  results: pages,
  onOpen,
}: {
  value: string;
  onChange: (value: string) => void;
  results: PageEntry[];
  onOpen: (entry: PageEntry) => void;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [active, setActive] = useState(0);
  const [scopeId, setScopeId] = useState("pages");
  const [page, setPage] = useState(1);
  const listId = useId();
  const query = value.trim();
  const { scopes, scope, data, failed } = useInventorySearch(scopeId, query, page);
  const results = scope ? data?.results ?? [] : pages;
  const showing = query.length > 0;

  const changePage = (next: number) => {
    setActive(0);
    setPage(next);
    inputRef.current?.focus();
  };
  const changeScope = (id: string) => {
    setScopeId(id);
    changePage(1);
  };
  const open = (entry: PageEntry) => {
    changeScope("pages");
    onOpen(entry);
  };

  useEffect(() => {
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.defaultPrevented || e.isComposing) return;
      const target = e.target as HTMLElement | null;
      const typing =
        !!target && (target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName));
      const shortcut = (e.key === "k" || e.key === "K") && (e.ctrlKey || e.metaKey);
      if (!shortcut && !(e.key === "/" && !typing && !e.ctrlKey && !e.metaKey && !e.altKey)) return;
      e.preventDefault();
      const focus = () => {
        inputRef.current?.focus();
        if (shortcut) inputRef.current?.select();
      };
      // On small screens Layout focuses the drawer when it opens.
      const toggle = document.querySelector<HTMLButtonElement>('button[aria-controls="app-sidebar"][aria-expanded="false"]');
      if (toggle?.getClientRects().length) {
        toggle.click();
        window.requestAnimationFrame(focus);
      } else {
        focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.nativeEvent.isComposing) return;
    if (e.key === "ArrowDown" && results.length) {
      e.preventDefault();
      setActive((i) => (i + 1) % results.length);
    } else if (e.key === "ArrowUp" && results.length) {
      e.preventDefault();
      setActive((i) => (i - 1 + results.length) % results.length);
    } else if (e.key === "Enter" && results[active]) {
      e.preventDefault();
      open(results[active]);
    } else if (e.key === "Escape" && (value || scope)) {
      e.preventDefault();
      e.stopPropagation();
      changeScope("pages");
      onChange("");
    }
  };

  let status = "";
  if (scope) {
    if (query.length < 2) status = "Type at least 2 characters.";
    else if (query.length > 200) status = "Use at most 200 characters.";
    else if (failed) status = "Could not search inventory. Change your search to try again.";
    else if (!data) status = "Searching inventory…";
    else if (!data.total) status = "No matches. Try another search or scope.";
    else {
      status = `${data.total.toLocaleString()} ${data.total === 1 ? "match" : "matches"}`;
      if (data.omitted) status += `. ${data.omitted} hidden on this page without a client ID.`;
    }
  } else if (showing && !pages.length) {
    status = 'No pages match. Try another word, such as "licences" or "Intune".';
  }

  return (
    <div className={showing ? "flex min-h-0 flex-1 flex-col px-3 pb-3" : "shrink-0 px-3 pb-3"}>
      <label htmlFor="page-search" className="sr-only">
        {scope ? `Search inventory: ${scope.label}` : "Search pages"}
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
          aria-expanded={showing && results.length > 0}
          aria-controls={showing && results.length ? listId : undefined}
          aria-activedescendant={showing && results[active] ? `${listId}-${active}` : undefined}
          aria-autocomplete="list"
          autoComplete="off"
          spellCheck={false}
          value={value}
          onChange={(e) => {
            setActive(0);
            setPage(1);
            onChange(e.target.value);
          }}
          onKeyDown={onKeyDown}
          placeholder={scope?.hint ?? "Search pages"}
          className={`w-full rounded-lg border border-slate-200 bg-slate-50 py-1.5 pl-7 ${value || scope ? "pr-2" : "pr-12"} text-sm text-slate-800 placeholder:text-slate-400 focus:border-brand-500 focus:bg-white focus:outline-none focus:ring-1 focus:ring-brand-500 dark:border-slate-600 dark:bg-slate-900 dark:text-slate-100 dark:placeholder:text-slate-500 dark:focus:bg-slate-900`}
        />
        {!value && !scope && (
          <kbd
            aria-hidden
            className="pointer-events-none absolute inset-y-0 right-2 my-auto h-5 rounded border border-slate-200 px-1 text-[10px] leading-[18px] text-slate-400 dark:border-slate-600 dark:text-slate-500"
          >
            Ctrl K
          </kbd>
        )}
      </div>
      {scopes.length > 0 && (
        <label className="mt-1 flex items-center gap-1 text-xs text-slate-600 dark:text-slate-300">
          <span className="shrink-0">Search in</span>
          <select
            id="page-search-scope"
            aria-label="Search scope"
            value={scope?.id ?? "pages"}
            onChange={(e) => changeScope(e.target.value)}
            className="min-w-0 flex-1 rounded border border-slate-200 bg-white px-1 py-1.5 text-slate-800 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-100"
          >
            <option value="pages">Pages &amp; reports</option>
            <optgroup label="Tenant inventory">
              {scopes.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
            </optgroup>
          </select>
        </label>
      )}
      {!scope && showing && scopes.length > 0 && (
        <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">For inventory, choose a type above.</p>
      )}
      {status && <div role="status" className="mt-2 px-1 text-xs text-slate-600 dark:text-slate-300">{status}</div>}
      {showing && results.length > 0 && (
        <PageSearchResults id={listId} results={results} active={active} onHover={setActive} onOpen={open}
          label={scope ? `Matching inventory: ${scope.label}` : "Matching pages"} />
      )}
      {scope && (page > 1 || (data?.total ?? 0) > SEARCH_PAGE_SIZE) && (
        <div className="mt-2 flex items-center justify-between text-xs text-slate-700 dark:text-slate-200">
          <button type="button" disabled={page === 1} className="rounded px-2 py-2 disabled:opacity-50"
            onClick={() => changePage(page - 1)}>Previous</button>
          <span>Page {page}</span>
          <button type="button" disabled={page * SEARCH_PAGE_SIZE >= (data?.total ?? 0)}
            className="rounded px-2 py-2 disabled:opacity-50" onClick={() => changePage(page + 1)}>Next</button>
        </div>
      )}
    </div>
  );
}

function PageSearchResults({
  id,
  label,
  results,
  active,
  onHover,
  onOpen,
}: {
  id: string;
  label: string;
  results: PageEntry[];
  active: number;
  onHover: (index: number) => void;
  onOpen: (entry: PageEntry) => void;
}) {
  useEffect(() => {
    document.getElementById(`${id}-${active}`)?.scrollIntoView({ block: "nearest" });
  }, [id, active, results]);
  return (
    <ul id={id} role="listbox" aria-label={label} className="mt-2 min-h-0 space-y-0.5 overflow-y-auto">
      {results.map((r, i) => (
        <li
          key={`${r.to}-${i}`}
          id={`${id}-${i}`}
          role="option"
          aria-selected={i === active}
          onMouseMove={() => onHover(i)}
          onMouseDown={(e) => e.preventDefault()}
          onClick={() => onOpen(r)}
          className={`cursor-pointer rounded-lg px-3 py-2 [overflow-wrap:anywhere] ${
            i === active
              ? "bg-brand-50 text-brand-700 dark:bg-brand-900/30 dark:text-brand-300"
              : "text-slate-700 hover:bg-slate-50 dark:text-slate-200 dark:hover:bg-slate-700"
          }`}
        >
          <div className="text-sm font-medium leading-tight">{r.label}</div>
          <div className="text-xs text-slate-600 dark:text-slate-300">{r.area}</div>
          {r.detail && <div className="truncate text-xs text-slate-500 dark:text-slate-400" title={r.detail}>{r.detail}</div>}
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
