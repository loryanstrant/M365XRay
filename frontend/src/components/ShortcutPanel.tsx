import { useEffect, useRef, useState, type RefObject } from "react";
import { Link, useLocation } from "react-router-dom";
import type { User } from "../api/types";
import {
  LIST_LIMIT, NAME_LIMIT, readShortcuts, reportFor, shortcutKey, validViewName, viewQuery, type Shortcut,
} from "../lib/shortcuts";

type Props = { user: User; mainRef: RefObject<HTMLElement> };
type Recent = { to: string; label: string };

function detailTarget(path: string, user: User) {
  const match = /^\/(users|groups|apps|sharepoint-sites|power-bi\/workspaces|power-platform\/environments)\/([^/]{1,512})\/?$/.exec(path);
  if (!match) return;
  const [, route, segment] = match;
  const types: Record<string, string> = {
    users: "User", groups: "Group", apps: "App", "sharepoint-sites": "Site",
    "power-bi/workspaces": "Workspace", "power-platform/environments": "Environment",
  };
  const allowed = route === "apps" ? user.is_admin :
    user.is_adoption || (route === "users" && (user.is_manager || user.has_person_view));
  if (!allowed) return;
  try {
    const id = decodeURIComponent(segment);
    // Site IDs can include a hostname and commas. Never carry over a query or hash.
    if (!/^[\w-][\w.,-]{0,255}$/.test(id)) return;
    return { to: `/${route}/${encodeURIComponent(id)}`, type: types[route] };
  } catch {
    return;
  }
}

