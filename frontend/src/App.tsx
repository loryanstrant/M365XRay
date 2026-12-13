import { Navigate, Route, Routes } from "react-router-dom";
import DemoBanner from "./components/DemoBanner";
import Layout from "./components/Layout";
import { useAuth } from "./auth/AuthContext";
import SetupGate from "./components/SetupGate";
import AboutPage from "./pages/AboutPage";
import AboutDataPage from "./pages/AboutDataPage";
import AdminOverviewPage from "./pages/AdminOverviewPage";
import LicencesPage from "./pages/LicencesPage";
import DevicesPage from "./pages/DevicesPage";
import GroupPage from "./pages/GroupPage";
import GroupsPage from "./pages/GroupsPage";
import GroupsOverviewPage from "./pages/GroupsOverviewPage";
import TeamsOverviewPage from "./pages/TeamsOverviewPage";
import CrossTenantPage from "./pages/CrossTenantPage";
import SharedChannelsPage from "./pages/SharedChannelsPage";
import GuestsPage from "./pages/GuestsPage";
import GroupActivityPage from "./pages/GroupActivityPage";
import ActivityPage from "./pages/ActivityPage";
import PlannerPage from "./pages/PlannerPage";
import SharePointSitesPage from "./pages/SharePointSitesPage";
import SharePointListsPage from "./pages/SharePointListsPage";
import ConcernsPage from "./pages/ConcernsPage";
import AdminRolesPage from "./pages/AdminRolesPage";
import BookingsPage from "./pages/BookingsPage";
import PermissionsPage from "./pages/PermissionsPage";
import AppPage from "./pages/AppPage";
import AppRegistrationsPage from "./pages/AppRegistrationsPage";
import ServicePrincipalsPage from "./pages/ServicePrincipalsPage";
import TeamsAppsPage from "./pages/TeamsAppsPage";
import CalendarSharingPage from "./pages/CalendarSharingPage";
import UsersByManagerPage from "./pages/UsersByManagerPage";
import UserPage from "./pages/UserPage";
import MyFootprintPage from "./pages/MyFootprintPage";
import MyTeamPage from "./pages/MyTeamPage";
import UsersPage from "./pages/UsersPage";
import LoginPage from "./pages/LoginPage";
import OverviewPage from "./pages/OverviewPage";
import SectionOverviewPage from "./pages/SectionOverviewPage";
import TrendsPage from "./pages/TrendsPage";
import DataFreshnessPage from "./pages/DataFreshnessPage";
import RunHistoryPage from "./pages/RunHistoryPage";
import SettingsPage from "./pages/SettingsPage";
import SetupGuidePage from "./pages/SetupGuidePage";
import WelcomePage from "./pages/WelcomePage";
import MediaFilesPage from "./pages/MediaFilesPage";
import OneDriveAccountsPage from "./pages/OneDriveAccountsPage";
import OneDriveFilesPage from "./pages/OneDriveFilesPage";
import NotBuiltPage from "./pages/NotBuiltPage";
import SharePointOverviewPage from "./pages/sharepoint/SharePointOverviewPage";
import SharePointStoragePage from "./pages/sharepoint/SharePointStoragePage";
import SharePointHubsPage from "./pages/sharepoint/SharePointHubsPage";
import SharePointSite360Page from "./pages/sharepoint/SharePointSite360Page";
import TeamsStoragePage from "./pages/sharepoint/TeamsStoragePage";
import PowerBiPage from "./pages/PowerBiPage";
import PowerBiWorkspacePage from "./pages/PowerBiWorkspacePage";
import PowerPlatformPage from "./pages/PowerPlatformPage";
import PowerPlatformEnvironmentPage from "./pages/PowerPlatformEnvironmentPage";
import ClassicIndexPage from "./pages/classic/ClassicIndexPage";
import ClassicRoute from "./pages/classic/ClassicRoute";
import AskPage from "./pages/AskPage";

