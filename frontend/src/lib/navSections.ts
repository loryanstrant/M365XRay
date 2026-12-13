// The left-hand menu, as data.
//
// Same approach as the Microsoft Copilot Insights sidebar: the menu is
// described once here, the sidebar renders it, and groups fold so the menu
// stays short as phases add pages. Groups remember whether they are open and
// open themselves for the page on screen.
//
// Every entry names the role it is for and is shown when the signed-in person
// holds that role (see canSee). Entries with no audience are for everyone
// signed in. Entries marked `ready: false` are pages that are not built yet:
// they are hidden unless the person turns on "Show pages that aren't built
// yet" in Settings, and then they show greyed out and cannot be clicked. The
// issue that builds the page removes the flag and swaps the placeholder route
// in App.tsx for the real page. The front end only hides what the
// server already refuses; this is a convenience, not access control
// (docs/plan/access-model.md).
//
// The groups follow the areas of the Overview and the area overview pages
// (people, groups, Teams, SharePoint and OneDrive, and so on), with each
// area's overview first. This is a working layout and expected to change.
//
// Adding a page: add an entry to the right group (or a new group) below. A
// group with one visible page is shown as a plain link, with no heading.

export type NavAudience = "person" | "manager" | "adoption" | "admin";

export interface NavItem {
  label: string;
  to: string;
  audience?: NavAudience;
  overview?: boolean;
  /** False until the page exists. Omitted means ready. */
  ready?: boolean;
  /** Other words people may type to find this page in the menu search (see lib/pageSearch.ts). */
  keywords?: string[];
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
      { label: "Overview", to: "/overview", audience: "adoption", keywords: ["home", "dashboard", "summary", "tenant stats", "KPIs"] },
      { label: "Concerns", to: "/concerns", audience: "admin", keywords: ["risks", "findings", "security", "governance", "issues", "alerts"] },
      { label: "Trends", to: "/trends", audience: "adoption", keywords: ["history", "over time", "growth", "charts"] },
      // Shown only when GET /ask/status says Ask is available (filtered in Layout).
      { label: "Ask", to: "/ask", audience: "adoption", keywords: ["chat", "question", "assistant", "AI", "copilot"] },
    ],
  },
  {
    id: "people",
    label: "People",
    items: [
      { label: "People overview", to: "/people-overview", audience: "adoption", overview: true },
      { label: "Users", to: "/users", audience: "adoption", keywords: ["people", "accounts", "members", "staff", "employees", "directory"] },
      { label: "Guests", to: "/guests", audience: "adoption", keywords: ["external users", "B2B", "sponsors", "invited"] },
      { label: "Users by manager", to: "/managers", audience: "adoption", keywords: ["reporting line", "org chart", "direct reports", "team"] },
    ],
  },
  {
    id: "groups",
    label: "Groups",
    items: [
      { label: "Groups overview", to: "/groups-overview", audience: "adoption", overview: true, keywords: ["Microsoft 365 groups", "M365 groups"] },
      { label: "Groups & Teams", to: "/groups", audience: "adoption", keywords: ["Microsoft 365 groups", "distribution lists", "security groups", "owners", "members", "teams"] },
      { label: "Group activity", to: "/group-activity", audience: "adoption", keywords: ["stale groups", "inactive", "dormant", "unused"] },
      { label: "Planner", to: "/planner", audience: "adoption", keywords: ["plans", "tasks", "boards"] },
    ],
  },
  {
    id: "teams",
    label: "Teams",
    items: [
      { label: "Teams overview", to: "/teams-overview", audience: "adoption", overview: true, keywords: ["Microsoft Teams", "channels"] },
      { label: "Shared channels", to: "/shared-channels", audience: "adoption", keywords: ["external channels", "cross-tenant channels", "partners", "B2B direct connect"] },
      { label: "Teams apps and permissions", to: "/teams-apps", audience: "admin", keywords: ["Teams apps", "app permissions", "RSC", "resource-specific consent", "bots", "tabs"] },
    ],
  },
  {
    id: "sharepoint-onedrive",
    label: "SharePoint & OneDrive",
    items: [
      { label: "SharePoint & OneDrive overview", to: "/sharepoint", audience: "adoption", overview: true, keywords: ["SharePoint overview", "OneDrive overview", "sites"] },
      { label: "SharePoint hubs", to: "/sharepoint-hubs", audience: "adoption", keywords: ["hubs", "associated sites"] },
      { label: "SharePoint sites", to: "/sharepoint-sites", audience: "adoption", keywords: ["sites", "site collections", "hubs", "sharing", "communication sites", "team sites"] },
      { label: "SharePoint storage", to: "/sharepoint-storage", audience: "adoption", keywords: ["storage", "quota", "GB", "capacity", "space"] },
      { label: "Team and channel storage", to: "/teams-storage", audience: "adoption", keywords: ["channel sites", "private channels", "storage"] },
      { label: "SharePoint lists", to: "/sharepoint-lists", audience: "adoption", keywords: ["lists", "items", "100k", "large lists"] },
      { label: "OneDrive accounts", to: "/onedrive-accounts", audience: "adoption", keywords: ["OneDrive", "personal storage", "files"] },
      { label: "Media files", to: "/media-files", audience: "admin", keywords: ["videos", "audio", "recordings", "mp4"] },
      { label: "Loop and Whiteboard files", to: "/onedrive-files", audience: "admin", keywords: ["Loop", "Whiteboard", "Fluid", "components"] },
    ],
  },
  {
    id: "calendars-bookings",
    label: "Calendars & Bookings",
    items: [
      { label: "Calendars & Bookings overview", to: "/calendars-bookings-overview", audience: "adoption", overview: true },
      { label: "Calendar sharing", to: "/calendar-sharing", audience: "admin", keywords: ["calendars", "delegates", "mailbox permissions", "shared calendars"] },
      { label: "Bookings", to: "/bookings", audience: "adoption", keywords: ["Bookings", "appointments", "booking pages", "staff"] },
    ],
  },
  {
    id: "devices-licences",
    label: "Devices & licences",
    items: [
      { label: "Devices & licences overview", to: "/devices-licences-overview", audience: "adoption", overview: true },
      { label: "Devices", to: "/devices", audience: "admin", keywords: ["Intune", "computers", "laptops", "phones", "mobile", "endpoints", "Windows", "compliance"] },
      { label: "Licences", to: "/licences", audience: "adoption", keywords: ["licenses", "SKUs", "subscriptions", "E5", "E3", "Copilot licences", "trial", "free", "seats"] },
    ],
  },
  {
    id: "apps-access",
    label: "Apps & access",
    items: [
      { label: "Apps & access overview", to: "/apps-access-overview", audience: "admin", overview: true },
      { label: "App registrations", to: "/apps", audience: "admin", keywords: ["app registrations", "applications", "secrets", "certificates", "credentials", "expiring"] },
      { label: "Service principals", to: "/service-principals", audience: "admin", keywords: ["enterprise apps", "enterprise applications", "consent", "permissions granted"] },
      { label: "Admin roles", to: "/admin-roles", audience: "admin", keywords: ["roles", "global admin", "privileged", "directory roles", "PIM"] },
      { label: "Cross-tenant", to: "/cross-tenant", audience: "admin", keywords: ["external collaboration", "B2B", "partners", "cross-tenant access"] },
      { label: "Permission catalogue", to: "/permissions", audience: "admin", keywords: ["Graph permissions", "scopes", "API permissions"] },
    ],
  },
  {
    id: "power-platform-bi",
    label: "Power Platform & BI",
    items: [
      { label: "Power Platform & BI overview", to: "/power-platform-bi-overview", audience: "adoption", overview: true },
      { label: "Power Platform", to: "/power-platform", audience: "adoption", keywords: ["Power Apps", "Power Automate", "flows", "environments", "connectors", "DLP", "makers"] },
      { label: "Power BI", to: "/power-bi", audience: "adoption", keywords: ["reports", "dashboards", "semantic models", "datasets", "workspaces", "Fabric"] },
    ],
  },
  {
    id: "usage",
    label: "Usage",
    items: [{ label: "Activity", to: "/activity", audience: "adoption", keywords: ["usage", "adoption", "active users", "usage reports"] }],
  },
  {
    id: "you",
    label: "You",
    items: [
      { label: "My M365", to: "/me", audience: "person", keywords: ["my footprint", "me", "my stuff", "profile", "assets"] },
      { label: "My team", to: "/my-team", audience: "manager", keywords: ["my team", "direct reports"] },
    ],
  },
  {
    id: "classic",
    label: "Classic reports",
    items: [{ label: "Classic reports", to: "/classic", audience: "adoption", keywords: ["classic", "original reports", "old reports"] }],
  },
  {
    id: "administration",
    label: "Administration",
    items: [
      { label: "Admin overview", to: "/admin-overview", audience: "admin", overview: true, keywords: ["admin", "administration"] },
      { label: "Data freshness", to: "/data-freshness", audience: "adoption", keywords: ["last run", "collectors", "stale data", "when updated", "changes"] },
      { label: "Settings", to: "/settings", audience: "admin", keywords: ["configuration", "config", "setup", "credentials", "schedule", "thresholds", "Ask settings"] },
      { label: "Run history", to: "/run-history", audience: "admin", keywords: ["runs", "collector runs", "errors", "logs", "failures"] },
      { label: "Setup guide", to: "/help", audience: "admin", keywords: ["setup guide", "help", "permissions needed", "install"] },
    ],
  },
  {
    id: "help",
    label: "Help",
    items: [
      { label: "About", to: "/about", audience: "adoption", keywords: ["version", "about"] },
      { label: "About the data", to: "/about/data", audience: "adoption", keywords: ["data sources", "not collected", "limitations", "what is collected"] },
    ],
  },
];

