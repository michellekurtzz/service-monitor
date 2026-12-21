import { useEffect, useRef, useState } from "react";
import { Link, NavLink, Outlet, useParams } from "react-router";
import Icon from "../components/icons/Icon";
import PageHeader from "../components/layout/PageHeader";
import { useAuth } from "../hooks/AuthProvider";
import { useServices } from "../hooks/ServicesProvider";
import { checkErrorMessage, runServiceCheck } from "../services/serviceApi";

const sections = [
  { label: "Overview", suffix: "" },
  { label: "Checks", suffix: "/checks" },
  { label: "Incidents", suffix: "/incidents" },
];

type CheckFeedback = {
  serviceId: number;
  type: "success" | "error";
  message: string;
};

export type ServiceDetailsOutletContext = {
  checkRevision: number;
};

export default function ServiceDetailsPage() {
  const { serviceId } = useParams();
  const { state } = useServices();
  const { requestAuthenticated } = useAuth();
  const service = state.status === "ready"
    ? state.services.find((item) => String(item.id) === serviceId)
    : undefined;
  const title = service?.name
    ?? (state.status === "loading" ? "Loading service…" : state.status === "error" ? "Service unavailable" : "Service not found");
  const description = service
    ? "Configuration and monitoring history for this service."
    : state.status === "error"
      ? "Service configuration could not be loaded from the inventory."
      : state.status === "loading"
        ? "Loading service configuration."
        : "This service is not in your inventory.";
  const [runningServiceIds, setRunningServiceIds] = useState<number[]>([]);
  const [checkFeedback, setCheckFeedback] = useState<CheckFeedback | null>(null);
  const [checkRevision, setCheckRevision] = useState(0);
  const checkRequestsInFlight = useRef(new Set<number>());
  const activeServiceId = useRef<number | null>(null);

  useEffect(() => {
    activeServiceId.current = service?.id ?? null;
  }, [service?.id]);

  async function handleRunCheck() {
    if (!service || checkRequestsInFlight.current.has(service.id)) return;

    const requestedServiceId = service.id;
    checkRequestsInFlight.current.add(requestedServiceId);
    setRunningServiceIds((ids) => [...ids, requestedServiceId]);
    setCheckFeedback(null);

    try {
      await runServiceCheck(requestAuthenticated, requestedServiceId);
      if (activeServiceId.current === requestedServiceId) {
        setCheckRevision((revision) => revision + 1);
        setCheckFeedback({
          serviceId: requestedServiceId,
          type: "success",
          message: "Manual check recorded.",
        });
      }
    } catch (error) {
      if (activeServiceId.current === requestedServiceId) {
        setCheckFeedback({
          serviceId: requestedServiceId,
          type: "error",
          message: checkErrorMessage(error, "run"),
        });
      }
    } finally {
      checkRequestsInFlight.current.delete(requestedServiceId);
      setRunningServiceIds((ids) => ids.filter((id) => id !== requestedServiceId));
    }
  }

  const isRunningCheck = service ? runningServiceIds.includes(service.id) : false;
  const visibleFeedback = service && checkFeedback?.serviceId === service.id
    ? checkFeedback
    : null;

  return (
    <>
      <Link className="back-link" to="/services">
        <Icon name="arrow-left" size={15} />
        Services
      </Link>
      <PageHeader
        title={title}
        description={description}
        action={service && (
          <button
            className="button button--primary"
            type="button"
            aria-label={`${isRunningCheck ? "Running check for" : "Run check for"} ${service.name}`}
            aria-busy={isRunningCheck}
            disabled={isRunningCheck}
            onClick={handleRunCheck}
          >
            {isRunningCheck ? "Running check..." : "Run check"}
          </button>
        )}
      />
      {service && isRunningCheck && (
        <p className="check-action-feedback" role="status" aria-live="polite">
          Running a manual check for {service.name}.
        </p>
      )}
      {service && visibleFeedback && (
        <p
          className={`check-action-feedback check-action-feedback--${visibleFeedback.type}`}
          role={visibleFeedback.type === "error" ? "alert" : "status"}
          aria-live={visibleFeedback.type === "error" ? "assertive" : "polite"}
        >
          {visibleFeedback.message}
        </p>
      )}
      {service && (
        <section className="service-detail-summary" aria-label="Service configuration">
          <div className="service-detail-item">
            <span className="service-detail-label">Endpoint</span>
            <code className="service-detail-url">{service.url}</code>
          </div>
          <div className="service-detail-item">
            <span className="service-detail-label">Monitoring configuration</span>
            <span className={`schedule-state${service.is_active ? " schedule-state--on" : ""}`}>
              <span className="schedule-dot" aria-hidden="true" />
              {service.is_active ? "Scheduled" : "Paused"}
            </span>
            <p className="service-detail-note">This setting does not indicate endpoint availability.</p>
          </div>
        </section>
      )}
      <nav className="section-tabs" aria-label="Service sections">
        {sections.map(({ label, suffix }) => (
          <NavLink
            key={label}
            end={suffix === ""}
            to={`/services/${serviceId}${suffix}`}
            className={({ isActive }) => `section-tab${isActive ? " section-tab--active" : ""}`}
          >
            {label}
          </NavLink>
        ))}
      </nav>
      <Outlet context={{ checkRevision }} />
    </>
  );
}
