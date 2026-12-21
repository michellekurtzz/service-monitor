import { Navigate, Route, Routes } from "react-router";
import { GuestRoute, ProtectedRoute } from "../components/auth/RouteGuards";
import AppShell from "../components/layout/AppShell";
import { ServicesProvider } from "../hooks/ServicesProvider";
import DashboardPage from "../pages/DashboardPage";
import EditServicePage from "../pages/EditServicePage";
import LoginPage from "../pages/LoginPage";
import NewServicePage from "../pages/NewServicePage";
import NotFoundPage from "../pages/NotFoundPage";
import RegisterPage from "../pages/RegisterPage";
import ServiceSectionPage from "../pages/ServiceSectionPage";
import ServiceDetailsPage from "../pages/ServiceDetailsPage";
import ServicesPage from "../pages/ServicesPage";

export default function App() {
  return (
    <Routes>
      <Route element={<GuestRoute />}>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/register" element={<RegisterPage />} />
      </Route>
      <Route element={<ProtectedRoute />}>
        <Route element={<ServicesProvider />}>
          <Route element={<AppShell />}>
            <Route path="/dashboard" element={<DashboardPage />} />
            <Route path="/services" element={<ServicesPage />} />
            <Route path="/services/new" element={<NewServicePage />} />
            <Route path="/services/:serviceId/edit" element={<EditServicePage />} />
            <Route path="/services/:serviceId" element={<ServiceDetailsPage />}>
              <Route index element={<ServiceSectionPage section="overview" />} />
              <Route path="checks" element={<ServiceSectionPage section="checks" />} />
              <Route path="incidents" element={<ServiceSectionPage section="incidents" />} />
            </Route>
          </Route>
        </Route>
      </Route>
      <Route path="/" element={<Navigate to="/dashboard" replace />} />
      <Route path="*" element={<NotFoundPage />} />
    </Routes>
  );
}
