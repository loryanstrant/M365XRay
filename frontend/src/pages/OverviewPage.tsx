import { Link } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";
import { LoadDemoDataButton } from "../components/DemoDataCard";
import EmptyState from "../components/EmptyState";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { useSetupStatus } from "../hooks/useSetupStatus";

/** Placeholder until the phase 1 collectors land. */
export default function OverviewPage() {
  const { user } = useAuth();
  const { demoLoaded } = useDemoStatus();
  // `is_admin` arrives with issue #4; until then the role decides.
  const isAdmin =
    Boolean((user as { is_admin?: boolean } | null)?.is_admin) || user?.role === "admin";
  const setup = useSetupStatus(isAdmin);

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">Overview</h1>
      <EmptyState title="Nothing to show yet">
        The tenant overview arrives in phase 1, with the first collectors. Until then,
        administrators can connect Microsoft 365 in Settings and check it with Test
        connection
        {demoLoaded
          ? ", or look at the fictional demo runs in Run history."
          : ", or load fictional demo data to look around."}
      </EmptyState>
      {isAdmin && demoLoaded === false && (
        <div className="flex flex-wrap items-start gap-3">
          {setup.checked && !setup.configured && (
            <Link to="/settings" className="btn-primary">
              Complete setup
            </Link>
          )}
          <LoadDemoDataButton />
        </div>
      )}
    </div>
  );
}
