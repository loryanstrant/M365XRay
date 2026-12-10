import { Link } from "react-router-dom";
import EmptyState from "../components/EmptyState";

/**
 * Shown at the routes of pages that are in the menu plan but not built yet, so
 * a typed or bookmarked address explains itself instead of bouncing to Overview.
 */
export default function NotBuiltPage({ title }: { title: string }) {
  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <h1 className="text-2xl font-bold">{title}</h1>
      <EmptyState title="◇ Not built yet">
        <p>This page is on the roadmap but doesn&apos;t exist yet, so there is nothing to show.</p>
        <p className="mt-2">
          <Link to="/" className="font-semibold underline">
            Back to the start
          </Link>
        </p>
      </EmptyState>
    </div>
  );
}
