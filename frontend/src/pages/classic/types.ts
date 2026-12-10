import type { ComponentType, LazyExoticComponent } from "react";
import type { NavAudience } from "../../lib/navSections";

/** One classic report page. Each area folder exports a list of these. */
export interface ClassicPageDef {
  /** URL segment: the page is at /classic/<slug>. Unique across all areas. */
  slug: string;
  title: string;
  /** True: listed on the /classic landing page. False: a drill-through page, reached by a DrillLink only. */
  menu: boolean;
  /** Who may open it (same roles as the menu). Omit for everyone signed in. */
  audience?: NavAudience;
  /** The page itself: `lazy(() => import("./MyPage"))`. Rendered inside the app layout. */
  element: LazyExoticComponent<ComponentType>;
  /** Optional one-line description shown on the landing page. */
  description?: string;
}

/** The area an entry on the landing page belongs to (set by registry.ts). */
export interface ClassicArea {
  id: string;
  label: string;
  pages: ClassicPageDef[];
}
