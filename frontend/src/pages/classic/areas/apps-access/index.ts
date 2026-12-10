// Area: Apps and access. Owned by one agent; add pages here and nowhere else.
// Every page reads security data (credentials, consent, admin roles), so all are admin only.
import { lazy } from "react";
import type { ClassicPageDef } from "../../types";

export const pages: ClassicPageDef[] = [
  {
    slug: "apps-registrations",
    title: "Entra ID app registrations",
    menu: true,
    audience: "admin",
    description: "Credentials about to end, owners and requested permissions.",
    element: lazy(() => import("./AppRegistrations")),
  },
  {
    slug: "apps-service-principals",
    title: "Entra ID service principals",
    menu: true,
    audience: "admin",
    description: "Granted permissions, publishers and sign-in activity.",
    element: lazy(() => import("./ServicePrincipals")),
  },
  {
    slug: "apps-and-permissions",
    title: "Apps and permissions",
    menu: true,
    audience: "admin",
    description: "Teams apps, their team permissions and the Entra ID app behind them.",
    element: lazy(() => import("./AppsAndPermissions")),
  },
  {
    slug: "apps-used-by-users",
    title: "Apps used by users",
    menu: true,
    audience: "admin",
    description: "Which Teams apps are installed, and where.",
    element: lazy(() => import("./AppsUsedByUsers")),
  },
  {
    slug: "apps-admin-roles",
    title: "Admin roles",
    menu: true,
    audience: "admin",
    description: "Who holds admin roles and which admins have gone quiet.",
    element: lazy(() => import("./AdminRoles")),
  },
  {
    slug: "apps-concerns",
    title: "Concerns",
    menu: true,
    audience: "admin",
    description: "Checks that flag risks across the tenant, with the lists behind them.",
    element: lazy(() => import("./Concerns")),
  },
];
