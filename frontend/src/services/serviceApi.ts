import { ApiError, type AuthenticatedRequest } from "./http";
import type {
  CreateServiceInput,
  Incident,
  IncidentFilters,
  Service,
  ServiceCheck,
  ServiceCheckFilters,
  UpdateServiceInput,
} from "../types/service";

function isService(value: unknown): value is Service {
  if (typeof value !== "object" || value === null) return false;
  const service = value as Record<string, unknown>;
  return Number.isInteger(service.id)
    && typeof service.name === "string"
    && typeof service.url === "string"
    && (typeof service.description === "string" || service.description === null)
    && typeof service.is_active === "boolean"
    && typeof service.created_at === "string"
    && typeof service.updated_at === "string";
}

export async function getServices(request: AuthenticatedRequest): Promise<Service[]> {
  const result = await request<unknown>("/services", "GET");
  if (!Array.isArray(result) || !result.every(isService)) {
    throw new ApiError("invalid-response", 200);
  }
  return result;
}

export async function createService(
  request: AuthenticatedRequest,
  payload: CreateServiceInput,
): Promise<Service> {
  const result = await request<unknown>("/services", "POST", payload);
  if (!isService(result)) throw new ApiError("invalid-response", 201);
  return result;
}

export async function updateService(
  request: AuthenticatedRequest,
  serviceId: number,
  payload: UpdateServiceInput,
): Promise<Service> {
  const result = await request<unknown>(`/services/${serviceId}`, "PATCH", payload);
  if (!isService(result)) throw new ApiError("invalid-response", 200);
  return result;
}

export async function deleteService(request: AuthenticatedRequest, serviceId: number): Promise<void> {
  await request<void>(`/services/${serviceId}`, "DELETE");
}

function isServiceCheck(value: unknown): value is ServiceCheck {
  if (typeof value !== "object" || value === null) return false;
  const check = value as Record<string, unknown>;
  return Number.isInteger(check.id)
    && Number.isInteger(check.service_id)
    && typeof check.is_available === "boolean"
    && (typeof check.status_code === "number" || check.status_code === null)
    && (typeof check.response_time_ms === "number" || check.response_time_ms === null)
    && (typeof check.error_message === "string" || check.error_message === null)
    && typeof check.checked_at === "string"
    && !Number.isNaN(Date.parse(check.checked_at));
}

export async function runServiceCheck(
  request: AuthenticatedRequest,
  serviceId: number,
): Promise<ServiceCheck> {
  const result = await request<unknown>(`/services/${serviceId}/checks`, "POST");
  if (!isServiceCheck(result)) throw new ApiError("invalid-response", 201);
  return result;
}

export async function getServiceChecks(
  request: AuthenticatedRequest,
  serviceId: number,
  filters: ServiceCheckFilters = {},
): Promise<ServiceCheck[]> {
  const query = new URLSearchParams();
  query.set("limit", String(filters.limit ?? 50));
  query.set("offset", String(filters.offset ?? 0));
  if (filters.is_available !== undefined) query.set("is_available", String(filters.is_available));

  const result = await request<unknown>(`/services/${serviceId}/checks?${query.toString()}`, "GET");
  if (!Array.isArray(result) || !result.every(isServiceCheck)) {
    throw new ApiError("invalid-response", 200);
  }
  return result;
}

function isIncident(value: unknown): value is Incident {
  if (typeof value !== "object" || value === null) return false;
  const incident = value as Record<string, unknown>;
  const hasOpenedAt = typeof incident.opened_at === "string"
    && !Number.isNaN(Date.parse(incident.opened_at));
  const hasResolvedAt = incident.resolved_at === null
    || (typeof incident.resolved_at === "string" && !Number.isNaN(Date.parse(incident.resolved_at)));

  return Number.isInteger(incident.id)
    && Number.isInteger(incident.service_id)
    && typeof incident.title === "string"
    && (typeof incident.description === "string" || incident.description === null)
    && (incident.status === "open" || incident.status === "resolved")
    && hasOpenedAt
    && hasResolvedAt
    && (incident.status === "open" ? incident.resolved_at === null : typeof incident.resolved_at === "string");
}

export async function getServiceIncidents(
  request: AuthenticatedRequest,
  serviceId: number,
  filters: IncidentFilters = {},
): Promise<Incident[]> {
  const query = new URLSearchParams();
  query.set("limit", String(filters.limit ?? 50));
  query.set("offset", String(filters.offset ?? 0));
  if (filters.status !== undefined) query.set("status", filters.status);

  const result = await request<unknown>(`/services/${serviceId}/incidents?${query.toString()}`, "GET");
  if (!Array.isArray(result) || !result.every(isIncident)) {
    throw new ApiError("invalid-response", 200);
  }
  return result;
}

export function incidentErrorMessage(error: unknown): string {
  if (!(error instanceof ApiError)) {
    return "Incident history could not be loaded. Check your connection and try again.";
  }
  if (error.code === "network") return "The incident API could not be reached. Check your connection and try again.";
  if (error.code === "unauthorized") return "Your session has expired. Sign in again to continue.";
  if (error.code === "not-found") return "This service could not be found or is no longer available.";
  if (error.code === "validation") return "The incident history request was not accepted. Review the selected filters and try again.";
  if (error.code === "unavailable") return "The incident API is temporarily unavailable. Try again later.";
  return "Incident history could not be loaded. Try again later.";
}

export function checkErrorMessage(error: unknown, action: "run" | "load"): string {
  if (!(error instanceof ApiError)) return "Checks could not be retrieved. Check your connection and try again.";
  if (error.code === "network") return "The check API could not be reached. Check your connection and try again.";
  if (error.code === "unauthorized") return "Your session has expired. Sign in again to continue.";
  if (error.code === "not-found") return "This service could not be found or is no longer available.";
  if (error.code === "validation") return "The check request was not accepted. Review the service and try again.";
  if (error.code === "unavailable") return "The check API is temporarily unavailable. Try again later.";
  if (action === "run") return "The check could not be recorded. Try again later.";
  return "Check history could not be loaded. Try again later.";
}

export function serviceErrorMessage(
  error: unknown,
  action: "load" | "create" | "update" | "delete",
): string {
  if (!(error instanceof ApiError)) return "We could not complete this request. Try again later.";
  if (error.code === "network") return "Service data could not be reached. Check your connection and try again.";
  if (error.code === "unauthorized") return "Your session has expired. Sign in again to continue.";
  if (error.code === "not-found") return "This service could not be found or is no longer available.";
  if (error.code === "validation") return "Please review the service details and try again.";
  if (error.code === "unavailable") return "The service API is temporarily unavailable. Try again later.";
  if (action === "load") return "Services could not be loaded. Try again later.";
  if (action === "delete") return "The service could not be deleted. Try again later.";
  if (action === "update") return "The service could not be updated. Try again later.";
  return "The service could not be saved. Try again later.";
}
