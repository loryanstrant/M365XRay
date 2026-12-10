// The one list of classic report pages. App.tsx and the /classic landing page
// both read it, so adding a page means editing only the area's own index.ts.
import { pages as appsAccess } from "./areas/apps-access";
import { pages as groupsTeams } from "./areas/groups-teams";
import { pages as overviewPeople } from "./areas/overview-people";
import { pages as powerplatformPowerbi } from "./areas/powerplatform-powerbi";
import { pages as sharepointExchange } from "./areas/sharepoint-exchange";
import type { ClassicArea, ClassicPageDef } from "./types";

export const CLASSIC_AREAS: ClassicArea[] = [
  { id: "overview-people", label: "Overview and people", pages: overviewPeople },
  { id: "groups-teams", label: "Groups and Teams", pages: groupsTeams },
  { id: "sharepoint-exchange", label: "SharePoint, OneDrive and Exchange", pages: sharepointExchange },
  { id: "apps-access", label: "Apps and access", pages: appsAccess },
  { id: "powerplatform-powerbi", label: "Power Platform and Power BI", pages: powerplatformPowerbi },
];

/** Every classic page, menu and drill-through, in area order. */
export const CLASSIC_PAGES: ClassicPageDef[] = CLASSIC_AREAS.flatMap((a) => a.pages);

export function findClassicPage(slug: string | undefined): ClassicPageDef | undefined {
  return CLASSIC_PAGES.find((p) => p.slug === slug);
}
