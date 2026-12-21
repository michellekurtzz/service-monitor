import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { AuthProvider } from "../hooks/AuthProvider";
import { ThemeProvider } from "../hooks/ThemeProvider";

const account = {
  id: 4,
  name: "Ada Lovelace",
  email: "ada@example.com",
  created_at: "2026-12-01T12:00:00Z",
};

const tokenResponse = {
  access_token: "mock-service-token",
  token_type: "bearer",
  expires_in: 1200,
  user: account,
};

const service = {
  id: 7,
  name: "Public API",
  url: "https://api.example.test/health",
  description: "Public API endpoint",
  is_active: true,
  created_at: "2026-12-01T12:00:00Z",
  updated_at: "2026-12-02T12:00:00Z",
};

type CheckFixture = {
  id: number;
  service_id: number;
  is_available: boolean;
  status_code: number | null;
  response_time_ms: number | null;
  error_message: string | null;
  checked_at: string;
};

function check(overrides: Partial<CheckFixture> = {}): CheckFixture {
  return {
    id: 91,
    service_id: 7,
    is_available: true,
    status_code: 200,
    response_time_ms: 124,
    error_message: null,
    checked_at: "2026-12-16T15:30:00Z",
    ...overrides,
  };
}

const mockFetch = vi.fn<typeof fetch>();

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function renderApp(path = "/login") {
  return render(
    <ThemeProvider>
      <MemoryRouter initialEntries={[path]}>
        <AuthProvider><App /></AuthProvider>
      </MemoryRouter>
    </ThemeProvider>,
  );
}

async function openChecksPage(options: { active?: boolean; history?: unknown } = {}) {
  const user = userEvent.setup();
  mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
  mockFetch.mockResolvedValueOnce(jsonResponse([{ ...service, is_active: options.active ?? true }]));
  mockFetch.mockResolvedValueOnce(jsonResponse([]));
  mockFetch.mockResolvedValueOnce(jsonResponse(options.history ?? []));
  renderApp();
  await user.type(screen.getByLabelText("Email"), account.email);
  await user.type(screen.getByLabelText("Password"), "correct horse battery staple");
  await user.click(screen.getByRole("button", { name: "Sign in" }));
  await user.click(await screen.findByRole("link", { name: service.name }));
  await user.click(screen.getByRole("link", { name: "Checks" }));
  await screen.findByRole("heading", { name: "Check history" });
  if (options.history === undefined) await screen.findByText("No checks recorded yet");
  return user;
}

function getRunCheckButton() {
  return screen.getByRole("button", { name: /^(Run|Running) check for Public API$/ });
}

beforeEach(() => {
  window.localStorage.clear();
  window.sessionStorage.clear();
  mockFetch.mockReset();
  vi.stubGlobal("fetch", mockFetch);
});

afterEach(() => vi.unstubAllGlobals());

