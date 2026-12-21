import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation, useNavigate } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { AuthProvider } from "../hooks/AuthProvider";
import { ThemeProvider } from "../hooks/ThemeProvider";
import type { PublicUser } from "../types/auth";

const user: PublicUser = {
  id: 4,
  name: "Ada Lovelace",
  email: "ada@example.com",
  created_at: "2026-12-01T12:00:00Z",
};

const tokenResponse = {
  access_token: "mock-access-token",
  token_type: "bearer",
  expires_in: 1200,
  user,
};

const mockFetch = vi.fn<typeof fetch>();

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function CurrentPath() {
  const location = useLocation();
  return <output aria-label="Current path">{location.pathname}</output>;
}

function AuthRouteControls() {
  const navigate = useNavigate();
  return (
    <div>
      <button type="button" onClick={() => navigate("/login")}>Open login route</button>
      <button type="button" onClick={() => navigate("/register")}>Open registration route</button>
    </div>
  );
}

function renderAt(path = "/login", showAuthRouteControls = false) {
  return render(
    <ThemeProvider>
      <MemoryRouter initialEntries={[path]}>
        <AuthProvider>
          <App />
          <CurrentPath />
          {showAuthRouteControls && <AuthRouteControls />}
        </AuthProvider>
      </MemoryRouter>
    </ThemeProvider>,
  );
}

async function enterLoginCredentials(userEventInstance: ReturnType<typeof userEvent.setup>) {
  await userEventInstance.type(screen.getByLabelText("Email"), " ADA@example.com ");
  await userEventInstance.type(screen.getByLabelText("Password"), "correct horse battery staple");
}

