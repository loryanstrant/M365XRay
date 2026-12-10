// The left-hand menu, as data.
//
// Same approach as the Microsoft Copilot Insights sidebar: the menu is
// described once here, the sidebar renders it, and groups fold so the menu
// stays short as phases add pages. Groups remember whether they are open and
// open themselves for the page on screen.
//
// Every entry names the role it is for and is shown when the signed-in person
// holds that role (see canSee). Entries with no audience are for everyone
// signed in. Entries marked `ready: false` are pages whose collectors do not
// exist yet: they stay hidden until the issue that builds them removes the
// flag (and adds the route in App.tsx). The front end only hides what the
// server already refuses; this is a convenience, not access control
// (docs/plan/access-model.md).
//
// Adding a page: add an entry to the right group (or a new group) below. A
// group with one visible page is shown as a plain link, with no heading.

export type NavAudience = "person" | "manager" | "adoption" | "admin";

export interface NavItem {
  label: string;
  to: string;
  audience?: NavAudience;
  /** False until the page exists. Omitted means ready. */
  ready?: boolean;
}

export interface NavSection {
  id: string;
  label: string;
  items: NavItem[];
}

// The role flags come from `/auth/me`: is_admin, is_adoption (admin implies
// adoption), is_manager, has_person_view (only with an Entra object ID).
export type RoleFlags = Partial<{
  is_admin: boolean;
  is_adoption: boolean;
  is_manager: boolean;
  has_person_view: boolean;
}>;

export const NAV: NavSection[] = [
  {
    id: "at-a-glance",
    label: "At a glance",
    items: [
      { label: "Overview", to: "/overview", audience: "adoption" },
      { label: "Concerns", to: "/concerns", audience: "admin" },
    ],
  },
  {
    id: "people",
    label: "People",
    items: [
      { label: "Users", to: "/users", audience: "adoption" },
      { label: "Guests", to: "/guests", audience: "adoption" },
      { label: "Users by manager", to: "/managers", audience: "manager" },
    ],
  },
  {
    id: "workloads",
    label: "Workloads",
    items: [
      { label: "Groups & Teams", to: "/groups", audience: "adoption" },
      { label: "Groups overview", to: "/groups-overview", audience: "adoption" },
      { label: "Teams overview", to: "/teams-overview", audience: "adoption" },
      { label: "Group activity", to: "/group-activity", audience: "adoption" },
      { label: "Planner", to: "/planner", audience: "adoption" },
      { label: "Shared channels", to: "/shared-channels", audience: "adoption" },
      { label: "Teams apps and permissions", to: "/teams-apps", audience: "admin" },
      { label: "SharePoint & OneDrive", to: "/sharepoint", audience: "adoption" },
      { label: "SharePoint sites", to: "/sharepoint-sites", audience: "adoption" },
      { label: "SharePoint lists", to: "/sharepoint-lists", audience: "adoption" },
      { label: "Media files", to: "/media-files", audience: "admin" },
      { label: "OneDrive accounts", to: "/onedrive-accounts", audience: "adoption" },
      { label: "Loop and Whiteboard files", to: "/onedrive-files", audience: "admin" },
      { label: "Calendar sharing", to: "/calendar-sharing", audience: "admin" },
      { label: "Bookings", to: "/bookings", audience: "adoption" },
      { label: "Power Platform", to: "/power-platform", audience: "adoption" },
      { label: "Power BI", to: "/power-bi", audience: "adoption" },
      { label: "Activity", to: "/activity", audience: "adoption" },
    ],
  },
  {
    id: "devices-licences",
    label: "Devices & licences",
    items: [
      { label: "Devices", to: "/devices", audience: "admin" },
      { label: "Licences", to: "/licences", audience: "adoption" },
    ],
  },
  {
    id: "apps-access",
    label: "Apps & access",
    items: [
      { label: "App registrations", to: "/apps", audience: "admin" },
      { label: "Service principals", to: "/service-principals", audience: "admin" },
      { label: "Admin roles", to: "/admin-roles", audience: "admin" },
      { label: "Cross-tenant", to: "/cross-tenant", audience: "admin" },
      { label: "Permission catalogue", to: "/permissions", audience: "admin" },
    ],
  },
  {
    id: "you",
    label: "You",
    items: [
      { label: "My footprint", to: "/me", audience: "person" },
      { label: "My team", to: "/my-team", audience: "manager" },
    ],
  },
  {
    id: "administration",
    label: "Administration",
    items: [
      { label: "Admin overview", to: "/admin-overview", audience: "admin" },
      { label: "Settings", to: "/settings", audience: "admin" },
      { label: "Run history", to: "/run-history", audience: "admin" },
      { label: "Setup guide", to: "/help", audience: "admin" },
    ],
  },
  {
    id: "help",
    label: "Help",
    items: [{ label: "About", to: "/about" }],
  },
];

// Admins do not bypass the person and manager checks: a local admin has no
// directory identity, and the API refuses /me/* and /team/* without one.
// (Admin implies adoption on the server, so admins still see adoption pages.)
export function canSee(user: RoleFlags | null | undefined, entry: NavItem): boolean {
  if (entry.ready === false || !user) return false;
  switch (entry.audience) {
    case undefined:
      return true;
    case "admin":
      return !!user.is_admin;
    case "adoption":
      return !!user.is_adoption;
    case "manager":
      return !!(user.is_manager || user.is_adoption);
    case "person":
      return !!user.has_person_view;
    default:
      return false;
  }
}

/** The sections this person may see, with only the pages they may see. */
export function navSections(user: RoleFlags | null | undefined): NavSection[] {
  return NAV.map((s) => ({ ...s, items: s.items.filter((i) => canSee(user, i)) })).filter(
    (s) => s.items.length > 0,
  );
}

/** The id of the section holding the page on screen, or null when none does. */
export function sectionForPath(sections: NavSection[], pathname: string): string | null {
  for (const section of sections) {
    for (const item of section.items) {
      if (pathname === item.to || pathname.startsWith(`${item.to}/`)) return section.id;
    }
  }
  return null;
}

/** Where the open/closed state is kept, next to the theme. */
export const NAV_OPEN_KEY = "mxr_nav_open";

/** Turn whatever is in storage into section id -> open; anything odd means none open. */
export function readOpenSections(raw: string | null | undefined): Record<string, boolean> {
  if (!raw) return {};
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    return {};
  }
  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) return {};
  const out: Record<string, boolean> = {};
  for (const [key, value] of Object.entries(parsed as Record<string, unknown>)) {
    if (typeof value === "boolean") out[key] = value;
  }
  return out;
}