describe("manual service checks and history", () => {
  it("records an available manual check and refreshes history using the authenticated client", async () => {
    const user = await openChecksPage();
    mockFetch.mockResolvedValueOnce(jsonResponse(check(), 201));
    mockFetch.mockResolvedValueOnce(jsonResponse([check()]));

    await user.click(getRunCheckButton());

    expect(await screen.findByText("Manual check recorded.")).toHaveAttribute("role", "status");
    expect(await screen.findByRole("row", { name: /Available 200 124 ms/ })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "The endpoint responded successfully." })).not.toBeInTheDocument();
    expect(document.querySelector('time[datetime="2026-12-16T15:30:00Z"]')).toBeInTheDocument();
    const localizedTime = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "medium" }).format(new Date("2026-12-16T15:30:00Z"));
    expect(screen.getAllByText(localizedTime).length).toBeGreaterThan(0);
    expect(mockFetch).toHaveBeenCalledWith("/services/7/checks", expect.objectContaining({
      method: "POST",
      headers: expect.objectContaining({ Authorization: "Bearer mock-service-token" }),
    }));
    expect(mockFetch).toHaveBeenLastCalledWith("/services/7/checks?limit=50&offset=0", expect.objectContaining({ method: "GET" }));
    expect(screen.getByText("200")).toBeInTheDocument();
    expect(screen.getByText("124 ms")).toBeInTheDocument();
  });

  it("records an unavailable endpoint result for an inactive service and displays its safe error detail", async () => {
    const user = await openChecksPage({ active: false });
    const unavailable = check({
      is_available: false,
      status_code: null,
      response_time_ms: 5000,
      error_message: "Connection timed out",
    });
    mockFetch.mockResolvedValueOnce(jsonResponse(unavailable, 201));
    mockFetch.mockResolvedValueOnce(jsonResponse([unavailable]));

    await user.click(getRunCheckButton());

    expect(await screen.findByText("Manual check recorded.")).toHaveAttribute("role", "status");
    expect(screen.getByRole("row", { name: /Unavailable/ })).toBeInTheDocument();
    expect(screen.getByText("Connection timed out")).toBeInTheDocument();
    expect(mockFetch).toHaveBeenCalledWith("/services/7/checks", expect.objectContaining({ method: "POST" }));
    expect(screen.queryByRole("heading", { name: "The check was recorded, but the endpoint was unavailable." })).not.toBeInTheDocument();
  });

  it("shows a loading state and prevents duplicate manual submissions", async () => {
    const user = await openChecksPage();
    let finishRequest!: (response: Response) => void;
    mockFetch.mockImplementationOnce(() => new Promise((resolve) => { finishRequest = resolve; }));

    await user.click(getRunCheckButton());
    const pendingButton = screen.getByRole("button", { name: "Running check for Public API" });
    expect(pendingButton).toBeDisabled();
    expect(pendingButton).toHaveAttribute("aria-busy", "true");
    expect(screen.getByText("Running a manual check for Public API.")).toHaveAttribute("role", "status");
    fireEvent.click(pendingButton);
    expect(mockFetch.mock.calls.filter(([path, init]) => path === "/services/7/checks" && init?.method === "POST")).toHaveLength(1);

    finishRequest(jsonResponse(check(), 201));
    mockFetch.mockResolvedValueOnce(jsonResponse([check()]));
    expect(await screen.findByText("Manual check recorded.")).toHaveAttribute("role", "status");
    expect(await screen.findByText("124 ms")).toBeInTheDocument();
  });

  it("shows the real latest check on the service overview", async () => {
    const user = userEvent.setup();
    const latest = check({ status_code: 204, response_time_ms: 43 });
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse([service]));
    mockFetch.mockResolvedValueOnce(jsonResponse([latest]));
    renderApp();
    await user.type(screen.getByLabelText("Email"), account.email);
    await user.type(screen.getByLabelText("Password"), "correct horse battery staple");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    await user.click(await screen.findByRole("link", { name: service.name }));

    expect(await screen.findByRole("heading", { name: "Latest check" })).toBeInTheDocument();
    expect(screen.getByText("204")).toBeInTheDocument();
    expect(screen.getByText("43 ms")).toBeInTheDocument();
    expect(mockFetch).toHaveBeenLastCalledWith("/services/7/checks?limit=1&offset=0", expect.objectContaining({ method: "GET" }));
  });

  it("runs a check from the shared service header and refreshes the Overview summary", async () => {
    const user = userEvent.setup();
    const previous = check({ id: 90, status_code: 200, response_time_ms: 43 });
    const latest = check({ id: 92, is_available: false, status_code: 503, response_time_ms: 501 });
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse([service]));
    mockFetch.mockResolvedValueOnce(jsonResponse([previous]));
    renderApp();
    await user.type(screen.getByLabelText("Email"), account.email);
    await user.type(screen.getByLabelText("Password"), "correct horse battery staple");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    await user.click(await screen.findByRole("link", { name: service.name }));

    const runButton = screen.getByRole("button", { name: "Run check for Public API" });
    expect(runButton).toBeInTheDocument();
    document.querySelector<HTMLAnchorElement>(".back-link")?.focus();
    await user.tab();
    expect(runButton).toHaveFocus();

    mockFetch.mockResolvedValueOnce(jsonResponse(latest, 201));
    mockFetch.mockResolvedValueOnce(jsonResponse([latest]));
    await user.keyboard("{Enter}");

    expect(await screen.findByText("Manual check recorded.")).toHaveAttribute("role", "status");
    expect(await screen.findByText("The check was recorded, but the endpoint was unavailable.")).toBeInTheDocument();
    expect(screen.getByText("503")).toBeInTheDocument();
    expect(screen.getByText("501 ms")).toBeInTheDocument();
    expect(mockFetch).toHaveBeenCalledWith("/services/7/checks", expect.objectContaining({
      method: "POST",
      headers: expect.objectContaining({ Authorization: "Bearer mock-service-token" }),
    }));
    expect(mockFetch).toHaveBeenLastCalledWith("/services/7/checks?limit=1&offset=0", expect.objectContaining({ method: "GET" }));
    expect(screen.getAllByRole("button", { name: /Run check for Public API|Running check for Public API/ })).toHaveLength(1);
  });

  it("shows an empty state when no checks have been recorded", async () => {
    const user = userEvent.setup();
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse([service]));
    mockFetch.mockResolvedValueOnce(jsonResponse([]));
    renderApp();
    await user.type(screen.getByLabelText("Email"), account.email);
    await user.type(screen.getByLabelText("Password"), "correct horse battery staple");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    await user.click(await screen.findByRole("link", { name: service.name }));

    expect(await screen.findByText("No checks recorded yet")).toBeInTheDocument();
    expect(screen.queryByText("Available")).not.toBeInTheDocument();
  });

  it("paginates without inventing a total and filters by availability", async () => {
    const firstPage = Array.from({ length: 50 }, (_, index) => check({ id: index + 1 }));
    const user = await openChecksPage({ history: firstPage });
    mockFetch.mockResolvedValueOnce(jsonResponse([]));
    await user.click(screen.getByRole("button", { name: "Next check history page" }));
    expect(await screen.findByText("No additional checks were returned for this page.")).toBeInTheDocument();
    expect(mockFetch).toHaveBeenLastCalledWith("/services/7/checks?limit=50&offset=50", expect.objectContaining({ method: "GET" }));

    mockFetch.mockResolvedValueOnce(jsonResponse([check()]));
    await user.click(screen.getByRole("button", { name: "Previous check history page" }));
    expect(await screen.findByText("Showing checks 1–1")).toBeInTheDocument();

    mockFetch.mockResolvedValueOnce(jsonResponse([check({ id: 52, is_available: false, status_code: 503 })]));
    await user.selectOptions(screen.getByRole("combobox", { name: "Filter by availability" }), "unavailable");
    expect(await screen.findByRole("row", { name: /Unavailable 503/ })).toBeInTheDocument();
    expect(screen.getByText("Showing checks 1–1")).toBeInTheDocument();
    expect(mockFetch).toHaveBeenLastCalledWith("/services/7/checks?limit=50&offset=0&is_available=false", expect.objectContaining({ method: "GET" }));
    expect(screen.queryByText(/of 52/)).not.toBeInTheDocument();
  });

  it("shows only the selected availability and hides stale rows while the next filter loads", async () => {
    const available = check({ id: 93 });
    const unavailable = check({ id: 94, is_available: false, status_code: 503 });
    const user = await openChecksPage({ history: [available, unavailable] });

    mockFetch.mockResolvedValueOnce(jsonResponse([available]));
    await user.selectOptions(screen.getByRole("combobox", { name: "Filter by availability" }), "available");
    expect(await screen.findByRole("row", { name: /Available 200/ })).toBeInTheDocument();
    expect(screen.queryByRole("row", { name: /Unavailable/ })).not.toBeInTheDocument();
    expect(mockFetch).toHaveBeenLastCalledWith("/services/7/checks?limit=50&offset=0&is_available=true", expect.objectContaining({ method: "GET" }));

    let finishUnavailableRequest!: (response: Response) => void;
    mockFetch.mockImplementationOnce(() => new Promise((resolve) => { finishUnavailableRequest = resolve; }));
    await user.selectOptions(screen.getByRole("combobox", { name: "Filter by availability" }), "unavailable");

    expect(screen.getByRole("region", { name: "Check history" })).toHaveAttribute("aria-busy", "true");
    expect(screen.getByText("Refreshing check history...")).toHaveAttribute("role", "status");
    expect(screen.queryByRole("row", { name: /Available/ })).not.toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Filter by availability" })).toBeDisabled();

    finishUnavailableRequest(jsonResponse([unavailable]));
    expect(await screen.findByRole("row", { name: /Unavailable 503/ })).toBeInTheDocument();
    expect(screen.queryByRole("row", { name: /Available/ })).not.toBeInTheDocument();
    expect(mockFetch).toHaveBeenLastCalledWith("/services/7/checks?limit=50&offset=0&is_available=false", expect.objectContaining({ method: "GET" }));
  });

  it("shows a filter-specific empty state when no checks match", async () => {
    const user = await openChecksPage();
    mockFetch.mockResolvedValueOnce(jsonResponse([]));

    await user.selectOptions(screen.getByRole("combobox", { name: "Filter by availability" }), "unavailable");

    expect(await screen.findByText("No checks match this filter")).toBeInTheDocument();
    expect(screen.getByText("No checks match the unavailable result filter.")).toBeInTheDocument();
  });

  it("keeps pagination requests scoped to the selected availability", async () => {
    const filteredPage = Array.from({ length: 50 }, (_, index) => check({
      id: index + 100,
      is_available: false,
      status_code: 503,
    }));
    const user = await openChecksPage();
    mockFetch.mockResolvedValueOnce(jsonResponse(filteredPage));
    await user.selectOptions(screen.getByRole("combobox", { name: "Filter by availability" }), "unavailable");
    expect(await screen.findByText("Showing checks 1–50")).toBeInTheDocument();

    mockFetch.mockResolvedValueOnce(jsonResponse([]));
    await user.click(screen.getByRole("button", { name: "Next check history page" }));

    expect(await screen.findByText("No additional checks were returned for this page.")).toBeInTheDocument();
    expect(mockFetch).toHaveBeenLastCalledWith("/services/7/checks?limit=50&offset=50&is_available=false", expect.objectContaining({ method: "GET" }));
  });

  it("keeps the authenticated page after a network failure and retries history after recovery", async () => {
    const user = userEvent.setup();
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse([service]));
    mockFetch.mockResolvedValueOnce(jsonResponse([]));
    mockFetch.mockRejectedValueOnce(new TypeError("private network detail"));
    renderApp();
    await user.type(screen.getByLabelText("Email"), account.email);
    await user.type(screen.getByLabelText("Password"), "correct horse battery staple");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    await user.click(await screen.findByRole("link", { name: service.name }));
    await user.click(screen.getByRole("link", { name: "Checks" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("could not be reached");
    expect(screen.getByRole("heading", { name: "Check history" })).toBeInTheDocument();

    mockFetch.mockResolvedValueOnce(jsonResponse([check()]));
    await user.click(screen.getByRole("button", { name: "Retry" }));

    expect(await screen.findAllByText("124 ms")).toHaveLength(1);
    expect(screen.getByRole("heading", { name: "Public API" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Sign in" })).not.toBeInTheDocument();
  });

  it("shows a generic not-found message without exposing API details", async () => {
    const user = userEvent.setup();
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse([service]));
    mockFetch.mockResolvedValueOnce(jsonResponse([]));
    mockFetch.mockResolvedValueOnce(jsonResponse({ detail: "internal ownership detail" }, 404));
    renderApp();
    await user.type(screen.getByLabelText("Email"), account.email);
    await user.type(screen.getByLabelText("Password"), "correct horse battery staple");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    await user.click(await screen.findByRole("link", { name: service.name }));
    await user.click(screen.getByRole("link", { name: "Checks" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("could not be found or is no longer available");
    expect(document.body).not.toHaveTextContent("internal ownership detail");
  });

  it("keeps persistence failures separate from endpoint check outcomes", async () => {
    const user = await openChecksPage();
    mockFetch.mockResolvedValueOnce(jsonResponse({ detail: "private database detail" }, 500));

    await user.click(getRunCheckButton());

    expect(await screen.findByRole("alert")).toHaveTextContent("The check could not be recorded");
    expect(document.body).not.toHaveTextContent("private database detail");
    expect(screen.getByRole("heading", { name: "Check history" })).toBeInTheDocument();
    expect(screen.queryByText("The check was recorded, but the endpoint was unavailable.")).not.toBeInTheDocument();
  });

  it("invalidates authentication only when check history returns HTTP 401", async () => {
    const user = userEvent.setup();
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse([service]));
    mockFetch.mockResolvedValueOnce(jsonResponse([]));
    mockFetch.mockResolvedValueOnce(jsonResponse({ detail: "unauthorized" }, 401));
    renderApp();
    await user.type(screen.getByLabelText("Email"), account.email);
    await user.type(screen.getByLabelText("Password"), "correct horse battery staple");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    await user.click(await screen.findByRole("link", { name: service.name }));
    await user.click(screen.getByRole("link", { name: "Checks" }));

    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
  });
});
