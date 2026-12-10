// Area: Overview and people. Owned by one agent; add pages here and nowhere else.
import { lazy } from "react";
import type { ClassicPageDef } from "../../types";

export const pages: ClassicPageDef[] = [
  {
    slug: "home", title: "Home", menu: true,
    description: "Landing tiles for every area.",
    element: lazy(() => import("./Home")),
  },
  {
    slug: "tenant-overview", title: "Tenant overview", menu: true, audience: "adoption",
    description: "The tenant's main counts at a glance.",
    element: lazy(() => import("./TenantOverview")),
  },
  {
    slug: "entra-id-overview", title: "Entra ID overview", menu: true, audience: "adoption",
    description: "Group ownership and membership; app registration risk for administrators.",
    element: lazy(() => import("./EntraOverview")),
  },
  {
    slug: "users-overview", title: "Users overview", menu: true, audience: "adoption",
    description: "Who has the most devices, groups, files, apps and activity.",
    element: lazy(() => import("./UsersOverview")),
  },
  {
    slug: "user-details", title: "User details", menu: false, audience: "adoption",
    description: "One person's profile, items and usage (drill-through by user).",
    element: lazy(() => import("./UserDetails")),
  },
  {
    slug: "users-by-manager", title: "Users by manager", menu: true, audience: "adoption",
    description: "A manager's direct reports and what each uses.",
    element: lazy(() => import("./UsersByManager")),
  },
  {
    slug: "guests", title: "Guests", menu: true, audience: "adoption",
    description: "Guest domains and sign-in age.",
    element: lazy(() => import("./Guests")),
  },
  {
    slug: "devices", title: "Devices", menu: true, audience: "admin",
    description: "Registered devices, operating systems and sign-in age.",
    element: lazy(() => import("./Devices")),
  },
  {
    slug: "licences", title: "Licences", menu: true, audience: "adoption",
    description: "Seats assigned and available per product.",
    element: lazy(() => import("./Licences")),
  },
  {
    slug: "licence-monitor", title: "Licence monitor", menu: false, audience: "adoption",
    description: "Products running low on seats (drill-through).",
    element: lazy(() => import("./LicenceMonitor")),
  },
  {
    slug: "users-who-havent", title: "Count of users who haven't", menu: true, audience: "adoption",
    description: "How many members have not tried each feature.",
    element: lazy(() => import("./UsersWhoHavent")),
  },
  {
    slug: "who-owns", title: "Who owns", menu: true, audience: "adoption",
    description: "Owners of groups, apps, flows, models and calendars.",
    element: lazy(() => import("./WhoOwns")),
  },
  {
    slug: "growth-trends", title: "Growth trends", menu: true, audience: "adoption",
    description: "How the main counts moved between runs.",
    element: lazy(() => import("./GrowthTrends")),
  },
];
