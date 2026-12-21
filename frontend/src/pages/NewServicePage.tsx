import { useNavigate } from "react-router";
import ServiceForm from "../components/services/ServiceForm";
import PageHeader from "../components/layout/PageHeader";
import { useServices } from "../hooks/ServicesProvider";
import type { CreateServiceInput } from "../types/service";

export default function NewServicePage() {
  const navigate = useNavigate();
  const { create } = useServices();

  async function handleCreate(payload: CreateServiceInput) {
    await create(payload);
    navigate("/services");
  }

  return (
    <>
      <PageHeader
        title="Add a service"
        description="Describe the endpoint and whether it should be included in scheduled checks."
      />
      <ServiceForm mode="create" onSubmit={handleCreate} />
    </>
  );
}
