import type { PageEntry } from "../lib/pageSearch";

const products: [RegExp, string][] = [
  [/\bteams?\b|channels/i, "teams"],
  [/onedrive/i, "onedrive"],
  [/sharepoint/i, "sharepoint"],
  [/planner/i, "planner"],
  [/power apps?|power platform/i, "power-apps"],
  [/power automate|flows/i, "power-automate"],
  [/power bi/i, "power-bi"],
  [/bookings/i, "bookings"],
  [/intune|devices/i, "intune"],
  [/loop/i, "loop"],
  [/whiteboard/i, "whiteboard"],
  [/entra|groups?|users?|guests?|people|app registration|service principal|apps & access/i, "entra-id"],
];

export default function ProductMark({ entry, className }: { entry: PageEntry; className: string }) {
  const match = (text: string) => products.find(([pattern]) => pattern.test(text))?.[1];
  const slug = (entry.detail ? null : match(entry.label)) ?? match(entry.area);
  return <img alt="" src={slug ? `/products/${slug}.png` : "/app-logo.png"} className={`shrink-0 object-contain ${className}`} />;
}
