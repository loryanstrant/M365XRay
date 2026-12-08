import { useAuth } from "../auth/AuthContext";
import EmptyState from "../components/EmptyState";

/** Landing page for anyone without the organisation views. Fetches nothing:
 *  the person and team pages (and their data) arrive in phase 6. */
export default function WelcomePage() {
  const { user } = useAuth();
  const name = user?.display_name ?? user?.upn ?? user?.username;

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">Welcome{name ? `, ${name}` : ""}</h1>
      {user?.has_person_view ? (
        <EmptyState title="Nothing to show yet">
          {user.is_manager
            ? "Your footprint and your team's arrive in a later release. They will show what you and your reporting line own and use in Microsoft 365."
            : "Your footprint arrives in a later release. It will show the groups, Teams, sites, devices and apps you own and use in Microsoft 365."}
        </EmptyState>
      ) : (
        <EmptyState title="No reports for this account">
          This account has no directory identity and no reporting access. Sign in with your
          work account, or ask your administrator for access.
        </EmptyState>
      )}
    </div>
  );
}
