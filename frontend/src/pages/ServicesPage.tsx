import { Link } from "react-router";
import PageHeader from "../components/layout/PageHeader";
import ServiceInventory from "../components/services/ServiceInventory";
import { useServices } from "../hooks/ServicesProvider";

export default function ServicesPage() {
  const { state, refresh, remove } = useServices();
  return (
    <>
      <PageHeader
        title="Services"
        description="Endpoints configured for your account."
        action={<Link className="button button--primary" to="/services/new">Add service</Link>}
      />
      <section className="page-section" aria-labelledby="service-inventory-title">
        <div className="section-heading">
          <div>
            <h2 id="service-inventory-title">Service inventory</h2>
            <p>Name, endpoint, configuration, and update time. Availability is not shown here.</p>
          </div>
        </div>
        <ServiceInventory state={state} onRefresh={refresh} onRetry={refresh} onDelete={remove} />
      </section>
    </>
  );
}