// Admins do not bypass the person and manager checks: a local admin has no
// directory identity, and the API refuses /me/* and /team/* without one.
// (Admin implies adoption on the server, so admins still see adoption pages.)
export function canSee(user: RoleFlags | null | undefined, entry: NavItem): boolean {
  if (!user) return false;
  switch (entry.audience) {
    case undefined:
      return true;
    case "admin":
      return !!user.is_admin;
    case "adoption":
      return !!user.is_adoption;
    case "manager":
      return !!user.is_manager && !!user.has_person_view;
    case "person":
      return !!user.has_person_view;
    default:
      return false;
  }
}

/** True for a page that is not built yet (a placeholder). */
export function isUnbuilt(entry: NavItem): boolean {
  return entry.ready === false;
}

/**
 * The sections this person may see, with only the pages they may see. Pages
 * that are not built yet are left out unless `showUnbuilt` is on, and a section
 * left with no pages disappears.
 */
export function navSections(
  user: RoleFlags | null | undefined,
  showUnbuilt = false,
): NavSection[] {
  // Keep home and personal shortcuts easy to reach, and utilities at the foot.
  const order: Record<string, number> = { "at-a-glance": 0, you: 1, administration: 3, help: 4 };
  return NAV.map((s) => {
    const items = s.items.filter((i) => canSee(user, i) && (showUnbuilt || !isUnbuilt(i)));
    if (s.id !== "at-a-glance") {
      items.sort((a, b) => Number(!!b.overview) - Number(!!a.overview) || a.label.localeCompare(b.label, "en-AU"));
    }
    return { ...s, items };
  }).filter((s) => s.items.length > 0).sort((a, b) =>
    (order[a.id] ?? 2) - (order[b.id] ?? 2) ||
    (a.items.length === 1 ? a.items[0].label : a.label).localeCompare(b.items.length === 1 ? b.items[0].label : b.label, "en-AU"),
  );
}

/** Where the "Show pages that aren't built yet" preference is kept. */
export const SHOW_UNBUILT_KEY = "mxr_nav_show_unbuilt";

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
