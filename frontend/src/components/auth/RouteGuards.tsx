import { Navigate, Outlet } from "react-router";
import { useAuth } from "../../hooks/AuthProvider";

export function ProtectedRoute() {
  const { status } = useAuth();
  return status === "authenticated" ? <Outlet /> : <Navigate to="/login" replace />;
}

export function GuestRoute() {
  const { status } = useAuth();
  return status === "authenticated" ? <Navigate to="/dashboard" replace /> : <Outlet />;
}