beforeEach(() => {
  window.localStorage.clear();
  window.sessionStorage.clear();
  mockFetch.mockReset();
  vi.stubGlobal("fetch", mockFetch);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("authentication flow", () => {
  it("registers an account and redirects to login without authenticating", async () => {
    const userEventInstance = userEvent.setup();
    mockFetch.mockResolvedValueOnce(jsonResponse(user, 201));
    renderAt("/register");

    await userEventInstance.type(screen.getByLabelText("Name"), " Ada Lovelace ");
    await userEventInstance.type(screen.getByLabelText("Email"), " ADA@EXAMPLE.COM ");
    await userEventInstance.type(screen.getByLabelText("Password"), "correct horse battery staple");
    await userEventInstance.click(screen.getByRole("button", { name: "Create account" }));

    expect(await screen.findByText("Account created. Sign in with your new credentials.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Sign in" })).toBeInTheDocument();
    expect(screen.getByLabelText("Email")).toHaveValue("");
    expect(screen.getByLabelText("Password")).toHaveValue("");
    expect(screen.getByLabelText("Current path")).toHaveTextContent("/login");
    expect(mockFetch).toHaveBeenCalledWith("/auth/register", expect.objectContaining({
      method: "POST",
      body: JSON.stringify({
        name: "Ada Lovelace",
        email: "ada@example.com",
        password: "correct horse battery staple",
      }),
    }));
    expect(mockFetch).toHaveBeenCalledTimes(1);
  });

  it("shows a safe duplicate-email message without exposing backend details", async () => {
    const userEventInstance = userEvent.setup();
    mockFetch.mockResolvedValueOnce(jsonResponse({ detail: "private database constraint detail" }, 409));
    renderAt("/register");

    await userEventInstance.type(screen.getByLabelText("Name"), "Ada Lovelace");
    await userEventInstance.type(screen.getByLabelText("Email"), "ada@example.com");
    await userEventInstance.type(screen.getByLabelText("Password"), "correct horse battery staple");
    await userEventInstance.click(screen.getByRole("button", { name: "Create account" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("An account with this email is already registered.");
    expect(document.body).not.toHaveTextContent("private database constraint detail");
    expect(screen.getByLabelText("Email")).toHaveValue("ada@example.com");
    expect(screen.getByLabelText("Password")).toHaveValue("correct horse battery staple");
  });

  it("shows a generic message when authentication is unavailable", async () => {
    const userEventInstance = userEvent.setup();
    mockFetch.mockResolvedValueOnce(jsonResponse({ detail: "private signing configuration" }, 503));
    renderAt("/login");

    await enterLoginCredentials(userEventInstance);
    await userEventInstance.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Authentication is temporarily unavailable.");
    expect(document.body).not.toHaveTextContent("private signing configuration");
  });

  it("does not expose registration persistence errors", async () => {
    const userEventInstance = userEvent.setup();
    mockFetch.mockResolvedValueOnce(jsonResponse({ detail: "private database persistence detail" }, 500));
    renderAt("/register");

    await userEventInstance.type(screen.getByLabelText("Name"), "Ada Lovelace");
    await userEventInstance.type(screen.getByLabelText("Email"), "ada@example.com");
    await userEventInstance.type(screen.getByLabelText("Password"), "correct horse battery staple");
    await userEventInstance.click(screen.getByRole("button", { name: "Create account" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("We could not complete this request.");
    expect(document.body).not.toHaveTextContent("private database persistence detail");
  });

  it("logs in with normalized email and keeps the token out of rendered and browser storage", async () => {
    const userEventInstance = userEvent.setup();
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    renderAt("/login");

    await enterLoginCredentials(userEventInstance);
    await userEventInstance.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByRole("heading", { name: "Dashboard" })).toBeInTheDocument();
    expect(screen.getByText("Ada Lovelace")).toBeInTheDocument();
    expect(screen.getByText("ada@example.com")).toBeInTheDocument();
    expect(document.body).not.toHaveTextContent(tokenResponse.access_token);
    expect(window.localStorage.getItem("service-monitor-theme")).toBe("light");
    expect(window.localStorage.length).toBe(1);
    expect(window.sessionStorage.length).toBe(0);
    expect(mockFetch).toHaveBeenCalledWith("/auth/login", expect.objectContaining({
      method: "POST",
      body: JSON.stringify({ email: "ada@example.com", password: "correct horse battery staple" }),
    }));
  });

  it("uses the same generic message for invalid credentials and retains entered fields", async () => {
    const userEventInstance = userEvent.setup();
    mockFetch.mockResolvedValueOnce(jsonResponse({ detail: "Invalid email or password" }, 401));
    renderAt("/login");

    await enterLoginCredentials(userEventInstance);
    await userEventInstance.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Email or password is incorrect.");
    expect(screen.getByLabelText("Email")).toHaveValue("ADA@example.com");
    expect(screen.getByLabelText("Password")).toHaveValue("correct horse battery staple");
    expect(document.body).not.toHaveTextContent("Invalid email or password");
  });

  it("redirects an unauthenticated visitor away from a protected route", () => {
    renderAt("/services");
    expect(screen.getByRole("heading", { name: "Sign in" })).toBeInTheDocument();
    expect(screen.getByLabelText("Current path")).toHaveTextContent("/login");
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("allows an authenticated user to open a protected service route", async () => {
    const userEventInstance = userEvent.setup();
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    renderAt("/login");

    await enterLoginCredentials(userEventInstance);
    await userEventInstance.click(screen.getByRole("button", { name: "Sign in" }));
    await screen.findByRole("heading", { name: "Dashboard" });
    await userEventInstance.click(screen.getByRole("link", { name: "Services" }));

    expect(await screen.findByRole("heading", { name: "Services" })).toBeInTheDocument();
    expect(screen.getByLabelText("Current path")).toHaveTextContent("/services");
  });

  it("redirects authenticated visitors from login and registration to the dashboard", async () => {
    const userEventInstance = userEvent.setup();
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    renderAt("/login", true);

    await enterLoginCredentials(userEventInstance);
    await userEventInstance.click(screen.getByRole("button", { name: "Sign in" }));
    await screen.findByRole("heading", { name: "Dashboard" });
    await userEventInstance.click(screen.getByRole("button", { name: "Open registration route" }));
    await waitFor(() => expect(screen.getByLabelText("Current path")).toHaveTextContent("/dashboard"));
    await userEventInstance.click(screen.getByRole("button", { name: "Open login route" }));

    await waitFor(() => expect(screen.getByLabelText("Current path")).toHaveTextContent("/dashboard"));
    expect(screen.getByRole("heading", { name: "Dashboard" })).toBeInTheDocument();
  });

  it("logs out, clears the in-memory session, and redirects to login", async () => {
    const userEventInstance = userEvent.setup();
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    renderAt("/login");

    await enterLoginCredentials(userEventInstance);
    await userEventInstance.click(screen.getByRole("button", { name: "Sign in" }));
    await screen.findByRole("heading", { name: "Dashboard" });
    await userEventInstance.click(screen.getByRole("button", { name: "Sign out" }));

    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
    expect(screen.getByLabelText("Current path")).toHaveTextContent("/login");
    expect(document.body).not.toHaveTextContent(tokenResponse.access_token);
  });

  it("does not restore authentication after a provider remount", async () => {
    const userEventInstance = userEvent.setup();
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    const firstRender = renderAt("/login");

    await enterLoginCredentials(userEventInstance);
    await userEventInstance.click(screen.getByRole("button", { name: "Sign in" }));
    await screen.findByRole("heading", { name: "Dashboard" });
    firstRender.unmount();

    renderAt("/dashboard");
    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
    expect(mockFetch).toHaveBeenCalledTimes(2);
    expect(window.localStorage.getItem("service-monitor-theme")).toBe("light");
    expect(window.sessionStorage.length).toBe(0);
  });

  it("shows field-specific registration validation without making a request", async () => {
    const userEventInstance = userEvent.setup();
    renderAt("/register");

    await userEventInstance.type(screen.getByLabelText("Name"), "   ");
    await userEventInstance.type(screen.getByLabelText("Email"), "not-an-email");
    await userEventInstance.type(screen.getByLabelText("Password"), "short");
    await userEventInstance.click(screen.getByRole("button", { name: "Create account" }));

    expect(screen.getByText("Enter a name from 1 to 100 characters.")).toBeInTheDocument();
    expect(screen.getByText("Enter a valid email address.")).toBeInTheDocument();
    expect(screen.getByText("Password must be between 12 and 128 characters.")).toBeInTheDocument();
    expect(screen.getByLabelText("Name")).toHaveAttribute("aria-invalid", "true");
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("maps validation errors to safe field messages", async () => {
    const userEventInstance = userEvent.setup();
    mockFetch.mockResolvedValueOnce(jsonResponse({
      detail: [
        { loc: ["body", "email"], msg: "invalid value private-sentinel", type: "value_error" },
        { loc: ["body", "password"], msg: "invalid value private-sentinel", type: "value_error" },
      ],
    }, 422));
    renderAt("/login");

    await enterLoginCredentials(userEventInstance);
    await userEventInstance.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByText("Enter a valid email address.")).toBeInTheDocument();
    expect(screen.getByText("Password must be 128 characters or fewer.")).toBeInTheDocument();
    expect(document.body).not.toHaveTextContent("private-sentinel");
  });

  it("blocks duplicate submissions while a request is pending", async () => {
    const userEventInstance = userEvent.setup();
    let resolveResponse!: (response: Response) => void;
    mockFetch.mockImplementation(() => new Promise((resolve) => { resolveResponse = resolve; }));
    renderAt("/login");

    await enterLoginCredentials(userEventInstance);
    const form = screen.getByRole("form", { name: "Sign in" });
    fireEvent.submit(form);
    fireEvent.submit(form);

    expect(mockFetch).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("button", { name: "Signing in…" })).toBeDisabled();
    resolveResponse(jsonResponse(tokenResponse));
    expect(await screen.findByRole("heading", { name: "Dashboard" })).toBeInTheDocument();
  });

  it("shows a safe message when the backend cannot be reached", async () => {
    const userEventInstance = userEvent.setup();
    mockFetch.mockRejectedValueOnce(new TypeError("private network detail"));
    renderAt("/login");

    await enterLoginCredentials(userEventInstance);
    await userEventInstance.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("The authentication service could not be reached.");
    expect(document.body).not.toHaveTextContent("private network detail");
  });

  it("handles a successful status with an empty response body safely", async () => {
    const userEventInstance = userEvent.setup();
    mockFetch.mockResolvedValueOnce(new Response(null, { status: 201 }));
    renderAt("/register");

    await userEventInstance.type(screen.getByLabelText("Name"), "Ada Lovelace");
    await userEventInstance.type(screen.getByLabelText("Email"), "ada@example.com");
    await userEventInstance.type(screen.getByLabelText("Password"), "correct horse battery staple");
    await userEventInstance.click(screen.getByRole("button", { name: "Create account" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("The server returned an unexpected response.");
    expect(screen.getByLabelText("Current path")).toHaveTextContent("/register");
  });
});
