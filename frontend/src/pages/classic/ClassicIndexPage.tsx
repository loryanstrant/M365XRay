import { Link } from "react-router-dom";
import { useAuth } from "../../auth/AuthContext";
import EmptyState from "../../components/EmptyState";
import { canSee } from "../../lib/navSections";
import { CLASSIC_AREAS } from "./registry";

/** /classic: the menu pages the person may see, grouped by area. */
export default function ClassicIndexPage() {
  const { user } = useAuth();
  const areas = CLASSIC_AREAS.map((a) => ({
    ...a,
    pages: a.pages
      .filter((p) => p.menu && canSee(user, { label: p.title, to: `/classic/${p.slug}`, audience: p.audience }))
      .sort((x, y) => x.title.localeCompare(y.title)),
  })).filter((a) => a.pages.length > 0).sort((a, b) => a.label.localeCompare(b.label, "en-AU"));

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Classic reports</h1>
        <p className="muted mt-1 text-sm">
          Report-style pages with slicers that filter every visual on the page. Click a bar or slice to filter by it.
        </p>
      </div>
      {areas.length === 0 ? (
        <EmptyState title="◇ Nothing here yet">No classic report pages have been built yet.</EmptyState>
      ) : (
        areas.map((a) => (
          <section key={a.id} className="card p-5">
            <h2 className="text-lg font-semibold">{a.label}</h2>
            <ul className="mt-3 grid gap-2 sm:grid-cols-2">
              {a.pages.map((p) => (
                <li key={p.slug}>
                  <Link to={`/classic/${p.slug}`} className="font-medium text-brand-600 hover:underline dark:text-brand-400">
                    {p.title}
                  </Link>
                  {p.description && <p className="muted text-xs">{p.description}</p>}
                </li>
              ))}
            </ul>
          </section>
        ))
      )}
    </div>
  );
}
