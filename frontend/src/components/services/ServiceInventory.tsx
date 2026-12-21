import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import EmptyState from "../common/EmptyState";
import { serviceErrorMessage } from "../../services/serviceApi";
import type { Service } from "../../types/service";
import DeleteServiceDialog from "./DeleteServiceDialog";

export type ServiceInventoryState =
  | { status: "loading" }
  | { status: "error"; message: string }
  | { status: "ready"; services: Service[] };

type ServiceInventoryProps = {
  state: ServiceInventoryState;
  onRefresh: () => void;
  onRetry?: () => void;
  onDelete: (serviceId: number) => Promise<void>;
  limit?: number;
};

function UpdatedAt({ value }: { value: string }) {
  const timestamp = new Date(value);
  const label = Number.isNaN(timestamp.getTime())
    ? "Unknown"
    : new Intl.DateTimeFormat(undefined, { dateStyle: "medium" }).format(timestamp);

  return <time dateTime={value}>{label}</time>;
}

export default function ServiceInventory({ state, onRefresh, onRetry, onDelete, limit }: ServiceInventoryProps) {
  const [deletingService, setDeletingService] = useState<Service | null>(null);
  const [deletePending, setDeletePending] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const deleteLock = useRef(false);
  const deleteTrigger = useRef<HTMLButtonElement | null>(null);
  const refreshButton = useRef<HTMLButtonElement>(null);
  const dialogWasOpen = useRef(false);

  useEffect(() => {
    if (deletingService) {
      dialogWasOpen.current = true;
    } else if (dialogWasOpen.current) {
      dialogWasOpen.current = false;
      const focusTarget = deleteTrigger.current?.isConnected ? deleteTrigger.current : refreshButton.current;
      focusTarget?.focus();
    }
  }, [deletingService]);

  function requestDelete(service: Service, trigger: HTMLButtonElement) {
    deleteTrigger.current = trigger;
    setDeleteError(null);
    setDeletingService(service);
  }

  async function confirmDelete() {
    if (!deletingService || deleteLock.current) return;
    deleteLock.current = true;
    setDeletePending(true);
    setDeleteError(null);
    try {
      await onDelete(deletingService.id);
      setDeletingService(null);
    } catch (error) {
      setDeleteError(serviceErrorMessage(error, "delete"));
    } finally {
      deleteLock.current = false;
      setDeletePending(false);
    }
  }

  if (state.status === "loading") {
    return (
      <>
        <div className="inventory-toolbar">
          <button ref={refreshButton} className="inventory-refresh" type="button" disabled>Refreshing…</button>
        </div>
        <p className="inventory-feedback" role="status" aria-live="polite">Loading services…</p>
      </>
    );
  }

  if (state.status === "error") {
    return (
      <div className="inventory-error" role="alert">
        <p>{state.message}</p>
        {onRetry && <button className="button button--secondary" type="button" onClick={onRetry}>Retry</button>}
      </div>
    );
  }

  const refreshAction = (
    <div className="inventory-toolbar">
      <button ref={refreshButton} className="inventory-refresh" type="button" onClick={onRefresh}>Refresh</button>
    </div>
  );

  if (state.services.length === 0) {
    return (
      <>
        {refreshAction}
        <EmptyState
          icon="server"
          title="No services registered yet"
          description="You have not registered any services yet. Add an endpoint to begin building your inventory."
          action={<Link className="text-link" to="/services/new">Add a service</Link>}
        />
      </>
    );
  }

  const visibleServices = limit ? state.services.slice(0, limit) : state.services;

  return (
    <>
      {refreshAction}
      <div className="inventory-table-wrap">
        <table className="inventory-table">
          <thead>
            <tr>
              <th scope="col">Service</th>
              <th scope="col">Endpoint</th>
              <th scope="col">Schedule</th>
              <th scope="col">Updated</th>
              <th scope="col">Actions</th>
            </tr>
          </thead>
          <tbody>
            {visibleServices.map((service) => (
              <tr key={service.id}>
                <td data-label="Service">
                  <Link className="inventory-service-link" to={`/services/${service.id}`}>
                    {service.name}
                  </Link>
                  {service.description && <small className="inventory-description">{service.description}</small>}
                </td>
                <td className="endpoint-cell" data-label="Endpoint">{service.url}</td>
                <td data-label="Schedule">
                  <span className={`schedule-state${service.is_active ? " schedule-state--on" : ""}`}>
                    <span className="schedule-dot" aria-hidden="true" />
                    {service.is_active ? "Scheduled" : "Paused"}
                  </span>
                </td>
                <td data-label="Updated"><UpdatedAt value={service.updated_at} /></td>
                <td data-label="Actions">
                  <div className="inventory-row-actions">
                    <Link
                      className="inventory-view-link"
                      to={`/services/${service.id}`}
                      aria-label={`View details for ${service.name}`}
                    >
                      View details
                    </Link>
                    <Link className="inventory-edit-link" to={`/services/${service.id}/edit`}>Edit</Link>
                    <button
                      className="inventory-delete-button"
                      type="button"
                      onClick={(event) => requestDelete(service, event.currentTarget)}
                    >
                      Delete
                    </button>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {limit && state.services.length > limit && (
          <p className="inventory-more"><Link className="text-link" to="/services">View all {state.services.length} services</Link></p>
        )}
      </div>
      {deletingService && (
        <DeleteServiceDialog
          serviceName={deletingService.name}
          pending={deletePending}
          error={deleteError}
          onCancel={() => { if (!deletePending) setDeletingService(null); }}
          onConfirm={confirmDelete}
        />
      )}
    </>
  );
}
