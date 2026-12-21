import { Link } from "react-router";
import Icon from "../components/icons/Icon";
import PageHeader from "../components/layout/PageHeader";
import ServiceInventory from "../components/services/ServiceInventory";
import { useServices } from "../hooks/ServicesProvider";

export default function DashboardPage() {
  const { state, refresh, remove } = useServices();
  const services = state.status === "ready" ? state.services : [];
  const activeCount = services.filter((service) => service.is_active).length;
  const inactiveCount = services.length - activeCount;

  return (
    <>
      <PageHeader
        title="Dashboard"
        description="A concise view of your registered services and their configuration."
        action={<Link className="button button--secondary" to="/services">View services</Link>}
      />

      <section className="overview-status" aria-labelledby="overview-status-title">
        <div className="overview-status-heading">
          <span className="overview-mark"><Icon name="activity" size={20} /></span>
          <div>
            <p className="section-kicker">System overview</p>
            <h2 id="overview-status-title">Service configuration overview</h2>
          </div>
          <span className="status-pill status-pill--unknown">
            <span className="status-dot" aria-hidden="true" />
            {state.status === "loading" ? "Loading" : state.status === "error" ? "Inventory unavailable" : "Configuration only"}
          </span>
        </div>
        <p className="overview-status-description">
          The backend does not provide a global availability or uptime summary. Active and paused counts describe configuration only, not endpoint health.
        </p>
        {state.status === "error" && (
          <p className="overview-status-description overview-status-load-error">
            The service inventory could not be loaded. This does not report whether monitored endpoints are available.
          </p>
        )}
        {state.status === "ready" ? (
          <p className="overview-counts" aria-label="Service configuration counts">
            <strong>{services.length}</strong> configured <span aria-hidden="true">·</span>
            <strong>{activeCount}</strong> active <span aria-hidden="true">·</span>
            <strong>{inactiveCount}</strong> paused
          </p>
        ) : state.status === "loading" ? (
          <p className="overview-counts">Loading service configuration…</p>
        ) : null}
      </section>

      <section className="page-section" aria-labelledby="dashboard-inventory-title">
        <div className="section-heading">
          <div>
            <h2 id="dashboard-inventory-title">Service inventory</h2>
            <p>Configured endpoints returned for your account.</p>
          </div>
          <Link className="text-link" to="/services">Open inventory</Link>
        </div>
        <ServiceInventory state={state} onRefresh={refresh} onRetry={refresh} onDelete={remove} limit={5} />
      </section>
    </>
  );
}
