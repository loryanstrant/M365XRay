import type { Registration, ServicePrincipalRow } from "../api/apps";
import type { AskAboutType } from "../api/ask";
import { api } from "../api/client";
import type { GroupListItem } from "../api/groups";
import type { PbiWorkspace } from "../api/powerBi";
import type { PpEnvironment } from "../api/powerPlatform";
import type { SiteRow } from "../api/sharepoint";
import type { User } from "../api/types";
import type { UserSummary } from "../api/users";
import type { PageEntry } from "./pageSearch";

export const SEARCH_PAGE_SIZE = 8;

export interface InventoryMatch extends PageEntry {
  facts: Record<string, string | number | null>;
  about?: { type: AskAboutType; id: string };
}

export interface InventoryPage {
  results: InventoryMatch[];
  total: number;
  omitted: number;
}

interface InventoryScope {
  id: string;
  label: string;
  hint: string;
  search: (query: string, page: number, signal: AbortSignal) => Promise<InventoryPage>;
}

// Each list endpoint defaults to ascending name order. Fetch just the selected
// page, never the underlying records or a second list to resolve a link.
function scope<T>(
  id: string, label: string, hint: string, endpoint: string,
  entry: (row: T) => InventoryMatch | null,
): InventoryScope {
  return {
    id, label, hint,
    async search(query, page, signal) {
      const params = new URLSearchParams({
        q: query, page: String(page), page_size: String(SEARCH_PAGE_SIZE),
      });
      const { items, total } = await api<{ items: T[]; total: number }>(`${endpoint}?${params}`, { signal });
      const results = items.map(entry).filter((item): item is InventoryMatch => item !== null);
      return { total, results, omitted: items.length - results.length };
    },
  };
}

function record(area: string, path: string, id: string, name: string | null, detail: string | null,
  facts: InventoryMatch["facts"], type?: AskAboutType): InventoryMatch {
  return {
    area, to: `${path}/${encodeURIComponent(id)}`, label: name || detail || id,
    detail: detail || id, keywords: [], facts, about: type ? { type, id } : undefined,
  };
}

function groupEntry(group: GroupListItem) {
  return record(group.is_team ? "Team" : "Group", "/groups", group.id, group.display_name, group.mail, {
    Visibility: group.visibility, Owners: group.owner_count, Members: group.member_count, Guests: group.guest_count,
  }, "group");
}

const adoptionScopes = [
  scope<UserSummary>("users", "Users", "Name, UPN or email", "/inventory/users", (u) =>
    record(u.user_type === "Guest" ? "Guest" : "User", "/users", u.id, u.display_name, u.user_principal_name || u.mail,
      { Department: u.department, "Job title": u.job_title, Office: u.office_location, Licences: u.licence_count }, "user")),
  // The unfiltered group list already includes Teams.
  scope("groups", "Groups & Teams", "Name or email", "/inventory/groups", groupEntry),
  scope<SiteRow>("sites", "SharePoint sites", "Name, URL or owner", "/inventory/sharepoint/sites", (s) =>
    record(s.is_personal_site ? "OneDrive site" : "SharePoint site", "/sharepoint-sites", s.id, s.name, s.web_url,
      { Owner: s.owner_display_name || s.owner_principal_name, Sharing: s.sharing_capability, Activity: s.activity_state, Lists: s.list_count }, "site")),
  scope<PbiWorkspace>("workspaces", "Power BI workspaces", "Workspace name", "/inventory/powerbi/workspaces", (w) =>
    record("Power BI workspace", "/power-bi/workspaces", w.id, w.name, w.owner,
      { State: w.state, Reports: w.reports, Dashboards: w.dashboards, Users: w.users })),
  scope<PpEnvironment>("environments", "Power Platform environments", "Environment name",
    "/inventory/power-platform/environments", (e) =>
      record("Power Platform environment", "/power-platform/environments", e.id, e.display_name, e.azure_region,
        { Type: e.type, State: e.state, Apps: e.app_count, Flows: e.flow_count })),
];

// App 360 joins both lists by client ID. Rows without one have no record route.
const adminScopes = [
  scope<Registration>("apps", "App registrations", "Name or client ID", "/admin/apps/registrations", (a) =>
    a.app_id ? record("App registration", "/apps", a.app_id, a.display_name, a.app_id,
      { Publisher: a.publisher_domain, Audience: a.sign_in_audience, Owners: a.owner_count }, "app") : null),
  scope<ServicePrincipalRow>("principals", "Service principals", "Name or client ID", "/admin/apps/service-principals", (s) =>
    s.app_id ? record("Service principal", "/apps", s.app_id, s.display_name, s.app_id,
      { Publisher: s.publisher, Type: s.service_principal_type, Owners: s.owner_count }, "app") : null),
];

export function inventoryScopes(user: User | null): InventoryScope[] {
  return [
    ...(user?.is_adoption ? adoptionScopes : []),
    ...(user?.is_admin ? adminScopes : []),
  ];
}
