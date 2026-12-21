export type Service = {
  id: number;
  name: string;
  url: string;
  description: string | null;
  is_active: boolean;
  created_at: string;
  updated_at: string;
};

export type CreateServiceInput = {
  name: string;
  url: string;
  description?: string;
  is_active: boolean;
};

export type UpdateServiceInput = Partial<Omit<CreateServiceInput, "description">> & {
  description?: string | null;
};

export type ServiceCheck = {
  id: number;
  service_id: number;
  is_available: boolean;
  status_code: number | null;
  response_time_ms: number | null;
  error_message: string | null;
  checked_at: string;
};

export type ServiceCheckFilters = {
  limit?: number;
  offset?: number;
  is_available?: boolean;
};

export type IncidentStatus = "open" | "resolved";

export type Incident = {
  id: number;
  service_id: number;
  title: string;
  description: string | null;
  status: IncidentStatus;
  opened_at: string;
  resolved_at: string | null;
};

export type IncidentFilters = {
  limit?: number;
  offset?: number;
  status?: IncidentStatus;
};
