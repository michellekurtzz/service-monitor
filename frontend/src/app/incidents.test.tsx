import { render, screen, waitFor, within } from "@testing-library/react";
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

type IncidentFixture = {
  id: number;
  service_id: number;
  title: string;
  description: string | null;
  status: "open" | "resolved";
  opened_at: string;
  resolved_at: string | null;
};

function incident(overrides: Partial<IncidentFixture> = {}): IncidentFixture {
  return {
    id: 41,
    service_id: 7,
    title: "Service unavailable",
    description: "Opened after an unavailable service check.",
    status: "open",
    opened_at: "2026-12-16T15:30:00Z",
    resolved_at: null,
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

async function openIncidentsPage(options: {
  history?: unknown;
  historyResponse?: Response;
} = {}) {
  const user = userEvent.setup();
  mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
  mockFetch.mockResolvedValueOnce(jsonResponse([service]));
  mockFetch.mockResolvedValueOnce(jsonResponse([]));
  mockFetch.mockResolvedValueOnce(
    options.historyResponse ?? jsonResponse(options.history ?? []),
  );
  renderApp();
  await user.type(screen.getByLabelText("Email"), account.email);
  await user.type(screen.getByLabelText("Password"), "correct horse battery staple");
  await user.click(screen.getByRole("button", { name: "Sign in" }));
  await user.click(await screen.findByRole("link", { name: service.name }));
  await user.click(screen.getByRole("link", { name: "Incidents" }));
  const history = await screen.findByRole("region", { name: "Incident history" });
  await waitFor(() => expect(history).toHaveAttribute("aria-busy", "false"));
  return user;
}

beforeEach(() => {
  window.localStorage.clear();
  window.sessionStorage.clear();
  mockFetch.mockReset();
  vi.stubGlobal("fetch", mockFetch);
});

afterEach(() => vi.unstubAllGlobals());

describe("incident history", () => {
  it("loads the selected service incidents with the authenticated client and API defaults", async () => {
    await openIncidentsPage({ history: [incident()] });

    expect(screen.getByRole("heading", { name: "Incident history" })).toBeInTheDocument();
    expect(mockFetch).toHaveBeenLastCalledWith(
      "/services/7/incidents?limit=50&offset=0",
      expect.objectContaining({
        method: "GET",
        headers: expect.objectContaining({ Authorization: "Bearer mock-service-token" }),
      }),
    );
  });

  it("displays Open and Resolved status with only the timestamps the API provides", async () => {
    const openIncident = incident({ id: 41, title: "Current outage" });
    const resolvedIncident = incident({
      id: 42,
      title: "Recovered service",
      description: null,
      status: "resolved",
      opened_at: "2026-12-16T14:00:00Z",
      resolved_at: "2026-12-16T14:08:00Z",
    });
    await openIncidentsPage({ history: [resolvedIncident, openIncident] });

    const records = screen.getAllByRole("article");
    expect(within(records[0]).getByText("Incident #42")).toBeInTheDocument();
    expect(within(records[0]).getByText("Resolved", { selector: ".incident-status" })).toBeInTheDocument();
    expect(within(records[0]).getByText("Opened")).toBeInTheDocument();
    expect(within(records[0]).getByText("Resolved", { selector: "dt" })).toBeInTheDocument();
    expect(Array.from(records[0].querySelectorAll("time"), (time) => time.getAttribute("datetime"))).toEqual([
      resolvedIncident.opened_at,
      resolvedIncident.resolved_at,
    ]);
    expect(within(records[1]).getByText("Open")).toBeInTheDocument();
    expect(within(records[1]).getByText("Opened")).toBeInTheDocument();
    expect(within(records[1]).queryByText("Resolved", { selector: "dt" })).not.toBeInTheDocument();
    expect(within(records[1]).queryByText(/2026-12-16T/)).not.toBeInTheDocument();
  });

  it("filters Open and Resolved on the server without leaving previous records visible", async () => {
    const openIncident = incident({ id: 51, title: "Current outage" });
    const resolvedIncident = incident({
      id: 52,
      title: "Past outage",
      status: "resolved",
      resolved_at: "2026-12-16T16:00:00Z",
    });
    const user = await openIncidentsPage({ history: [openIncident, resolvedIncident] });
    const filter = screen.getByRole("combobox", { name: "Filter incidents by status" });

    mockFetch.mockResolvedValueOnce(jsonResponse([openIncident]));
    await user.selectOptions(filter, "open");
    expect(await screen.findByText("Current outage")).toBeInTheDocument();
    expect(screen.queryByText("Past outage")).not.toBeInTheDocument();
    expect(mockFetch).toHaveBeenLastCalledWith("/services/7/incidents?limit=50&offset=0&status=open", expect.objectContaining({ method: "GET" }));

    let finishResolvedRequest!: (response: Response) => void;
    mockFetch.mockImplementationOnce(() => new Promise((resolve) => { finishResolvedRequest = resolve; }));
    await user.selectOptions(filter, "resolved");
    expect(screen.getByRole("region", { name: "Incident history" })).toHaveAttribute("aria-busy", "true");
    expect(screen.getByText("Refreshing incident history...")).toHaveAttribute("role", "status");
    expect(screen.queryByText("Current outage")).not.toBeInTheDocument();
    expect(filter).toBeDisabled();

    finishResolvedRequest(jsonResponse([resolvedIncident]));
    expect(await screen.findByText("Past outage")).toBeInTheDocument();
    expect(screen.queryByText("Current outage")).not.toBeInTheDocument();
    expect(mockFetch).toHaveBeenLastCalledWith("/services/7/incidents?limit=50&offset=0&status=resolved", expect.objectContaining({ method: "GET" }));
  });

  it("shows an appropriate empty state for a selected status", async () => {
    const user = await openIncidentsPage();
    expect(screen.getByText("No incidents recorded yet")).toBeInTheDocument();
    mockFetch.mockResolvedValueOnce(jsonResponse([]));

    await user.selectOptions(screen.getByRole("combobox", { name: "Filter incidents by status" }), "open");

    expect(await screen.findByText("No open incidents")).toBeInTheDocument();
    expect(screen.getByText("No open incidents have been recorded for this service.")).toBeInTheDocument();
  });

  it("paginates without duplicating records and retains the selected status", async () => {
    const firstPage = Array.from({ length: 50 }, (_, index) => incident({
      id: index + 100,
      title: `Resolved incident ${index + 1}`,
      status: "resolved",
      resolved_at: "2026-12-16T16:00:00Z",
    }));
    const user = await openIncidentsPage({ history: firstPage });
    mockFetch.mockResolvedValueOnce(jsonResponse(firstPage));
    await user.selectOptions(screen.getByRole("combobox", { name: "Filter incidents by status" }), "resolved");
    expect(await screen.findByText("Showing incidents 1–50")).toBeInTheDocument();

    const secondPageIncident = incident({
      id: 150,
      title: "Resolved incident 51",
      status: "resolved",
      resolved_at: "2026-12-16T16:00:00Z",
    });
    mockFetch.mockResolvedValueOnce(jsonResponse([secondPageIncident]));
    await user.click(screen.getByRole("button", { name: "Next incident history page" }));
    expect(await screen.findByText("Resolved incident 51")).toBeInTheDocument();
    expect(screen.queryByText("Resolved incident 1")).not.toBeInTheDocument();
    expect(screen.getByText("Showing incidents 51–51")).toBeInTheDocument();
    expect(mockFetch).toHaveBeenLastCalledWith("/services/7/incidents?limit=50&offset=50&status=resolved", expect.objectContaining({ method: "GET" }));

    mockFetch.mockResolvedValueOnce(jsonResponse([]));
    await user.selectOptions(screen.getByRole("combobox", { name: "Filter incidents by status" }), "open");
    expect(await screen.findByText("No open incidents")).toBeInTheDocument();
    expect(mockFetch).toHaveBeenLastCalledWith("/services/7/incidents?limit=50&offset=0&status=open", expect.objectContaining({ method: "GET" }));
  });

  it("handles an empty final page and allows returning to the previous page", async () => {
    const firstPage = Array.from({ length: 50 }, (_, index) => incident({ id: index + 200 }));
    const user = await openIncidentsPage({ history: firstPage });
    mockFetch.mockResolvedValueOnce(jsonResponse([]));
    await user.click(screen.getByRole("button", { name: "Next incident history page" }));

    expect(await screen.findByText("No additional incidents were returned for this page.")).toBeInTheDocument();
    mockFetch.mockResolvedValueOnce(jsonResponse([firstPage[0]]));
    await user.click(screen.getByRole("button", { name: "Previous incident history page" }));
    expect(await screen.findByText("Incident #200")).toBeInTheDocument();
    expect(mockFetch).toHaveBeenLastCalledWith("/services/7/incidents?limit=50&offset=0", expect.objectContaining({ method: "GET" }));
  });

  it("shows safe API errors and retries successfully", async () => {
    const user = await openIncidentsPage({
      historyResponse: jsonResponse({ detail: "private database failure" }, 500),
    });
    expect(screen.getByRole("alert")).toHaveTextContent("Incident history could not be loaded");
    expect(document.body).not.toHaveTextContent("private database failure");

    mockFetch.mockResolvedValueOnce(jsonResponse([incident()]));
    await user.click(screen.getByRole("button", { name: "Retry" }));

    expect(await screen.findByText("Incident #41")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("announces loading while incident history is pending", async () => {
    const user = userEvent.setup();
    let finishRequest!: (response: Response) => void;
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse([service]));
    mockFetch.mockResolvedValueOnce(jsonResponse([]));
    mockFetch.mockImplementationOnce(() => new Promise((resolve) => { finishRequest = resolve; }));
    renderApp();
    await user.type(screen.getByLabelText("Email"), account.email);
    await user.type(screen.getByLabelText("Password"), "correct horse battery staple");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    await user.click(await screen.findByRole("link", { name: service.name }));
    await user.click(screen.getByRole("link", { name: "Incidents" }));

    expect(screen.getByRole("region", { name: "Incident history" })).toHaveAttribute("aria-busy", "true");
    expect(screen.getByText("Loading incident history...")).toHaveAttribute("role", "status");
    finishRequest(jsonResponse([incident()]));
    expect(await screen.findByText("Incident #41")).toBeInTheDocument();
  });

  it("refreshes incident history after an available manual check resolves an incident", async () => {
    const openIncident = incident({ title: "Current outage" });
    const resolvedIncident = incident({
      title: "Current outage",
      status: "resolved",
      resolved_at: "2026-12-16T15:35:00Z",
    });
    const user = await openIncidentsPage({ history: [openIncident] });
    mockFetch.mockResolvedValueOnce(jsonResponse({
      id: 101,
      service_id: 7,
      is_available: true,
      status_code: 200,
      response_time_ms: 47,
      error_message: null,
      checked_at: "2026-12-16T15:35:00Z",
    }, 201));
    mockFetch.mockResolvedValueOnce(jsonResponse([resolvedIncident]));

    await user.click(screen.getByRole("button", { name: "Run check for Public API" }));

    expect(await screen.findByText("Manual check recorded.")).toHaveAttribute("role", "status");
    const record = screen.getByRole("article");
    expect(within(record).getByText("Resolved", { selector: ".incident-status" })).toBeInTheDocument();
    expect(within(record).getByText("Resolved", { selector: "dt" })).toBeInTheDocument();
    await waitFor(() => {
      expect(Array.from(record.querySelectorAll("time"), (time) => time.getAttribute("datetime"))).toEqual([
        resolvedIncident.opened_at,
        resolvedIncident.resolved_at,
      ]);
    });
    expect(mockFetch).toHaveBeenCalledWith("/services/7/checks", expect.objectContaining({
      method: "POST",
      headers: expect.objectContaining({ Authorization: "Bearer mock-service-token" }),
    }));
    expect(mockFetch).toHaveBeenLastCalledWith("/services/7/incidents?limit=50&offset=0", expect.objectContaining({ method: "GET" }));
  });

  it("refreshes incident history after an unavailable manual check opens an incident", async () => {
    const openedIncident = incident({ id: 44, title: "Service unavailable" });
    const user = await openIncidentsPage();
    mockFetch.mockResolvedValueOnce(jsonResponse({
      id: 102,
      service_id: 7,
      is_available: false,
      status_code: 503,
      response_time_ms: 500,
      error_message: "HTTP status 503",
      checked_at: openedIncident.opened_at,
    }, 201));
    mockFetch.mockResolvedValueOnce(jsonResponse([openedIncident]));

    await user.click(screen.getByRole("button", { name: "Run check for Public API" }));

    const record = await screen.findByRole("article");
    expect(within(record).getByText("Open")).toBeInTheDocument();
    expect(within(record).queryByText("Resolved", { selector: "dt" })).not.toBeInTheDocument();
    expect(mockFetch).toHaveBeenLastCalledWith("/services/7/incidents?limit=50&offset=0", expect.objectContaining({ method: "GET" }));
  });

  it("invalidates the session when incident history returns HTTP 401", async () => {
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
    await user.click(screen.getByRole("link", { name: "Incidents" }));

    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
  });
});
