import { type ReactNode } from "react";
import { NavLink } from "react-router-dom";
import { useAuth, type User } from "../auth/AuthContext";
import { useTheme } from "../theme/ThemeContext";
import CustomerLogo, { useHasCustomerBranding } from "./CustomerLogo";
import SvgDefs from "./SvgDefs";

// ---------------------------------------------------------------------------
// Navigation skeleton (docs/plan/insights.md → Navigation).
//
// Every entry names the role it is for and is shown when the signed-in person
// holds that role (see canSee). Entries with no audience are for everyone
// signed in (About). Entries marked `ready: false` are sections
// whose collectors and pages do not exist yet: they stay hidden until the
// issue that builds them flips the flag (and adds the route in App.tsx).
//
// The front end only hides what the server already refuses — this list is a
// convenience, not access control (docs/plan/access-model.md).
// ---------------------------------------------------------------------------

export type NavAudience = "person" | "manager" | "adoption" | "admin";

interface NavLinkEntry {
  label: string;
  to: string;
  audience?: NavAudience;
  /** False until the page exists. Omitted means ready. */
  ready?: boolean;
}

interface NavGroupEntry {
  label: string;
  items: NavLinkEntry[];
}

type NavEntry = NavLinkEntry | NavGroupEntry;

// Primary pages, in the plan's order.
const PRIMARY_NAV: NavEntry[] = [
  { label: "Overview", to: "/overview", audience: "adoption" },
  { label: "Concerns", to: "/concerns", audience: "admin", ready: false },
  {
    label: "People",
    items: [
      { label: "Users", to: "/users", audience: "adoption", ready: false },
      { label: "Guests", to: "/guests", audience: "adoption", ready: false },
      { label: "Managers", to: "/managers", audience: "adoption", ready: false },
    ],
  },
  { label: "Groups & Teams", to: "/groups", audience: "adoption", ready: false },
  { label: "SharePoint & OneDrive", to: "/sharepoint", audience: "adoption", ready: false },
  { label: "Devices", to: "/devices", audience: "admin", ready: false },
  { label: "Licences", to: "/licences", audience: "adoption", ready: false },
  {
    label: "Apps & access",
    items: [
      { label: "App registrations", to: "/apps", audience: "admin", ready: false },
      {
        label: "Service principals",
        to: "/service-principals",
        audience: "admin",
        ready: false,
      },
      { label: "Admin roles", to: "/admin-roles", audience: "admin", ready: false },
      { label: "Cross-tenant", to: "/cross-tenant", audience: "admin", ready: false },
    ],
  },
  { label: "Bookings", to: "/bookings", audience: "adoption", ready: false },
  { label: "Power Platform", to: "/power-platform", audience: "adoption", ready: false },
  { label: "Power BI", to: "/power-bi", audience: "adoption", ready: false },
  { label: "Activity", to: "/activity", audience: "adoption", ready: false },
  { label: "My footprint", to: "/me", audience: "person", ready: false },
  { label: "My team", to: "/my-team", audience: "manager", ready: false },
];

// Admin-only pages, then Setup guide, then About (UI standard §4).
const ADMIN_NAV: NavLinkEntry[] = [
  { label: "Admin overview", to: "/admin-overview", audience: "admin" },
  { label: "Settings", to: "/settings", audience: "admin" },
  { label: "Run history", to: "/run-history", audience: "admin" },
];

const HELP_NAV: NavLinkEntry[] = [
  { label: "Setup guide", to: "/help", audience: "admin" },
  { label: "About", to: "/about" },
];

// The role flags come from `/auth/me` (issue #4): is_admin, is_adoption (admin
// implies adoption), is_manager, has_person_view (only with an Entra object
// ID). Read defensively, since the User type gains them in that issue.
type RoleFlags = Partial<{
  is_admin: boolean;
  is_adoption: boolean;
  is_manager: boolean;
  has_person_view: boolean;
}>;

// Admins do not bypass the person and manager checks: a local admin has no
// directory identity, and the API refuses /me/* and /team/* without one.
// (Admin implies adoption on the server, so admins still see adoption pages.)
function canSee(user: (User & RoleFlags) | null, entry: NavLinkEntry): boolean {
  if (entry.ready === false || !user) return false;
  switch (entry.audience) {
    case undefined:
      return true;
    case "admin":
      return !!user?.is_admin;
    case "adoption":
      return !!user?.is_adoption;
    case "manager":
      return !!(user?.is_manager || user?.is_adoption);
    case "person":
      return !!user?.has_person_view;
    default:
      return false;
  }
}

