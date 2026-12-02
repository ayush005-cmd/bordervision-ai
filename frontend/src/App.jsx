import { Route, Routes } from "react-router-dom";
import Layout from "./components/Layout";
import { ToastProvider } from "./components/ui";
import { AlertsProvider } from "./hooks/useAlerts";
import { OverviewProvider } from "./hooks/useOverview";
import AlertsPage from "./pages/AlertsPage";
import { IncidentDetail, IncidentsList } from "./pages/IncidentsPage";
import AnalyticsPage from "./pages/AnalyticsPage";
import CamerasPage from "./pages/CamerasPage";
import CameraManagementPage from "./pages/CameraManagementPage";
import LiveMonitoringPage from "./pages/LiveMonitoringPage";
import DashboardPage from "./pages/DashboardPage";
import EventsPage from "./pages/EventsPage";
import PlaceholderPage from "./pages/PlaceholderPage";
import SettingsPage from "./pages/SettingsPage";
import VideoAnalysisPage from "./pages/VideoAnalysisPage";
import AccountPage from "./pages/AccountPage";
import AuditPage from "./pages/admin/AuditPage";
import UsersPage from "./pages/admin/UsersPage";
import RequirePermission from "./components/auth/RequirePermission";
import { ThemeProvider } from "./theme/ThemeProvider";

export default function App() {
  return (
    <ThemeProvider>
      <ToastProvider>
        <OverviewProvider>
          <AlertsProvider>
          <Routes>
            <Route element={<Layout />}>
              <Route path="/" element={<DashboardPage />} />
              <Route path="/analysis" element={<VideoAnalysisPage />} />
              <Route path="/cameras" element={<CameraManagementPage />} />
              <Route path="/sources" element={<CamerasPage />} />
              <Route path="/alerts" element={<AlertsPage />} />
              <Route path="/incidents" element={<IncidentsList />} />
              <Route path="/incidents/:id" element={<IncidentDetail />} />
              <Route path="/events" element={<EventsPage />} />
              <Route path="/analytics" element={<AnalyticsPage />} />
              <Route path="/settings" element={<SettingsPage />} />
              <Route path="/live" element={<LiveMonitoringPage />} />
              <Route path="/account" element={<AccountPage />} />
              <Route path="/admin/users" element={<RequirePermission permission="user.manage"><UsersPage /></RequirePermission>} />
              <Route path="/admin/audit" element={<RequirePermission permission="audit.view"><AuditPage /></RequirePermission>} />
              <Route path="*" element={<PlaceholderPage title="Page not found" description="That page does not exist." milestone="-" />} />
            </Route>
          </Routes>
          </AlertsProvider>
        </OverviewProvider>
      </ToastProvider>
    </ThemeProvider>
  );
}
