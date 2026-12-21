import { Link, useNavigate, useParams } from "react-router";
import EmptyState from "../components/common/EmptyState";
import ServiceForm from "../components/services/ServiceForm";
import PageHeader from "../components/layout/PageHeader";
import { useServices } from "../hooks/ServicesProvider";
import type { UpdateServiceInput } from "../types/service";

export default function EditServicePage() {
  const { serviceId } = useParams();
  const navigate = useNavigate();
  const { state, refresh, update } = useServices();
  const id = serviceId && /^\d+$/.test(serviceId) ? Number(serviceId) : null;

  if (state.status === "loading") {
    return <p className="inventory-feedback" role="status">Loading service details…</p>;
  }

  if (state.status === "error") {
    return (
      <div className="inventory-error" role="alert">
        <p>{state.message}</p>
        <button className="button button--secondary" type="button" onClick={refresh}>Retry</button>
      </div>
    );
  }

  const service = id === null ? undefined : state.services.find((item) => item.id === id);
  if (!service) {
    return (
      <>
        <PageHeader title="Edit service" />
        <EmptyState
          icon="server"
          title="Service not found"
          description="This service could not be found or is no longer available."
          action={<Link className="text-link" to="/services">Back to services</Link>}
        />
      </>
    );
  }

  const serviceToUpdate = service;
  async function handleUpdate(payload: UpdateServiceInput) {
    await update(serviceToUpdate.id, payload);
    navigate("/services");
  }

  return (
    <>
      <PageHeader
        title="Edit service"
        description={`Update the configuration for ${serviceToUpdate.name}.`}
      />
      <ServiceForm key={serviceToUpdate.id} mode="edit" initialService={serviceToUpdate} onSubmit={handleUpdate} />
    </>
  );
}
