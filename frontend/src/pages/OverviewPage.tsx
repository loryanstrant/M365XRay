import EmptyState from "../components/EmptyState";

/** Placeholder until the phase 1 collectors land. */
export default function OverviewPage() {
  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">Overview</h1>
      <EmptyState title="Nothing to show yet">
        The tenant overview arrives in phase 1, with the first collectors. Until then,
        administrators can connect Microsoft 365 in Settings and check it with Test
        connection.
      </EmptyState>
    </div>
  );
}