function navClass({ isActive }: { isActive: boolean }): string {
  return [
    "block rounded-lg px-3 py-2 text-sm font-medium transition-colors",
    isActive
      ? "bg-brand-600 text-white"
      : "text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-300 dark:hover:bg-slate-700 dark:hover:text-white",
  ].join(" ");
}

function NavSectionLabel({ children }: { children: ReactNode }) {
  return (
    <div className="px-3 pb-1 pt-4 text-xs font-semibold uppercase tracking-wide text-slate-400 dark:text-slate-500">
      {children}
    </div>
  );
}

function NavLinks({ entries }: { entries: NavLinkEntry[] }) {
  return (
    <>
      {entries.map((e) => (
        <NavLink key={e.to} to={e.to} className={navClass}>
          {e.label}
        </NavLink>
      ))}
    </>
  );
}

export default function Layout({ children }: { children: ReactNode }) {
  const { user: rawUser, logout } = useAuth();
  const user = rawUser as (User & RoleFlags) | null;
  const { theme, toggle } = useTheme();
  const hasCustomerBranding = useHasCustomerBranding();
  const primaryName = user?.display_name ?? user?.upn ?? user?.username;
  const identifier = user?.upn ?? user?.username;

  const visible = (entries: NavLinkEntry[]) => entries.filter((e) => canSee(user, e));
  const admin = visible(ADMIN_NAV);
  const help = visible(HELP_NAV);

  return (
    <div className="flex h-full">
      <SvgDefs />
      <aside className="flex w-60 shrink-0 flex-col border-r border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-800">
        {/* The organisation's own logo (customer branding, kept by decision on
            2026-12-08), above the product mark and separated from it by a
            hairline. Its own strip rather than a square beside the product
            mark, because corporate logos are usually wide wordmarks. */}
        {hasCustomerBranding && (
          <div className="flex items-center border-b border-slate-200 px-5 py-3 dark:border-slate-700">
            <CustomerLogo placement="sidebar" />
          </div>
        )}
        <div className="flex items-center gap-3 px-5 py-5">
          <img
            src="/app-logo.png"
            alt="M365 X-Ray"
            className="h-8 w-8 shrink-0 object-contain"
          />
          <div>
            <div className="text-sm font-semibold text-brand-600 dark:text-brand-500">M365</div>
            <div className="text-lg font-bold leading-tight text-slate-900 dark:text-white">
              X-Ray
            </div>
          </div>
        </div>
        <nav className="flex-1 space-y-1 overflow-y-auto px-3 pb-4">
          {PRIMARY_NAV.map((entry) => {
            if ("items" in entry) {
              const items = visible(entry.items);
              if (items.length === 0) return null;
              return (
                <div key={entry.label}>
                  <NavSectionLabel>{entry.label}</NavSectionLabel>
                  <div className="space-y-1">
                    <NavLinks entries={items} />
                  </div>
                </div>
              );
            }
            return canSee(user, entry) ? (
              <NavLink key={entry.to} to={entry.to} className={navClass}>
                {entry.label}
              </NavLink>
            ) : null;
          })}

          {admin.length > 0 && (
            <>
              <NavSectionLabel>Administration</NavSectionLabel>
              <NavLinks entries={admin} />
            </>
          )}

          {help.length > 0 && (
            <>
              <NavSectionLabel>Help</NavSectionLabel>
              <NavLinks entries={help} />
            </>
          )}
        </nav>
        <div className="space-y-3 border-t border-slate-200 px-4 py-4 text-sm dark:border-slate-700">
          <button
            onClick={toggle}
            className="flex w-full items-center justify-between rounded-lg border border-slate-200 px-3 py-1.5 text-sm text-slate-600 hover:bg-slate-50 dark:border-slate-600 dark:text-slate-300 dark:hover:bg-slate-700"
          >
            <span>{theme === "dark" ? "Dark" : "Light"} mode</span>
            <span aria-hidden>{theme === "dark" ? "🌙" : "☀️"}</span>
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
            <div className="mb-3 mt-1 text-xs uppercase tracking-wide text-slate-400 dark:text-slate-500">
              {user?.role}
            </div>
            <button
              onClick={logout}
              className="w-full rounded-lg border border-slate-200 px-3 py-1.5 text-sm text-slate-600 hover:bg-slate-50 dark:border-slate-600 dark:text-slate-300 dark:hover:bg-slate-700"
            >
              Sign out
            </button>
          </div>
        </div>
      </aside>
      <main className="min-w-0 flex-1 overflow-auto">
        <div className="mx-auto w-full max-w-[1600px] px-8 py-8">{children}</div>
      </main>
    </div>
  );
}
