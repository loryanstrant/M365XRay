// Area: Power Platform and Power BI. Owned by one agent; add pages here and nowhere else.
import { lazy } from "react";
import type { ClassicPageDef } from "../../types";

export const pages: ClassicPageDef[] = [
  {
    slug: "power-platform-overview", title: "Power Platform overview", menu: true, audience: "adoption",
    description: "Apps, flows, makers and Power BI content at a glance.",
    element: lazy(() => import("./PowerPlatformOverview")),
  },
  {
    slug: "power-apps-automate", title: "Power Apps and Automate", menu: true, audience: "adoption",
    description: "Every app and cloud flow with its maker and environment.",
    element: lazy(() => import("./PowerAppsAutomate")),
  },
  {
    slug: "workflow-drillthrough", title: "Workflow drill-through", menu: false, audience: "adoption",
    description: "Run history for one flow.",
    element: lazy(() => import("./WorkflowDrillthrough")),
  },
  {
    slug: "power-bi-workspaces", title: "Power BI workspaces", menu: true, audience: "admin",
    description: "Workspaces, their admins, access and contents.",
    element: lazy(() => import("./PowerBiWorkspaces")),
  },
  {
    slug: "power-bi-content-explorer", title: "Power BI content explorer", menu: true, audience: "adoption",
    description: "Workspace, semantic model and report tree.",
    element: lazy(() => import("./PowerBiContentExplorer")),
  },
  {
    slug: "power-bi-data-sources", title: "Power BI data sources", menu: true, audience: "adoption",
    description: "Where each semantic model gets its data.",
    element: lazy(() => import("./PowerBiDataSources")),
  },
  {
    slug: "power-bi-widely-shared", title: "Power BI widely shared items", menu: true, audience: "admin",
    description: "Items published to the web or shared with the organisation.",
    element: lazy(() => import("./PowerBiWidelySharedItems")),
  },
  {
    slug: "power-bi-report-permissions", title: "Power BI report permissions", menu: true, audience: "admin",
    description: "Who can open each report.",
    element: lazy(() => import("./PowerBiReportPermissions")),
  },
  {
    slug: "power-bi-duplicate-finder", title: "Power BI duplicate finder", menu: true, audience: "adoption",
    description: "Semantic models that share a name.",
    element: lazy(() => import("./PowerBiDuplicateFinder")),
  },
];
