import { useAuth } from "../auth/AuthContext";
import EmptyState from "../components/EmptyState";

/** A local account without reporting access has no directory identity. */
export default function WelcomePage() {
  const { user } = useAuth();
  const name = user?.display_name ?? user?.upn ?? user?.username;

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">Welcome{name ? `, ${name}` : ""}</h1>
      <EmptyState title="No reports for this account">
        Sign in with your Microsoft work account to see My M365, or ask your administrator for reporting access.
      </EmptyState>
    </div>
  );
}
