import { Suspense } from "react";
import { Navigate, useParams } from "react-router-dom";
import { useAuth } from "../../auth/AuthContext";
import { canSee } from "../../lib/navSections";
import { findClassicPage } from "./registry";

/** Renders /classic/:slug from the registry, with the same audience check as the menu. */
export default function ClassicRoute() {
  const { slug } = useParams();
  const { user } = useAuth();
  const page = findClassicPage(slug);
  if (!page) return <Navigate to="/classic" replace />;
  if (!canSee(user, { label: page.title, to: `/classic/${page.slug}`, audience: page.audience })) {
    return <Navigate to="/" replace />;
  }
  const Page = page.element;
  return (
    <Suspense fallback={<p className="muted text-sm">Loading…</p>}>
      <Page />
    </Suspense>
  );
}
