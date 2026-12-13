// The menu search (under the logo): type a few letters and get the pages they
// relate to, by name, by menu area or by a keyword such as "Intune" for
// Devices. It only offers pages the person may open: the menu sections passed
// in are already filtered by role, and classic pages and Settings tabs are
// checked with the same canSee rule. Like the menu, this is a convenience; the
// server still decides what each page returns.

import { CLASSIC_PAGES } from "../pages/classic/registry";
import { canSee, isUnbuilt, type NavAudience, type NavSection, type RoleFlags } from "./navSections";

export interface PageEntry {
  label: string;
  to: string;
  /** Where it lives, shown under the name: the menu area, "Classic reports" or "Settings". */
  area: string;
  /** Disambiguates inventory matches with the same display name. */
  detail?: string;
  keywords: string[];
}

interface ExtraEntry extends PageEntry {
  audience?: NavAudience;
}

// Settings tabs and the cards people look for by name. Admin only, like Settings.
const SETTINGS_ENTRIES: ExtraEntry[] = [
  { label: "Connection", to: "/settings?tab=connection", area: "Settings", audience: "admin",
    keywords: ["tenant", "client id", "client secret", "app registration", "test connection", "search region"] },
  { label: "Sign-in and access", to: "/settings?tab=access", area: "Settings", audience: "admin",
    keywords: ["roles", "Entra groups", "sign in", "local admin", "who can see"] },
  { label: "Schedule and data", to: "/settings?tab=schedule", area: "Settings", audience: "admin",
    keywords: ["time zone", "schedule", "weekly run", "retention", "history"] },
  { label: "Rules and thresholds", to: "/settings?tab=rules", area: "Settings", audience: "admin",
    keywords: ["licence ignore list", "Bookings naming", "acronyms", "rules"] },
  { label: "Concern thresholds", to: "/settings?tab=rules#thresholds", area: "Settings", audience: "admin",
    keywords: ["thresholds", "stale days", "inactive days", "credential expiry"] },
  { label: "Ask settings", to: "/settings?tab=ask", area: "Settings", audience: "admin",
    keywords: ["Ask", "model", "Azure OpenAI", "OpenAI", "endpoint", "API key", "language model"] },
  { label: "Appearance and demo", to: "/settings?tab=appearance", area: "Settings", audience: "admin",
    keywords: ["branding", "logo", "demo data", "theme", "menu", "show pages that aren't built yet"] },
];

/** Every page this person may open, in menu order, then classic pages, then Settings. */
export function searchablePages(sections: NavSection[], user: RoleFlags | null | undefined): PageEntry[] {
  const out: PageEntry[] = [];
  const seen = new Set<string>();
  const add = (e: PageEntry) => {
    if (seen.has(e.to)) return;
    seen.add(e.to);
    out.push(e);
  };
  for (const section of sections) {
    for (const item of section.items) {
      if (isUnbuilt(item)) continue;
      add({ label: item.label, to: item.to, area: section.label, keywords: item.keywords ?? [] });
    }
  }
  if (!user?.is_adoption) return out;
  for (const page of CLASSIC_PAGES) {
    if (!page.menu || !canSee(user, { label: page.title, to: "", audience: page.audience })) continue;
    add({ label: page.title, to: `/classic/${page.slug}`, area: "Classic reports",
      keywords: page.description ? [page.description] : [] });
  }
  for (const extra of SETTINGS_ENTRIES) {
    if (!canSee(user, { label: extra.label, to: extra.to, audience: extra.audience })) continue;
    add({ label: extra.label, to: extra.to, area: extra.area, keywords: extra.keywords });
  }
  return out;
}

function norm(text: string): string {
  return text
    .toLowerCase()
    .normalize("NFKD")
    .replace(/[̀-ͯ]/g, "")
    .replace(/&/g, " and ")
    .replace(/[^a-z0-9]+/g, " ")
    .trim();
}

// One word of the query against one field: a whole-field start beats a word
// start, which beats a match inside a word.
function wordScore(word: string, field: string, weight: number): number {
  if (!field) return 0;
  if (field.startsWith(word)) return 3 * weight;
  if (field.includes(` ${word}`)) return 2 * weight;
  if (word.length >= 3 && field.includes(word)) return 1 * weight;
  return 0;
}

/**
 * The pages matching `query`, best first, at most `limit`. Every word typed must
 * match the page's name, its area or one of its keywords. Names count most, then
 * keywords, then the area; ties keep menu order.
 */
export function searchPages(entries: PageEntry[], query: string, limit = 12): PageEntry[] {
  const words = norm(query).split(" ").filter(Boolean);
  if (words.length === 0) return [];
  const scored: { entry: PageEntry; score: number; index: number }[] = [];
  entries.forEach((entry, index) => {
    const label = norm(entry.label);
    const area = norm(entry.area);
    const keywords = entry.keywords.map(norm);
    let total = 0;
    for (const word of words) {
      const best = Math.max(
        wordScore(word, label, 10),
        ...keywords.map((k) => wordScore(word, k, 6)),
        wordScore(word, area, 3),
      );
      if (best === 0) return;
      total += best;
    }
    if (label === words.join(" ")) total += 50;
    scored.push({ entry, score: total, index });
  });
  scored.sort((a, b) => b.score - a.score || a.index - b.index);
  return scored.slice(0, limit).map((s) => s.entry);
}
