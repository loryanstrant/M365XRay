import type { User } from "../api/types";
import { SIGN_IN_BANDS } from "../api/users";
import { CLASSIC_PAGES } from "../pages/classic/registry";
import { canSee, isUnbuilt, NAV, type NavItem } from "./navSections";

// Only built reports, never a supplied URL, a settings tab or a drill-through.
const reports = new Map<string, NavItem>();
for (const section of NAV) {
  for (const item of section.items) {
    if (isUnbuilt(item) || section.id === "help" || ["/ask", "/settings", "/help"].includes(item.to)) continue;
    reports.set(item.to, item);
  }
}
for (const page of CLASSIC_PAGES) {
  if (!page.menu) continue;
  const to = `/classic/${page.slug}`;
  reports.set(to, { to, label: `Classic: ${page.title}`, audience: page.audience });
}

const bool = ["true", "false"];
const yesNo = ["yes", "no"];
const dir = ["asc", "desc"];
const states = ["active", "dormant", "inactive", "stale", "unknown"];
const team = { direct: ["0", "1"], sign_in: ["recent", "idle", "inactive", "never", "unknown"] };

// Fixed choices only. In particular, no search text, tenant facets, people,
// object IDs, links, fragments or unrestricted classic slicers.
const filters: Record<string, Record<string, string[]>> = {
  "/users": {
    user_type: ["member", "guest"], licensed: bool, account_enabled: bool,
    sign_in_band: SIGN_IN_BANDS.map((b) => b.value),
    sort: ["display_name", "user_principal_name", "department", "job_title", "company_name",
      "country", "created_date_time", "last_sign_in", "user_type", "account_enabled"], dir,
  },
  "/my-team": team,
  "/managers": { ...team, manager: ["me"] },
  "/groups": {
    type: ["m365", "security", "mail_security", "distribution"], activity_state: states,
    team: bool, engage: bool, dynamic: bool, no_owners: ["true"], has_guests: ["true"],
    visibility: ["Public", "Private", "HiddenMembership"], hidden_address_list: bool,
    hidden_outlook: bool, has_description: bool, has_shared_channels: bool,
    sort: ["display_name", "group_type", "created", "owners", "members", "guests", "visibility", "features", "hub"], dir,
  },
  "/group-activity": {
    state: states, kind: ["team", "engage", "group"],
    sort: ["display_name", "state", "last_activity", "mailbox", "files", "engage", "planner", "teams", "created"], dir,
  },
  "/planner": {
    activity: ["recent", "older", "never"], empty: bool,
    sort: ["title", "group", "buckets", "tasks", "open_tasks", "last_task_created", "created"], dir,
  },
  "/sharepoint-sites": {
    kind: ["site", "personal"], group: yesNo, archived: yesNo, test_named: yesNo, hub: yesNo, guest: yesNo,
    activity: ["active", "stale", "never-active", "unknown"], created: ["30d", "90d", "1y", "older"],
    sharing_activity: ["any", "anyone", "organisation", "guest", "member"],
    page_views: ["0", "1-10", "11-100", "101-1000", "1001-5000", "5001+", "not-reported"],
    storage: ["0gb-1gb", "1gb-10gb", "10gb-100gb", "100gb-1024gb", "1024gb+", "not-reported"],
  },
  "/licences": { free: ["show"], trial: ["show"] },
  "/data-freshness": { state: ["current", "stale", "never", "off", "failed", "skipped"], tab: ["changes"] },
  "/onedrive-files": { kind: ["loop", "fluid", "whiteboard", "list"] },
  "/concerns": { status: ["failing", "passing", "not_collected"] },
  "/activity": { tab: ["workload", "teams", "email", "files", "engage", "apps", "gaps"], population: ["all"] },
  "/power-platform": {
    tab: ["environments", "items", "connections", "connectors", "custom", "dlp"],
    kind: ["app", "flow"], premium: yesNo,
  },
  "/power-bi": {
    tab: ["workspaces", "items", "explorer", "permissions", "datasources", "shared", "duplicates"],
    kind: ["published_to_web", "org_link"],
  },
};

/** Reject unsupported combinations rather than silently saving a broader view. */
export function viewQuery(path: string, search: string): string | null {
  const choices = filters[path];
  if (!choices || !search || search.length > 1024) return null;
  const result = new URLSearchParams();
  let filtered = false;
  for (const [key, value] of new URLSearchParams(search)) {
    if (result.has(key) || !Array.isArray(choices[key]) || !choices[key].includes(value)) return null;
    result.set(key, value);
    if (key !== "dir" && key !== "sort") filtered = true;
  }
  if (!filtered) return null;
  if (path === "/power-bi" && result.has("kind") && result.get("tab") !== "shared") return null;
  if (path === "/power-platform" && (result.has("kind") || result.has("premium")) && result.get("tab") !== "items") return null;
  result.sort();
  return result.toString();
}

export type Shortcut = { path: string; query?: never; name?: never } | { path: string; query: string; name: string };

export function reportFor(user: User, { path, query }: Pick<Shortcut, "path" | "query">) {
  const report = reports.get(path);
  if (!report || !canSee(user, report)) return;
  if (path === "/power-bi" && query && !user.is_admin) {
    const tab = new URLSearchParams(query).get("tab");
    if (tab === "permissions" || tab === "shared") return;
  }
  return { ...report, supportsViews: !!filters[path] };
}

export const NAME_LIMIT = 48;
export const LIST_LIMIT = 12;
export function validViewName(name: string) {
  return name.length <= NAME_LIMIT && /[\p{L}\p{N}]/u.test(name) && /^[\p{L}\p{M}\p{N} &()'’+,\-–]+$/u.test(name);
}

export async function shortcutKey(account: string) {
  const hash = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(account));
  return "mxr_shortcuts_v1_" + Array.from(new Uint8Array(hash), (n) => n.toString(16).padStart(2, "0")).join("");
}

// Keep known but currently inaccessible entries across role changes. Check
// visibility independently at render time, including admin-only report tabs.
export function readShortcuts(raw: string | null): Shortcut[] {
  if (!raw || raw.length > 65536) return [];
  const out: Shortcut[] = [];
  try {
    const items: unknown = JSON.parse(raw);
    if (!Array.isArray(items)) return [];
    for (const item of items.slice(0, LIST_LIMIT * 2)) {
      if (!item || !reports.has(item.path)) continue;
      const { path, query, name } = item;
      const list = out.filter((s) => !!s.query === !!query);
      if (list.length >= LIST_LIMIT || list.some((s) => s.path === path && s.query === query)) continue;
      if (query === undefined && name === undefined) out.push({ path });
      else if (typeof query === "string" && viewQuery(path, query) === query &&
        typeof name === "string" && validViewName(name.trim())) {
        out.push({ path, query, name: name.trim() });
      }
    }
  } catch {
    return [];
  }
  return out;
}
