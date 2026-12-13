import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";
import { inventoryScopes, SEARCH_PAGE_SIZE, type InventoryMatch, type InventoryPage } from "../lib/inventorySearch";
import AskAboutButton from "./AskAboutButton";
import ProductMark from "./ProductMark";

type Scope = ReturnType<typeof inventoryScopes>[number];
type Batch = InventoryPage & { page: number; loading?: boolean; failed?: boolean };
type Ask = (question: string) => void;
const accent = "font-medium text-brand-700 dark:text-brand-300";

export default function InventoryFinder({ ask }: { ask?: Ask }) {
  const { user, loading } = useAuth();
  const { state } = useLocation();
  const [value, setValue] = useState<string>(() => typeof state?.find === "string" ? state.find : "");
  const input = useRef<HTMLInputElement>(null);
  const query = value.trim();
  const scopes = useMemo(() => inventoryScopes(loading ? null : user), [loading, user]);
  return (
    <div className="space-y-6">
      <div className="relative">
        <input ref={input} type="text" aria-label="Find an item" maxLength={200} autoComplete="off"
          placeholder="Search your Microsoft 365 inventory" value={value} onChange={(e) => setValue(e.target.value)}
          className="w-full rounded-xl border border-slate-300 bg-white py-3 pl-5 pr-12 text-lg focus:border-brand-500 focus:outline-none focus:ring-1 focus:ring-brand-500 dark:border-slate-600 dark:bg-slate-900" />
        {value && <button type="button" aria-label="Clear search" className="muted absolute inset-y-0 right-0 px-5 text-xl"
          onClick={() => { setValue(""); input.current?.focus(); }}>×</button>}
      </div>
      {query.length < 2 ? <>
        <SearchStatus>Type at least 2 characters to search.</SearchStatus>
        <p className="muted text-sm">{scopes.map((s) => s.label).join(" · ")}</p>
      </> :
        !loading && user && <Matches key={JSON.stringify([user.username, user.is_admin, user.is_adoption, query])}
          scopes={scopes} query={query} ask={ask} />}
    </div>
  );
}

function SearchStatus({ children }: { children: string }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-2">
      <p role="status" className="text-lg font-semibold">{children}</p>
      <span className="muted text-sm">Direct inventory search　·　No AI used</span>
    </div>
  );
}

