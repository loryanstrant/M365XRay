import { Link } from "react-router-dom";
import ClassicPage from "../../components/ClassicPage";

interface Tile {
  slug: string;
  title: string;
  blurb: string;
}

// The landing tiles. The slugs outside this area are built by the other classic areas.
const TILES: Tile[] = [
  { slug: "tenant-overview", title: "Microsoft 365 tenant", blurb: "Users, devices, licences, sites, apps and plans at a glance." },
  { slug: "teams-overview", title: "Microsoft Teams", blurb: "Teams, channels, apps and activity." },
  { slug: "users-overview", title: "Users", blurb: "Who has the most devices, groups, files, apps and activity." },
  { slug: "groups-overview", title: "Groups and related apps", blurb: "Groups, owners, members and the apps around them." },
  { slug: "power-platform-overview", title: "Power Platform", blurb: "Power Apps, Power Automate and Power BI." },
  { slug: "sharepoint-overview", title: "SharePoint", blurb: "Sites, lists, storage and sharing." },
];

const MORE: Tile[] = [
  { slug: "entra-id-overview", title: "Entra ID overview", blurb: "Group ownership and membership, and app registration risk." },
  { slug: "users-by-manager", title: "Users by manager", blurb: "A manager's direct reports and what they use." },
  { slug: "guests", title: "Guests", blurb: "External guests, their domains and when they last signed in." },
  { slug: "devices", title: "Devices", blurb: "Registered devices, operating systems and sign-in age." },
  { slug: "licences", title: "Licences", blurb: "Seats assigned and available for each product." },
  { slug: "licence-monitor", title: "Licence monitor", blurb: "Products running low on available seats." },
  { slug: "users-who-havent", title: "Users who haven't", blurb: "How many people have not tried a feature." },
  { slug: "who-owns", title: "Who owns", blurb: "The owners of groups, apps, flows, models and calendars." },
  { slug: "growth-trends", title: "Growth trends", blurb: "How the tenant's main counts have moved between runs." },
];

function TileLink({ tile, large }: { tile: Tile; large?: boolean }) {
  return (
    <Link
      to={`/classic/${tile.slug}`}
      className={`card block p-5 transition hover:border-brand-400 hover:shadow-md dark:hover:border-brand-500 ${
        large ? "min-h-[7.5rem]" : ""
      }`}
    >
      <span className={`${large ? "text-lg" : "text-base"} font-semibold text-brand-600 dark:text-brand-400`}>
        {tile.title} →
      </span>
      <span className="muted mt-1 block text-sm">{tile.blurb}</span>
    </Link>
  );
}

export default function Home() {
  return (
    <ClassicPage title="Home" subtitle="Pick an area to open its overview.">
      {TILES.map((t) => (
        <div key={t.slug} className="col-span-12 md:col-span-6">
          <TileLink tile={t} large />
        </div>
      ))}
      <div className="col-span-12 mt-2">
        <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
          Also in overview and people
        </h2>
      </div>
      {MORE.map((t) => (
        <div key={t.slug} className="col-span-12 md:col-span-6 xl:col-span-4">
          <TileLink tile={t} />
        </div>
      ))}
    </ClassicPage>
  );
}
