import { useEffect, useRef, useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router";
import { useAuth } from "../../hooks/AuthProvider";
import Icon from "../icons/Icon";
import ThemeToggle from "./ThemeToggle";

function getPageContext(pathname: string) {
  if (pathname === "/dashboard") return "Dashboard";
  if (pathname === "/services") return "Services";
  if (pathname === "/services/new") return "Add a service";
  if (pathname.endsWith("/edit")) return "Edit service";
  if (pathname.endsWith("/checks")) return "Check history";
  if (pathname.endsWith("/incidents")) return "Incident history";
  return "Service details";
}

export default function AppShell() {
  const [navigationOpen, setNavigationOpen] = useState(false);
  const menuButtonRef = useRef<HTMLButtonElement>(null);
  const location = useLocation();
  const navigate = useNavigate();
  const { user, logout } = useAuth();

  function handleLogout() {
    logout();
    navigate("/login", { replace: true });
  }

  useEffect(() => {
    if (!navigationOpen) return;

    function closeOnEscape(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setNavigationOpen(false);
        menuButtonRef.current?.focus();
      }
    }

    window.addEventListener("keydown", closeOnEscape);
    return () => window.removeEventListener("keydown", closeOnEscape);
  }, [navigationOpen]);

  function closeNavigation() {
    setNavigationOpen(false);
    menuButtonRef.current?.focus();
  }

  function closeNavigationAfterRouteChange() {
    if (!navigationOpen) return;
    setNavigationOpen(false);
    document.getElementById("main-content")?.focus();
  }

  return (
    <div className="app-layout">
      <a className="skip-link" href="#main-content">Skip to content</a>
      <button
        ref={menuButtonRef}
        className="mobile-menu-button"
        type="button"
        aria-label={navigationOpen ? "Close navigation" : "Open navigation"}
        aria-expanded={navigationOpen}
        aria-controls="primary-navigation"
        onClick={() => setNavigationOpen((open) => !open)}
      >
        <Icon name="menu" size={19} />
      </button>
      {navigationOpen && (
        <button
          className="navigation-scrim"
          type="button"
          aria-label="Close navigation"
          onClick={closeNavigation}
        />
      )}
      <aside
        id="primary-navigation"
        className={`sidebar${navigationOpen ? " sidebar--open" : ""}`}
        aria-label="Primary navigation"
      >
        <div className="brand">
          <span className="brand-mark"><Icon name="activity" size={21} /></span>
          <span className="brand-name">Service Monitor</span>
        </div>
        <nav className="sidebar-nav" aria-label="Main menu">
          <NavLink
            to="/dashboard"
            end
            onClick={closeNavigationAfterRouteChange}
            className={({ isActive }) => `nav-link${isActive ? " nav-link--active" : ""}`}
          >
            <Icon name="overview" size={18} />
            Dashboard
          </NavLink>
          <NavLink
            to="/services"
            onClick={closeNavigationAfterRouteChange}
            className={({ isActive }) => `nav-link${isActive ? " nav-link--active" : ""}`}
          >
            <Icon name="services" size={18} />
            Services
          </NavLink>
        </nav>
        <div className="sidebar-footer">
          {user && (
            <div className="account-summary" aria-label="Signed-in account">
              <span className="account-initial" aria-hidden="true">{user.name.slice(0, 1).toUpperCase()}</span>
              <span className="account-copy">
                <strong>{user.name}</strong>
                <small>{user.email}</small>
              </span>
            </div>
          )}
          <button className="logout-button" type="button" onClick={handleLogout}>
            Sign out
          </button>
          <span className="appearance-label">Appearance</span>
          <ThemeToggle />
        </div>
      </aside>
      <div className="workspace">
        <header className="topbar">
          <nav aria-label="Breadcrumb">
            <ol className="breadcrumb">
              <li className="breadcrumb-product">Service Monitor</li>
              <li className="breadcrumb-current" aria-current="page">{getPageContext(location.pathname)}</li>
            </ol>
          </nav>
        </header>
        <main className="page-content" id="main-content" tabIndex={-1}>
          <Outlet />
        </main>
      </div>
    </div>
  );
}
