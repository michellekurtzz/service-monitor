import type { ApiError } from "./http";

export type AuthField = "name" | "email" | "password";
export type AuthFieldErrors = Partial<Record<AuthField, string>>;

const emailPattern = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

export function validateEmail(email: string): string | undefined {
  const normalized = email.trim().toLowerCase();
  if (normalized.length < 3 || normalized.length > 254 || !emailPattern.test(normalized)) {
    return "Enter a valid email address.";
  }
  return undefined;
}

export function validateLoginFields(email: string, password: string): AuthFieldErrors {
  const errors: AuthFieldErrors = {};
  const emailError = validateEmail(email);
  if (emailError) errors.email = emailError;
  if (!password) errors.password = "Enter your password.";
  else if (password.length > 128) errors.password = "Password must be 128 characters or fewer.";
  return errors;
}

export function validateRegistrationFields(
  name: string,
  email: string,
  password: string,
): AuthFieldErrors {
  const errors: AuthFieldErrors = {};
  const trimmedName = name.trim();
  if (!trimmedName || trimmedName.length > 100) {
    errors.name = "Enter a name from 1 to 100 characters.";
  }
  const emailError = validateEmail(email);
  if (emailError) errors.email = emailError;
  if (password.length < 12 || password.length > 128) {
    errors.password = "Password must be between 12 and 128 characters.";
  }
  return errors;
}

export function mapApiValidationFields(
  error: ApiError,
  registration: boolean,
): AuthFieldErrors {
  const errors: AuthFieldErrors = {};
  for (const field of error.validationFields) {
    if (field === "name") errors.name = "Enter a name from 1 to 100 characters.";
    if (field === "email") errors.email = "Enter a valid email address.";
    if (field === "password") {
      errors.password = registration
        ? "Password must be between 12 and 128 characters."
        : "Password must be 128 characters or fewer.";
    }
  }
  return errors;
}