export default function App() {
  const { user, loading } = useAuth();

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

  // SetupGate (issue #3) handles first run: admins go to the setup wizard,
  // everyone else sees that setup is pending.
  // Route guards mirror the server's role checks (docs/plan/access-model.md).
  // They only hide what the API already refuses; pages behind them fetch
  // nothing until they render, so a guarded page never fetches either.
  const only = (allowed: boolean, element: JSX.Element) =>
    allowed ? element : <Navigate to="/" replace />;
  const admin = (element: JSX.Element) => only(user.is_admin, element);
  // Admin implies adoption on the server; the flag already says so.
  const adoption = (element: JSX.Element) => only(user.is_adoption, element);

  return (
    <Layout>
      <DemoBanner />
      <SetupGate>
      <Routes>
        <Route path="/" element={user.is_adoption ? <Navigate to="/overview" replace /> :
          user.has_person_view ? <Navigate to="/me" replace /> : <WelcomePage />} />
        <Route path="/people-overview" element={adoption(<SectionOverviewPage area="people" />)} />
        <Route path="/devices-licences-overview" element={adoption(<SectionOverviewPage area="devices-licences" />)} />
        <Route path="/apps-access-overview" element={admin(<SectionOverviewPage area="apps-access" />)} />
        <Route path="/calendars-bookings-overview" element={adoption(<SectionOverviewPage area="calendars-bookings" />)} />
        <Route path="/power-platform-bi-overview" element={adoption(<SectionOverviewPage area="power-platform-bi" />)} />
        <Route path="/overview" element={adoption(<OverviewPage />)} />
        <Route path="/trends" element={adoption(<TrendsPage />)} />
        <Route path="/data-freshness" element={adoption(<DataFreshnessPage />)} />
        <Route path="/licences" element={adoption(<LicencesPage />)} />
        <Route path="/help" element={admin(<SetupGuidePage />)} />
        {/* Alias used by collector skip reasons (worker/collectors/prereq.py), with anchors. */}
        <Route path="/setup-guide" element={admin(<SetupGuidePage />)} />
        <Route path="/about" element={adoption(<AboutPage />)} />
        <Route path="/about/data" element={adoption(<AboutDataPage />)} />
        <Route path="/concerns" element={admin(<ConcernsPage />)} />
        <Route path="/admin-overview" element={admin(<AdminOverviewPage />)} />
        <Route path="/settings" element={admin(<SettingsPage />)} />
        <Route path="/run-history" element={admin(<RunHistoryPage />)} />
        <Route path="/devices" element={admin(<DevicesPage />)} />
        <Route path="/permissions" element={admin(<PermissionsPage />)} />
        {/* Groups inventory (issues #17 / #18). */}
        <Route path="/groups-overview" element={adoption(<GroupsOverviewPage />)} />
        <Route path="/teams-overview" element={adoption(<TeamsOverviewPage />)} />
        <Route path="/groups" element={adoption(<GroupsPage />)} />
        <Route path="/groups/:id" element={adoption(<GroupPage />)} />
        {/* Planner (issue #36); its API is /inventory/planner. */}
        {/* Group activity (issue #39); its API is /inventory/group-activity. */}
        <Route path="/group-activity" element={adoption(<GroupActivityPage />)} />
        <Route path="/planner" element={adoption(<PlannerPage />)} />
        <Route path="/shared-channels" element={adoption(<SharedChannelsPage />)} />
        {/* SharePoint (issues #42, #43); the APIs are /inventory/sharepoint/sites and /lists. */}
        <Route path="/sharepoint-sites" element={adoption(<SharePointSitesPage />)} />
        <Route path="/sharepoint-lists" element={adoption(<SharePointListsPage />)} />
        {/* Apps and access (issues #25-#27): admin only; the API is /admin/apps. */}
        <Route path="/apps" element={admin(<AppRegistrationsPage />)} />
        <Route path="/apps/:id" element={admin(<AppPage />)} />
        <Route path="/service-principals" element={admin(<ServicePrincipalsPage />)} />
        {/* Teams apps and permissions (issue #35); its API is /inventory/teams-apps. Admin only. */}
        <Route path="/teams-apps" element={admin(<TeamsAppsPage />)} />
        {/* SharePoint and OneDrive lists (issues #44, #45); APIs are /inventory/media-files and /inventory/onedrive/... */}
        <Route path="/media-files" element={admin(<MediaFilesPage />)} />
        <Route path="/onedrive-accounts" element={adoption(<OneDriveAccountsPage />)} />
        <Route path="/onedrive-files" element={admin(<OneDriveFilesPage />)} />
        {/* Calendar sharing (issue #46); its API is /inventory/calendar-sharing. Admin only. */}
        <Route path="/calendar-sharing" element={admin(<CalendarSharingPage />)} />
        <Route path="/bookings" element={adoption(<BookingsPage />)} />
        {/* The organisation picker and the personal reporting line are distinct. */}
        <Route
          path="/managers"
          element={user.is_adoption ? <UsersByManagerPage /> : <Navigate to="/my-team" replace />}
        />
        {/* Guests (issue #16); its API is /inventory/guests. */}
        <Route path="/guests" element={adoption(<GuestsPage />)} />
        {/* Cross-tenant (issue #28); its API is /inventory/cross-tenant. Admin only. */}
        <Route path="/cross-tenant" element={admin(<CrossTenantPage />)} />
        {/* Admin roles (issue #24); its API is /admin/roles. */}
        <Route path="/admin-roles" element={admin(<AdminRolesPage />)} />
        {/* Users inventory (issue #15): adoption and admin (docs/plan/insights.md, Page access). */}
        <Route path="/users" element={adoption(<UsersPage />)} />
        <Route
          path="/users/:id"
          element={only(user.is_adoption || user.is_manager, <UserPage />)}
        />
        {/* Classic report pages (issue #167): driven by pages/classic/registry.ts; audience is checked in ClassicRoute. */}
        <Route path="/classic" element={adoption(<ClassicIndexPage />)} />
        <Route path="/classic/:slug" element={adoption(<ClassicRoute />)} />
        {/* Pages in the menu plan that are not built yet (ready: false in navSections.ts). */}
        <Route path="/sharepoint" element={adoption(<SharePointOverviewPage />)} />
        <Route path="/sharepoint-sites/:id" element={adoption(<SharePointSite360Page />)} />
        <Route path="/sharepoint-storage" element={adoption(<SharePointStoragePage />)} />
        <Route path="/sharepoint-hubs" element={adoption(<SharePointHubsPage />)} />
        <Route path="/teams-storage" element={adoption(<TeamsStoragePage />)} />
        <Route path="/activity" element={adoption(<ActivityPage />)} />
        <Route path="/power-platform" element={adoption(<PowerPlatformPage />)} />
        <Route path="/power-platform/environments/:id" element={adoption(<PowerPlatformEnvironmentPage />)} />
        <Route path="/power-bi" element={adoption(<PowerBiPage />)} />
        <Route path="/power-bi/workspaces/:id" element={adoption(<PowerBiWorkspacePage />)} />
        <Route
          path="/me"
          element={only(user.has_person_view, <MyFootprintPage />)}
        />
        <Route
          path="/my-team"
          element={only(user.has_person_view && user.is_manager, <MyTeamPage />)}
        />
        <Route path="/ask" element={adoption(<AskPage />)} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
      </SetupGate>
    </Layout>
  );
}
