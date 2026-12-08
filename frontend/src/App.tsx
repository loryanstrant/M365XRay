import { Navigate, Route, Routes } from "react-router-dom";
import Layout from "./components/Layout";
import { useAuth } from "./auth/AuthContext";
import { useSetupStatus } from "./hooks/useSetupStatus";
import AboutPage from "./pages/AboutPage";
import AdminOverviewPage from "./pages/AdminOverviewPage";
import LoginPage from "./pages/LoginPage";
import OverviewPage from "./pages/OverviewPage";
import RunHistoryPage from "./pages/RunHistoryPage";
import SettingsPage from "./pages/SettingsPage";
import SetupGuidePage from "./pages/SetupGuidePage";

export default function App() {
  const { user, loading } = useAuth();
  const { configured, checked } = useSetupStatus(user?.role === "admin");

  if (loading) {
    return (
      <div className="flex h-full items-center justify-center text-slate-500 dark:text-slate-400">
        Loading…
      </div>
    );
  }

  if (!user) {
    return <LoginPage />;
  }

  // First run: send admins straight to Settings (where the wizard opens itself)
  // until a connection is configured. Non-admins carry on to the overview.
  const needsSetup = checked && !configured && user.role === "admin";

  const admin = (element: JSX.Element) =>
    user.role === "admin" ? element : <Navigate to="/" replace />;

  const landing = needsSetup ? <Navigate to="/settings" replace /> : <OverviewPage />;

  return (
    <Layout>
      <Routes>
        <Route path="/" element={landing} />
        <Route path="/overview" element={<OverviewPage />} />
        <Route path="/help" element={admin(<SetupGuidePage />)} />
        <Route path="/about" element={<AboutPage />} />
        <Route path="/admin-overview" element={admin(<AdminOverviewPage />)} />
        <Route path="/settings" element={admin(<SettingsPage />)} />
        <Route path="/run-history" element={admin(<RunHistoryPage />)} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </Layout>
  );
}
