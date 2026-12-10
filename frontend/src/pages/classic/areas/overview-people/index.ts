// Area: Overview and people. Owned by one agent; add pages here and nowhere else.
import { lazy } from "react";
import type { ClassicPageDef } from "../../types";

export const pages: ClassicPageDef[] = [
  // WORKED EXAMPLE: copy ExamplePage.tsx and this entry for a real page, then
  // delete both. `menu: false` keeps it off the /classic landing page; it is
  // reached at /classic/example.
  {
    slug: "example",
    title: "Example: licences",
    menu: false,
    audience: "adoption",
    element: lazy(() => import("./ExamplePage")),
  },
];
