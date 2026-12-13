import { PageSearchBox, usePageSearch } from "./PageSearch";
import { searchablePages } from "../lib/pageSearch";
import {
  type ReactNode,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { NavLink, useLocation } from "react-router-dom";
import { useAuth, type User } from "../auth/AuthContext";
import { useShowUnbuilt } from "../hooks/useShowUnbuilt";
import { useAskStatus } from "../hooks/useAskStatus";
import {
  NAV_OPEN_KEY,
  isUnbuilt,
  navSections,
  readOpenSections,
  sectionForPath,
  type RoleFlags,
} from "../lib/navSections";
import { useTheme } from "../theme/ThemeContext";
import CustomerLogo, { useHasCustomerBranding } from "./CustomerLogo";
import SvgDefs from "./SvgDefs";
import MenuIcon from "./MenuIcon";
import ShortcutPanel from "./ShortcutPanel";

function navClass({ isActive }: { isActive: boolean }, nested = false): string {
  return [
    "flex items-center gap-2 rounded-lg px-2 py-2 transition-colors",
    nested ? "text-[13px]" : "text-sm font-medium",
    isActive
      ? "bg-brand-600 text-white"
      : "text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-300 dark:hover:bg-slate-700 dark:hover:text-white",
  ].join(" ");
}

/** A page that is not built yet: greyed out, not a link, with shape plus word. */
function UnbuiltItem({ label, nested }: { label: string; nested: boolean }) {
  return (
    <div
      aria-disabled="true"
      title="Not built yet"
      className={`flex cursor-not-allowed items-center justify-between gap-2 rounded-lg px-3 py-2 text-slate-400 dark:text-slate-500 ${
        nested ? "text-[13px]" : "text-sm"
      }`}
    >
      <span className="min-w-0 truncate">{label}</span>
      <span className="flex shrink-0 items-center gap-1 rounded border border-slate-200 px-1.5 py-0.5 text-[10px] uppercase tracking-wide dark:border-slate-600">
        <span aria-hidden>{"◇"}</span> Not built yet
      </span>
    </div>
  );
}

function BrandMark() {
  return (
    <img src="/app-logo.png" alt="M365 X-Ray" className="h-9 w-9 shrink-0 rounded-lg object-contain" />
  );
}

// Storage being unavailable (a locked-down private window) must not take the
// menu down: it just isn't remembered for next time.
function rememberOpen(state: Record<string, boolean>): Record<string, boolean> {
  try {
    localStorage.setItem(NAV_OPEN_KEY, JSON.stringify(state));
  } catch {
    /* not remembered */
  }
  return state;
}

function loadOpen(): Record<string, boolean> {
  try {
    return readOpenSections(localStorage.getItem(NAV_OPEN_KEY));
  } catch {
    return {};
  }
}

function NavSectionToggle({
  icon,
  label,
  open,
  here,
  controls,
  onToggle,
}: {
  icon: string;
  label: string;
  open: boolean;
  here: boolean;
  controls: string;
  onToggle: () => void;
}) {
  return (
    <button
      type="button"
      aria-expanded={open}
      aria-controls={controls}
      onClick={(e) => {
        // Folding a section is not leaving the page, so it must not close the
        // mobile drawer.
        e.stopPropagation();
        onToggle();
      }}
      className={`flex w-full items-center gap-2 rounded-lg px-2 py-2 text-left text-sm font-medium transition-colors ${
        here && !open ? "bg-brand-600 text-white" :
        "text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-slate-700"
      }`}
    >
      {icon === "shortcuts" ? <span aria-hidden className="w-4 text-base leading-none">☆</span> : <MenuIcon name={icon} />}
      <span className="min-w-0 flex-1">{label}</span>
      {here && !open && <span title="Contains the current page">●<span className="sr-only"> Current section</span></span>}
      <svg aria-hidden="true" viewBox="0 0 16 16" className={`h-3 w-3 shrink-0 ${open ? "rotate-90" : ""}`}>
        <path d="m5 2 6 6-6 6" fill="none" stroke="currentColor" strokeWidth="1.6" />
      </svg>
    </button>
  );
}

export default function Layout({ children }: { children: ReactNode }) {
  const { user: rawUser, logout } = useAuth();
  const user = rawUser as (User & RoleFlags) | null;
  const { theme, toggle } = useTheme();
  const hasCustomerBranding = useHasCustomerBranding();
  const primaryName = user?.display_name ?? user?.upn ?? user?.username;
  const identifier = user?.upn ?? user?.username;
  // Below md the sidebar becomes an off-canvas drawer.
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const drawerRef = useRef<HTMLElement>(null);
  const toggleRef = useRef<HTMLButtonElement>(null);
  const mainRef = useRef<HTMLElement>(null);
  const { pathname } = useLocation();

  const [showUnbuilt] = useShowUnbuilt();
  const reports = !!user?.is_adoption;
  const { available: askAvailable } = useAskStatus(reports);
  const sections = useMemo(
    () =>
      navSections(user, showUnbuilt)
        .map((s) => ({ ...s, items: s.items.filter((i) => i.to !== "/ask" || askAvailable) }))
        .filter((s) => s.items.length > 0),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [user?.is_admin, user?.is_adoption, user?.is_manager, user?.has_person_view, !!user, showUnbuilt, askAvailable],
  );
  const activeSection = sectionForPath(sections, pathname);
  const searchEntries = useMemo(() => searchablePages(sections, user), [sections, user]);
  const pageSearch = usePageSearch(searchEntries, () => setMobileNavOpen(false));
  const searching = reports && pageSearch.query.trim().length > 0;
  const [openSections, setOpenSections] = useState<Record<string, boolean>>(loadOpen);
  const arrivedFrom = useRef<string | null>(null);

  // Arriving in a section opens it, so the page you are on is visible. The one
  // exception is a section you folded away while standing in it: reloading
  // keeps the fold (the heading shows a dot instead). Walking away and coming
  // back opens it again.
  useEffect(() => {
    if (!activeSection) return;
    const movedHere = arrivedFrom.current !== null && arrivedFrom.current !== activeSection;
    arrivedFrom.current = activeSection;
    setOpenSections((prev) => {
      if (prev[activeSection]) return prev;
      if (!movedHere && prev[activeSection] === false) return prev;
      return rememberOpen({ ...prev, [activeSection]: true });
    });
  }, [activeSection]);

  const toggleSection = useCallback((id: string) => {
    setOpenSections((prev) => rememberOpen({ ...prev, [id]: !prev[id] }));
  }, []);

  // <main> scrolls, not the window, so every page opens at its own top.
  useLayoutEffect(() => {
    if (mainRef.current) mainRef.current.scrollTop = 0;
  }, [pathname]);

  const closeNav = useCallback(() => {
    setMobileNavOpen(false);
    toggleRef.current?.focus();
  }, []);

  useEffect(() => {
    const main = mainRef.current;
    if (!mobileNavOpen) {
      main?.removeAttribute("inert");
      return;
    }
    main?.setAttribute("inert", "");
    drawerRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") closeNav();
    };
    const wide = window.matchMedia("(min-width: 768px)");
    const onWide = () => wide.matches && setMobileNavOpen(false);
    window.addEventListener("keydown", onKey);
    wide.addEventListener("change", onWide);
    return () => {
      window.removeEventListener("keydown", onKey);
      wide.removeEventListener("change", onWide);
      main?.removeAttribute("inert");
    };
  }, [mobileNavOpen, closeNav]);

  return (
    <div className="flex h-dvh min-h-0 flex-col overflow-hidden md:flex-row">
      <SvgDefs />
      <header className="flex items-center gap-3 border-b border-slate-200 px-4 py-3 dark:border-slate-700 md:hidden">
        <button
          type="button"
          ref={toggleRef}
          onClick={() => (mobileNavOpen ? closeNav() : setMobileNavOpen(true))}
          aria-expanded={mobileNavOpen}
          aria-controls="app-sidebar"
          aria-label={mobileNavOpen ? "Close the menu" : "Open the menu"}
          className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-slate-200 text-slate-600 hover:bg-slate-50 dark:border-slate-600 dark:text-slate-300 dark:hover:bg-slate-700"
        >
          <span aria-hidden>{mobileNavOpen ? "\u2715" : "\u2630"}</span>
        </button>
        <BrandMark />
        <span className="text-sm font-semibold text-slate-900 dark:text-white">M365 X-Ray</span>
      </header>
      {mobileNavOpen && (
        <button
          type="button"
          aria-label="Close the menu"
          className="fixed inset-0 z-30 bg-slate-900/40 md:hidden"
          onClick={closeNav}
        />
      )}
      <aside
        id="app-sidebar"
        ref={drawerRef}
        tabIndex={-1}
        className={`fixed inset-y-0 left-0 z-40 flex w-60 shrink-0 flex-col overflow-hidden border-r border-slate-200 bg-white shadow-xl transition-transform duration-200 dark:border-slate-700 dark:bg-slate-800 md:static md:z-auto md:translate-x-0 md:shadow-none md:transition-none ${
          mobileNavOpen ? "translate-x-0" : "-translate-x-full"
        }`}
      >
        {/* The organisation's own logo (customer branding, kept by decision on
            2026-12-08), in its own strip above the product mark. */}
        {hasCustomerBranding && (
          <div className="flex items-center border-b border-slate-200 px-5 py-3 dark:border-slate-700">
            <CustomerLogo placement="sidebar" />
          </div>
        )}
        <div className="flex items-center gap-3 px-5 py-5">
          <BrandMark />
          <div>
            <div className="text-sm font-semibold text-brand-600 dark:text-brand-500">M365</div>
            <div className="text-lg font-bold leading-tight text-slate-900 dark:text-white">
              X-Ray
            </div>
          </div>
        </div>
        {reports && <PageSearchBox
          value={pageSearch.query}
          onChange={pageSearch.setQuery}
          results={pageSearch.results}
          onOpen={pageSearch.open}
        />}
        <nav
          hidden={searching}
          className="min-h-0 flex-1 overflow-y-auto px-3 pb-2"
          onClick={(event) => {
            if ((event.target as Element).closest("a")) closeNav();
          }}
        >
          {reports && user && (
            <div className="mb-1 border-b border-slate-200 pb-1 dark:border-slate-700">
              <NavSectionToggle
                icon="shortcuts"
                label="Shortcuts"
                open={!!openSections.shortcuts}
                here={false}
                controls="nav-section-shortcuts"
                onToggle={() => toggleSection("shortcuts")}
              />
              <div id="nav-section-shortcuts" hidden={!openSections.shortcuts}>
                <ShortcutPanel user={user} mainRef={mainRef} />
              </div>
            </div>
          )}
          {sections.map((section) => {
            const primary = section.id === "at-a-glance" || section.id === "you";
            if (primary || (section.items.length === 1 && section.id !== "administration")) {
              return (
                <div key={section.id} className={primary ? "mb-2 border-b border-slate-200 pb-2 dark:border-slate-700" : ""}>
                  {section.items.map((item) =>
                    isUnbuilt(item) ? (
                      <UnbuiltItem key={item.to} label={item.label} nested={false} />
                    ) : (
                      <NavLink key={item.to} to={item.to} className={navClass}>
                        <MenuIcon name={primary ? item.to : section.id} />
                        {item.label}
                      </NavLink>
                    ),
                  )}
                </div>
              );
            }
            const open = openSections[section.id] ?? false;
            const panelId = `nav-section-${section.id}`;
            return (
              <div key={section.id}>
                <NavSectionToggle
                  icon={section.id}
                  label={section.label}
                  open={open}
                  here={section.id === activeSection}
                  controls={panelId}
                  onToggle={() => toggleSection(section.id)}
                />
                {/* Hidden rather than removed, so aria-controls always points at something. */}
                <div id={panelId} hidden={!open} className="ml-4 border-l border-slate-200 pb-1 pl-2 dark:border-slate-700">
                  {section.items.map((item) =>
                    isUnbuilt(item) ? (
                      <UnbuiltItem key={item.to} label={item.label} nested />
                    ) : (
                      <NavLink
                        key={item.to}
                        to={item.to}
                        end={item.to === "/about"}
                        className={(state) => navClass(state, true)}
                      >
                        {item.overview ? "Overview" : item.label}
                      </NavLink>
                    ),
                  )}
                </div>
              </div>
            );
          })}
        </nav>
        <div className="shrink-0 space-y-2 border-t border-slate-200 px-4 py-3 text-sm dark:border-slate-700">
          <button
            onClick={toggle}
            className="flex w-full items-center justify-between rounded-lg border border-slate-200 px-3 py-1.5 text-sm text-slate-600 hover:bg-slate-50 dark:border-slate-600 dark:text-slate-300 dark:hover:bg-slate-700"
          >
            <span>{theme === "dark" ? "Dark" : "Light"} mode</span>
            <MenuIcon name={theme} />
          </button>
          <div>
            <div
              className="truncate font-medium text-slate-800 dark:text-slate-100"
              title={primaryName}
            >
              {primaryName}
            </div>
            {/* The UPN, when it says something the name above does not. */}
            {identifier && identifier !== primaryName && (
              <div
                className="truncate text-xs text-slate-400 dark:text-slate-500"
                title={identifier}
              >
                {identifier}
              </div>
            )}
            <div className="mb-2 text-xs uppercase tracking-wide text-slate-500 dark:text-slate-400">
              {user?.role}
            </div>
            <button
              onClick={logout}
              className="flex w-full items-center justify-between rounded-lg border border-slate-200 px-3 py-1.5 text-sm text-slate-600 hover:bg-slate-50 dark:border-slate-600 dark:text-slate-300 dark:hover:bg-slate-700"
            >
              Sign out
              <MenuIcon name="logout" />
            </button>
          </div>
        </div>
      </aside>
      <main ref={mainRef} className="min-h-0 min-w-0 flex-1 overflow-auto">
        <div className="mx-auto w-full max-w-[1600px] p-4 sm:p-5 xl:p-8">{children}</div>
      </main>
    </div>
  );
}