function Matches({ scopes, query, ask }: { scopes: Scope[]; query: string; ask?: Ask }) {
  const [batches, setBatches] = useState<Record<string, Batch>>({});
  const [selection, setSelection] = useState<InventoryMatch>();
  const controller = useRef<AbortController | null>(null);

  async function load(scope: Scope, signal: AbortSignal, previous?: Batch) {
    const page = (previous?.page ?? 0) + 1;
    const base = previous ?? { results: [], page: 0, total: 0, omitted: 0 };
    const update = (batch: Batch) => {
      if (!signal.aborted) setBatches((prev) => ({ ...prev, [scope.id]: batch }));
    };
    update({ ...base, loading: true, failed: false });
    try {
      const data = await scope.search(query, page, signal);
      update({ page, total: data.total, omitted: base.omitted + data.omitted, results: [...base.results, ...data.results] });
    } catch {
      update({ ...base, failed: true, loading: false });
    }
  }

  useEffect(() => {
    const current = new AbortController();
    controller.current = current;
    const timer = window.setTimeout(() => {
      for (const scope of scopes) void load(scope, current.signal);
    }, 300);
    return () => { window.clearTimeout(timer); current.abort(); };
  }, [scopes, query]);

  const rows = scopes.flatMap((s) => batches[s.id]?.results ?? []);
  const selected = selection && rows.includes(selection) ? selection : rows[0];
  const pending = scopes.some((s) => !batches[s.id] || batches[s.id].loading);
  const total = Object.values(batches).reduce((n, b) => n + b.total, 0);
  const omitted = Object.values(batches).reduce((n, b) => n + b.omitted, 0);
  const failed = scopes.filter((s) => batches[s.id]?.failed);
  const question = selected?.area === "Team"
    ? `Does the team “${selected.label}” have external guests?`
    : `What do we know about the ${selected?.area} “${selected?.label}”?`;

  return (
    <>
      <SearchStatus>
        {pending ? "Searching inventory…" : total ? `${total.toLocaleString()} ${total === 1 ? "match" : "matches"}` :
          failed.length ? "Search incomplete" : "No matches. Try another name or email address."}
      </SearchStatus>
      {omitted > 0 && <p className="muted text-sm">{omitted} hidden without a client ID.</p>}
      {failed.length > 0 && <p role="alert">Could not search: {failed.map((s) => s.label).join(", ")}.</p>}
      {selected && (
        <div className="grid gap-5 lg:grid-cols-[1.42fr_1fr]">
          <div className="max-h-[40dvh] min-w-0 space-y-2 overflow-y-auto rounded-xl border border-slate-200 bg-white p-2.5 dark:border-slate-700 dark:bg-slate-900 lg:max-h-[60dvh]">
            {rows.map((row, i) => (
              <button key={`${row.to}-${i}`} type="button" aria-pressed={row === selected} onClick={() => setSelection(row)}
                className="flex w-full items-center gap-4 rounded-xl px-4 py-3 text-left hover:bg-slate-50 aria-pressed:bg-brand-50 dark:hover:bg-slate-800 dark:aria-pressed:bg-brand-900/40">
                <ProductMark entry={row} className="h-10 w-10" />
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-lg font-medium">{row.label}</span>
                  <span className="muted block truncate text-sm">{row.area} · {row.facts.Members != null ? `${row.facts.Members} members` : row.detail}</span>
                </span>
                <span aria-hidden className={accent}>›</span>
              </button>
            ))}
          </div>
          <section aria-label="Item preview" aria-live="polite"
            className="flex min-w-0 flex-col gap-6 rounded-xl border border-slate-200 bg-white p-6 [overflow-wrap:anywhere] dark:border-slate-700 dark:bg-slate-900">
            <div className="flex items-center gap-4">
              <ProductMark entry={selected} className="h-11 w-11" />
              <div className="min-w-0">
                <h2 className="text-xl font-semibold">{selected.label}</h2>
                <p className="muted text-sm">{selected.detail}</p>
              </div>
            </div>
            <dl className="space-y-5">
              {Object.entries(selected.facts).map(([label, value]) => (
                <div key={label} className="grid grid-cols-2 gap-3">
                  <dt className="muted text-sm">{label}</dt><dd className="font-medium">{value ?? "Not collected"}</dd>
                </div>
              ))}
            </dl>
            <div className="mt-auto flex flex-wrap items-center gap-3">
              <Link className="btn-primary" to={selected.to}>Open {selected.area === "Team" ? "Team 360" : selected.area}</Link>
              {ask && (selected.about ? <AskAboutButton key={selected.to} {...selected.about} /> :
                <button type="button" className={accent} onClick={() => ask(question)}>Ask about this →</button>)}
            </div>
          </section>
        </div>
      )}
      {scopes.map((scope) => {
        const batch = batches[scope.id];
        if (!batch || batch.loading || (!batch.failed && batch.page * SEARCH_PAGE_SIZE >= batch.total)) return null;
        return <button key={scope.id} type="button" className={`${accent} mr-4 text-sm`}
          onClick={() => { if (controller.current) void load(scope, controller.current.signal, batch); }}>
          {batch.failed ? "Retry" : "Show more"} {scope.label}
        </button>;
      })}
      {ask && selected && (
        <button type="button" onClick={() => ask(question)}
          className="flex w-full flex-wrap items-center gap-4 rounded-xl border border-slate-200 bg-brand-50 p-6 text-left dark:border-slate-700 dark:bg-brand-900/30">
          <span className={accent}>Suggested question</span>
          <span className="min-w-0 flex-auto [overflow-wrap:anywhere]">{question}</span>
          <span className={accent}>Ask →</span>
        </button>
      )}
    </>
  );
}
