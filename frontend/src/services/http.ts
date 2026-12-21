export type ApiErrorCode =
  | "network"
  | "unauthorized"
  | "not-found"
  | "conflict"
  | "validation"
  | "unavailable"
  | "server"
  | "invalid-response"
  | "unexpected";

const safeMessages: Record<ApiErrorCode, string> = {
  network: "The authentication service could not be reached. Check your connection and try again.",
  unauthorized: "Email or password is incorrect.",
  "not-found": "The requested service is not available.",
  conflict: "An account with this email is already registered.",
  validation: "Please review the highlighted fields.",
  unavailable: "Authentication is temporarily unavailable. Try again later.",
  server: "We could not complete this request. Try again later.",
  "invalid-response": "The server returned an unexpected response. Try again later.",
  unexpected: "We could not complete this request. Try again later.",
};

export class ApiError extends Error {
  readonly code: ApiErrorCode;
  readonly status: number | null;
  readonly validationFields: readonly string[];

  constructor(
    code: ApiErrorCode,
    status: number | null = null,
    validationFields: readonly string[] = [],
  ) {
    super(safeMessages[code]);
    this.name = "ApiError";
    this.code = code;
    this.status = status;
    this.validationFields = validationFields;
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function readValidationFields(body: unknown): string[] {
  if (!isRecord(body) || !Array.isArray(body.detail)) return [];

  const allowedFields = new Set(["name", "email", "password", "url", "description", "is_active"]);
  const fields = new Set<string>();

  for (const issue of body.detail) {
    if (!isRecord(issue) || !Array.isArray(issue.loc)) continue;
    const field = [...issue.loc].reverse().find((part): part is string => typeof part === "string");
    if (field && allowedFields.has(field)) fields.add(field);
  }

  return [...fields];
}

function errorCodeForStatus(status: number): ApiErrorCode {
  if (status === 401) return "unauthorized";
  if (status === 404) return "not-found";
  if (status === 409) return "conflict";
  if (status === 422) return "validation";
  if (status === 503) return "unavailable";
  if (status >= 500) return "server";
  return "unexpected";
}

async function readJson(response: Response): Promise<unknown> {
  let text: string;
  try {
    text = await response.text();
  } catch {
    throw new ApiError("network", response.status);
  }

  if (!text.trim()) return undefined;
  try {
    return JSON.parse(text) as unknown;
  } catch {
    return undefined;
  }
}

export async function requestJson<T>(
  path: string,
  method: "GET" | "POST" | "PATCH" | "DELETE",
  payload?: unknown,
  accessToken?: string,
): Promise<T> {
  let response: Response;
  const headers: Record<string, string> = { Accept: "application/json" };
  const sendsBody = method === "POST" || method === "PATCH";
  if (sendsBody) headers["Content-Type"] = "application/json";
  if (accessToken) headers.Authorization = `Bearer ${accessToken}`;

  try {
    response = await fetch(path, {
      method,
      headers,
      ...(sendsBody ? { body: JSON.stringify(payload) } : {}),
    });
  } catch {
    throw new ApiError("network");
  }

  if (response.status === 204) return undefined as T;
  const body = await readJson(response);
  if (!response.ok) {
    const validationFields = response.status === 422 ? readValidationFields(body) : [];
    throw new ApiError(errorCodeForStatus(response.status), response.status, validationFields);
  }
  if (body === undefined) throw new ApiError("invalid-response", response.status);
  return body as T;
}

export type AuthenticatedRequest = <T>(
  path: string,
  method: "GET" | "POST" | "PATCH" | "DELETE",
  payload?: unknown,
) => Promise<T>;
