import { ApiError, requestJson } from "./http";
import type { LoginInput, LoginResponse, PublicUser, RegistrationInput } from "../types/auth";

export function normalizeEmail(email: string) {
  return email.trim().toLowerCase();
}

function isPublicUser(value: unknown): value is PublicUser {
  if (typeof value !== "object" || value === null) return false;
  const user = value as Record<string, unknown>;
  return Number.isInteger(user.id)
    && typeof user.name === "string"
    && typeof user.email === "string"
    && typeof user.created_at === "string";
}

export async function registerAccount(input: RegistrationInput): Promise<PublicUser> {
  const result = await requestJson<unknown>("/auth/register", "POST", {
    name: input.name.trim(),
    email: normalizeEmail(input.email),
    password: input.password,
  });
  if (!isPublicUser(result)) throw new ApiError("invalid-response", 201);
  return result;
}

export async function loginAccount(input: LoginInput): Promise<LoginResponse> {
  const result = await requestJson<unknown>("/auth/login", "POST", {
    email: normalizeEmail(input.email),
    password: input.password,
  });
  if (typeof result !== "object" || result === null) {
    throw new ApiError("invalid-response", 200);
  }

  const tokenResponse = result as Record<string, unknown>;
  if (
    typeof tokenResponse.access_token !== "string"
    || tokenResponse.access_token.length === 0
    || tokenResponse.token_type !== "bearer"
    || typeof tokenResponse.expires_in !== "number"
    || !Number.isFinite(tokenResponse.expires_in)
    || tokenResponse.expires_in <= 0
    || !isPublicUser(tokenResponse.user)
  ) {
    throw new ApiError("invalid-response", 200);
  }

  return tokenResponse as LoginResponse;
}