function useRecentObjects({ mainRef, user }: Props, pathname: string) {
  const [recent, setRecent] = useState<Recent[]>([]);
  const pending = useRef<MutationObserver | null>(null);
  useEffect(() => {
    const main = mainRef.current;
    const target = detailTarget(pathname, user);
    if (!main || !target) return;
    // All six detail pages load asynchronously. Some leave the old heading
    // mounted while switching objects; wait for a new heading or updated text.
    const initial = main.querySelector("h1");
    const previous = initial?.textContent;
    const observer = new MutationObserver(() => {
      const heading = main.querySelector("h1");
      if (!heading || (heading === initial && heading.textContent === previous)) return;
      const name = heading.textContent?.trim();
      if (!name || name === "Site 360" || name === "Not set up yet" || / not found$|^Couldn't load /.test(name)) return;
      observer.disconnect();
      const entry = { to: target.to, label: `${target.type}: ${name.slice(0, 120)}` };
      setRecent((items) => [entry, ...items.filter((i) => i.to !== target.to)].slice(0, 6));
    });
    pending.current = observer;
    observer.observe(main, { childList: true, subtree: true, characterData: true });
    return () => observer.disconnect();
  }, [mainRef, pathname, user]);
  return { recent, clear: () => { pending.current?.disconnect(); setRecent([]); } };
}

function useShortcuts(account: string) {
  const [items, setItems] = useState<Shortcut[]>([]);
  // undefined while resolving the account, null for in-memory fallback.
  const [key, setKey] = useState<string | null>();
  useEffect(() => {
    let live = true;
    shortcutKey(account).then((storageKey) => {
      if (!live) return;
      setItems(readShortcuts(localStorage.getItem(storageKey)));
      setKey(storageKey);
    }).catch(() => { if (live) setKey(null); });
    return () => { live = false; };
  }, [account]);

  function update(next: Shortcut[]) {
    setItems(next);
    if (!key) return;
    try {
      if (next.length) localStorage.setItem(key, JSON.stringify(next));
      else localStorage.removeItem(key);
    } catch {
      setKey(null);
    }
  }
  return { items, key, update };
}

const action = "rounded px-1.5 py-1 font-medium text-brand-700 hover:bg-slate-100 dark:text-brand-300 dark:hover:bg-slate-700";
const link = "block min-w-0 flex-1 truncate rounded px-1.5 py-1 text-[13px] hover:bg-slate-100 dark:hover:bg-slate-700";

function SaveView({ onSave }: { onSave: (name: string) => void }) {
  const [draft, setDraft] = useState("");
  const name = draft.trim();
  const valid = validViewName(name);
  return (
    <form onSubmit={(e) => { e.preventDefault(); if (valid) onSave(name); }}>
      <label className="block px-1.5">
        View name
        <input
          className="input mt-1 w-full text-xs" value={draft} maxLength={NAME_LIMIT}
          onChange={(e) => setDraft(e.target.value)} required autoComplete="off"
          aria-describedby="view-name-hint" aria-invalid={!!draft && !valid}
        />
      </label>
      <p className="muted px-1.5 pt-1" id="view-name-hint">
        {draft && !valid ? "Use a short label with letters or numbers and simple punctuation." : "Avoid personal or sensitive details."}
      </p>
      <button type="submit" disabled={!valid} className={`${action} disabled:opacity-60`}>Save view</button>
    </form>
  );
}

function AccountPanel({ user, mainRef, account }: Props & { account: string }) {
  const { pathname, search } = useLocation();
  const { recent, clear } = useRecentObjects({ mainRef, user }, pathname);
  const { items, key, update } = useShortcuts(account);
  const path = pathname === "/" ? "/overview" : pathname;
  const report = reportFor(user, { path });
  const query = viewQuery(path, search);
  const canSave = query && reportFor(user, { path, query });
  const favourites = items.filter((i) => !i.query);
  const views = items.filter((i) => i.query);
  const favourite = favourites.find((i) => i.path === path);
  const saved = canSave && views.some((i) => i.path === path && i.query === query);
  const remove = (item: Shortcut) => update(items.filter((i) => i !== item));

  function list(heading: string, entries: Shortcut[]) {
    const visible = entries.flatMap((item) => {
      const page = reportFor(user, item);
      return page ? [{ item, page }] : [];
    });
    if (!visible.length) return null;
    return (
      <section aria-label={heading}>
        <h3 className="px-1.5 font-semibold">{heading}</h3>
        {visible.map(({ item, page }) => {
          const label = item.name ?? page.label;
          const to = item.query ? `${page.to}?${item.query}` : page.to;
          return (
            <div key={to} className="flex items-center">
              <Link to={to} className={link} title={item.name ? `${label} · ${page.label}` : label}>
                {label}
                {item.name && <span className="muted block truncate text-xs">{page.label}</span>}
              </Link>
              <button type="button" aria-label={`Remove ${label}`} title={`Remove ${label}`}
                className={`${action} w-7 shrink-0 text-base`} onClick={() => remove(item)}>×</button>
            </div>
          );
        })}
      </section>
    );
  }

  return (
    <div className="space-y-2 px-1 pb-2 text-xs text-slate-700 dark:text-slate-200">
      {report && key !== undefined ? (
        <div>
          <p className="truncate px-1.5 font-semibold" title={report.label}>{report.label}</p>
          {favourite || favourites.length < LIST_LIMIT ? (
            <button type="button" className={action}
              onClick={() => favourite ? remove(favourite) : update([{ path }, ...items])}>
              {favourite ? "Remove from favourites" : "Add to favourites"}
            </button>
          ) : <p className="muted px-1.5">Remove a favourite to add another.</p>}
          {query && canSave && !saved && views.length < LIST_LIMIT ? (
            <SaveView key={`${path}?${query}`} onSave={(name) => update([{ path, query, name }, ...items])} />
          ) : report.supportsViews && (
            <p className="muted px-1.5" role="status">
              {saved ? "View saved." : views.length >= LIST_LIMIT ? "Remove a view to save another." :
                search ? "Can’t save these filters. Try preset options without search text or IDs." :
                "Choose a supported URL filter to save a view."}
            </p>
          )}
        </div>
      ) : !report && <p className="muted px-1.5">Open a report to add a favourite or save a filtered view.</p>}
      {list("Favourites", favourites)}
      {list("Saved views", views)}
      <section aria-label="Recent objects">
        <div className="flex items-center justify-between">
          <h3 className="px-1.5 font-semibold">Recent objects</h3>
          {!!recent.length && <button type="button" className={action} aria-label="Clear recent objects" onClick={clear}>Clear</button>}
        </div>
        {recent.map((item) => <Link key={item.to} to={item.to} title={item.label} className={link}>{item.label}</Link>)}
        {!recent.length && <p className="muted px-1.5">No objects viewed yet.</p>}
      </section>
      <p className="muted px-1.5" role="status">
        {key === null ? "Storage unavailable. Changes last until reload or sign-out." :
          "Saved for your account in this browser: report paths and, for views, names and preset URL filters."}
        {" "}Recent objects clear on reload or sign-out.
      </p>
    </div>
  );
}

export default function ShortcutPanel(props: Props) {
  const { username, upn, has_person_view, is_manager, is_adoption, is_admin } = props.user;
  const account = JSON.stringify([has_person_view, username, upn]);
  // Drop all component state synchronously on an identity or permission change.
  return <AccountPanel key={`${account}:${is_manager}:${is_adoption}:${is_admin}`} account={account} {...props} />;
}
