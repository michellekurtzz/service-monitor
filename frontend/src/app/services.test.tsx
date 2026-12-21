import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { AuthProvider, useAuth } from "../hooks/AuthProvider";
import { ProtectedRoute } from "../components/auth/RouteGuards";
import { ServicesProvider, useServices } from "../hooks/ServicesProvider";
import LoginPage from "../pages/LoginPage";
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

type ServiceFixture = {
  id: number;
  name: string;
  url: string;
  description: string | null;
  is_active: boolean;
  created_at: string;
  updated_at: string;
};

function service(overrides: Partial<ServiceFixture> = {}): ServiceFixture {
  return {
    id: 1,
    name: "Public API",
    url: "https://api.example.test/health",
    description: "Public API endpoint",
    is_active: true,
    created_at: "2026-12-01T12:00:00Z",
    updated_at: "2026-12-02T12:00:00Z",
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

function CurrentPath() {
  const location = useLocation();
  return <output aria-label="Current path">{location.pathname}</output>;
}

function ServicesProviderHarness() {
  const { state, remove, refresh } = useServices();
  const { logout } = useAuth();
  return (
    <main>
      <p data-testid="provider-state">
        {state.status === "ready" ? `ready:${state.services.map((item) => item.name).join(",")}` : state.status}
      </p>
      <button type="button" onClick={refresh}>Provider refresh</button>
      <button type="button" onClick={() => { void remove(1); }}>Provider remove</button>
      <button type="button" onClick={logout}>Provider logout</button>
    </main>
  );
}

function renderApp(path = "/login") {
  return render(
    <ThemeProvider>
      <MemoryRouter initialEntries={[path]}>
        <AuthProvider>
          <App />
          <CurrentPath />
        </AuthProvider>
      </MemoryRouter>
    </ThemeProvider>,
  );
}

function renderProviderHarness() {
  return render(
    <ThemeProvider>
      <MemoryRouter initialEntries={["/login"]}>
        <AuthProvider>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route element={<ProtectedRoute />}>
              <Route element={<ServicesProvider />}>
                <Route path="/dashboard" element={<ServicesProviderHarness />} />
              </Route>
            </Route>
          </Routes>
        </AuthProvider>
      </MemoryRouter>
    </ThemeProvider>,
  );
}

async function signIn(user = userEvent.setup()) {
  await user.type(screen.getByLabelText("Email"), "ada@example.com");
  await user.type(screen.getByLabelText("Password"), "correct horse battery staple");
  await user.click(screen.getByRole("button", { name: "Sign in" }));
  await screen.findByRole("heading", { name: "Dashboard" });
  return user;
}

async function openEditForm(user: ReturnType<typeof userEvent.setup>) {
  await signIn(user);
  await screen.findByRole("link", { name: "Public API" });
  const row = screen.getByRole("link", { name: "Public API" }).closest("tr");
  await user.click(within(row as HTMLElement).getByRole("link", { name: "Edit" }));
  await screen.findByRole("heading", { name: "Edit service" });
}

beforeEach(() => {
  window.localStorage.clear();
  window.sessionStorage.clear();
  mockFetch.mockReset();
  vi.stubGlobal("fetch", mockFetch);
});

afterEach(() => vi.unstubAllGlobals());

describe("authenticated service inventory and creation", () => {
  it("shows a loading state while the inventory request is pending", async () => {
    let finishList!: (response: Response) => void;
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockImplementationOnce(() => new Promise((resolve) => { finishList = resolve; }));
    renderApp();
    await signIn();

    await waitFor(() => expect(mockFetch).toHaveBeenCalledTimes(2));
    expect(screen.getByText("Loading service configuration…")).toBeInTheDocument();
    finishList(jsonResponse([]));
    expect(await screen.findByText("No services registered yet")).toBeInTheDocument();
  });

  it("renders multiple services using fields returned by the API", async () => {
    const user = userEvent.setup();
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse([
      service(),
      service({ id: 2, name: "Internal Worker", url: "https://worker.example.test", description: null, is_active: false }),
    ]));
    renderApp();
    await signIn(user);

    expect(await screen.findByRole("link", { name: "Public API" })).toBeInTheDocument();
    expect(screen.getByText("https://api.example.test/health")).toBeInTheDocument();
    expect(screen.getByText("Public API endpoint")).toBeInTheDocument();
    expect(screen.getByText("Scheduled")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Internal Worker" })).toBeInTheDocument();
    expect(screen.getByText("Paused")).toBeInTheDocument();
    expect(document.querySelector('time[datetime="2026-12-02T12:00:00Z"]')).toBeInTheDocument();
    expect(document.body).not.toHaveTextContent("Operational");
    await user.click(screen.getByRole("link", { name: "Services" }));
    expect(await screen.findByRole("heading", { name: "Services" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Public API" })).toBeInTheDocument();
    expect(mockFetch).toHaveBeenCalledTimes(2);
  });

  it.each([
    { isActive: true, configuration: "Scheduled" },
    { isActive: false, configuration: "Paused" },
  ])("shows the selected service identity and $configuration configuration", async ({ isActive, configuration }) => {
    const user = userEvent.setup();
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse([service({ is_active: isActive })]));
    mockFetch.mockResolvedValueOnce(jsonResponse([]));
    renderApp();
    await signIn(user);
    await user.click(await screen.findByRole("link", { name: "Public API" }));

    expect(await screen.findByRole("heading", { name: "Public API" })).toBeInTheDocument();
    expect(screen.getByText("https://api.example.test/health")).toBeInTheDocument();
    expect(screen.getByText("Monitoring configuration")).toBeInTheDocument();
    expect(screen.getByText(configuration)).toBeInTheDocument();
    expect(screen.getByText("This setting does not indicate endpoint availability.")).toBeInTheDocument();
  });

  it("shows a genuine empty inventory and an add action", async () => {
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse([]));
    renderApp();
    await signIn();

    expect(await screen.findByText("No services registered yet")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Add a service" })).toHaveAttribute("href", "/services/new");
  });

  it("distinguishes API failure from an empty inventory without exposing backend detail", async () => {
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse({ detail: "private database detail" }, 500));
    renderApp();
    await signIn();

    expect(await screen.findByRole("alert")).toHaveTextContent("Services could not be loaded");
    expect(screen.getByText("Inventory unavailable")).toBeInTheDocument();
    expect(screen.getByText("The service inventory could not be loaded. This does not report whether monitored endpoints are available.")).toBeInTheDocument();
    expect(screen.queryByText("No services registered yet")).not.toBeInTheDocument();
    expect(document.body).not.toHaveTextContent("private database detail");
  });

  it("retries a failed inventory request", async () => {
    const user = userEvent.setup();
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse({ detail: "unavailable" }, 503));
    mockFetch.mockResolvedValueOnce(jsonResponse([service()]));
    renderApp();
    await signIn(user);
    await screen.findByRole("alert");
    await user.click(screen.getByRole("button", { name: "Retry" }));

    expect(await screen.findByRole("link", { name: "Public API" })).toBeInTheDocument();
    expect(mockFetch).toHaveBeenCalledTimes(3);
  });

  it("manually refreshes services and shares the updated inventory across pages", async () => {
    const user = userEvent.setup();
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse([service()]));
    mockFetch.mockResolvedValueOnce(jsonResponse([service({ name: "Updated API", updated_at: "2026-12-03T12:00:00Z" })]));
    renderApp();
    await signIn(user);
    expect(await screen.findByRole("link", { name: "Public API" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Refresh" }));

    expect(await screen.findByRole("link", { name: "Updated API" })).toBeInTheDocument();
    expect(mockFetch).toHaveBeenCalledTimes(3);
    await user.click(screen.getByRole("link", { name: "Services" }));
    expect(await screen.findByRole("link", { name: "Updated API" })).toBeInTheDocument();
    expect(mockFetch).toHaveBeenCalledTimes(3);
  });

  it("keeps the page and authentication session when a manual refresh has a network error", async () => {
    const user = userEvent.setup();
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse([service()]));
    mockFetch.mockRejectedValueOnce(new TypeError("private network detail"));
    renderApp();
    await signIn(user);
    expect(await screen.findByRole("link", { name: "Public API" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Refresh" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Service data could not be reached");
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign out" })).toBeInTheDocument();
    expect(screen.getByLabelText("Current path")).toHaveTextContent("/dashboard");
    expect(screen.queryByText("No services registered yet")).not.toBeInTheDocument();
    expect(document.body).not.toHaveTextContent("private network detail");
  });

  it("retries a failed manual refresh after recovery and updates both pages", async () => {
    const user = userEvent.setup();
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse([service()]));
    mockFetch.mockResolvedValueOnce(jsonResponse({ detail: "private service detail" }, 503));
    mockFetch.mockResolvedValueOnce(jsonResponse([service({ name: "Recovered API", is_active: false })]));
    renderApp();
    await signIn(user);
    expect(await screen.findByRole("link", { name: "Public API" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Refresh" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("service API is temporarily unavailable");
    await user.click(screen.getByRole("button", { name: "Retry" }));

    expect(await screen.findByRole("link", { name: "Recovered API" })).toBeInTheDocument();
    expect(screen.getByLabelText("Service configuration counts")).toHaveTextContent(/0 active\s*·\s*1 paused/);
    await user.click(screen.getByRole("link", { name: "Services" }));
    expect(await screen.findByRole("link", { name: "Recovered API" })).toBeInTheDocument();
    expect(mockFetch).toHaveBeenCalledTimes(4);
    expect(document.body).not.toHaveTextContent("private service detail");
  });

  it("prevents duplicate requests during a manual refresh", async () => {
    const user = userEvent.setup();
    let finishRefresh!: (response: Response) => void;
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse([service()]));
    mockFetch.mockImplementationOnce(() => new Promise((resolve) => { finishRefresh = resolve; }));
    renderApp();
    await signIn(user);
    expect(await screen.findByRole("link", { name: "Public API" })).toBeInTheDocument();
    const refreshButton = screen.getByRole("button", { name: "Refresh" });
    fireEvent.click(refreshButton);

    const refreshingButton = screen.getByRole("button", { name: "Refreshing…" });
    expect(refreshingButton).toBeDisabled();
    expect(screen.getByText("Loading services…")).toBeInTheDocument();
    fireEvent.click(refreshingButton);
    expect(mockFetch).toHaveBeenCalledTimes(3);

    finishRefresh(jsonResponse([service({ name: "Latest API" })]));
    expect(await screen.findByRole("link", { name: "Latest API" })).toBeInTheDocument();
  });

  it("creates a service and displays the persisted response in the shared inventory", async () => {
    const user = userEvent.setup();
    const created = service({ id: 9, name: "Payments API", url: "https://pay.example.test", description: "Payments", is_active: true });
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse([service()]));
    mockFetch.mockResolvedValueOnce(jsonResponse(created, 201));
    renderApp();
    await signIn(user);
    await screen.findByRole("link", { name: "Public API" });
    await user.click(screen.getByRole("link", { name: "View services" }));
    await user.click(screen.getByRole("link", { name: "Add service" }));
    await user.type(screen.getByLabelText("Name"), " Payments API ");
    await user.type(screen.getByLabelText("Endpoint URL"), "https://pay.example.test");
    await user.type(screen.getByLabelText(/Description/), " Payments ");
    await user.click(screen.getByRole("button", { name: "Save service" }));

    expect(await screen.findByRole("link", { name: "Payments API" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Public API" })).toBeInTheDocument();
    expect(screen.getByLabelText("Current path")).toHaveTextContent("/services");
    expect(mockFetch).toHaveBeenLastCalledWith("/services", expect.objectContaining({
      method: "POST",
      body: JSON.stringify({ name: "Payments API", url: "https://pay.example.test", description: "Payments", is_active: true }),
    }));
    expect(JSON.parse(String(mockFetch.mock.calls[2][1]?.body))).not.toHaveProperty("user_id");
  });

  it("submits a description exactly at the 1000 character limit", async () => {
    const user = userEvent.setup();
    const description = "x".repeat(1000);
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse([]));
    mockFetch.mockResolvedValueOnce(jsonResponse(service({ description }), 201));
    renderApp();
    await signIn(user);
    await screen.findByText("No services registered yet");
    await user.click(screen.getByRole("link", { name: "Add a service" }));
    await user.type(screen.getByLabelText("Name"), "Bounded description");
    await user.type(screen.getByLabelText("Endpoint URL"), "https://bounded.example.test");
    fireEvent.change(screen.getByLabelText(/Description/), { target: { value: description } });

    expect(screen.getByText("Maximum 1000 characters. 1000/1000")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save service" }));

    expect(await screen.findByRole("link", { name: "Public API" })).toBeInTheDocument();
    expect(mockFetch.mock.calls[2][1]).toEqual(expect.objectContaining({
      body: JSON.stringify({
        name: "Bounded description",
        url: "https://bounded.example.test",
        description,
        is_active: true,
      }),
    }));
  });

  it("rejects an over-limit create description without truncating or sending it", async () => {
    const user = userEvent.setup();
    const description = "x".repeat(1001);
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse([]));
    renderApp();
    await signIn(user);
    await screen.findByText("No services registered yet");
    await user.click(screen.getByRole("link", { name: "Add a service" }));
    await user.type(screen.getByLabelText("Name"), "Too much description");
    await user.type(screen.getByLabelText("Endpoint URL"), "https://bounded.example.test");
    const descriptionField = screen.getByLabelText(/Description/);
    fireEvent.change(descriptionField, { target: { value: description } });

    expect(descriptionField).toHaveValue(description);
    expect(screen.getByText(/Description exceeds the 1000 character limit/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save service" }));

    expect(screen.getByText("Description must be 1000 characters or fewer.")).toBeInTheDocument();
    expect(mockFetch).toHaveBeenCalledTimes(2);
  });

  it("reconciles the initial inventory with a service created while loading", async () => {
    const user = userEvent.setup();
    let finishList!: (response: Response) => void;
    const created = service({ id: 12, name: "Recently created" });
    const existingServices = [
      service(),
      service({ id: 2, name: "Internal Worker", url: "https://worker.example.test" }),
    ];
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockImplementationOnce(() => new Promise((resolve) => { finishList = resolve; }));
    mockFetch.mockResolvedValueOnce(jsonResponse(created, 201));
    renderApp();
    await signIn(user);
    await user.click(screen.getByRole("link", { name: "View services" }));
    await user.click(screen.getByRole("link", { name: "Add service" }));
    await user.type(screen.getByLabelText("Name"), "Recently created");
    await user.type(screen.getByLabelText("Endpoint URL"), "https://api.example.test/health");
    await user.click(screen.getByRole("button", { name: "Save service" }));
    expect(screen.getByLabelText("Current path")).toHaveTextContent("/services/new");
    expect(screen.getByRole("button", { name: /Saving/ })).toBeDisabled();

    await act(async () => {
      finishList(jsonResponse(existingServices));
      await Promise.resolve();
    });
    expect(await screen.findByRole("link", { name: "Recently created" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Public API" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Internal Worker" })).toBeInTheDocument();
    expect(screen.getByLabelText("Current path")).toHaveTextContent("/services");
  });

  it("does not duplicate a service returned by both the initial inventory and create", async () => {
    const user = userEvent.setup();
    let finishList!: (response: Response) => void;
    const overlappingService = service({ id: 12, name: "Shared service" });
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockImplementationOnce(() => new Promise((resolve) => { finishList = resolve; }));
    mockFetch.mockResolvedValueOnce(jsonResponse(overlappingService, 201));
    renderApp();
    await signIn(user);
    await user.click(screen.getByRole("link", { name: "View services" }));
    await user.click(screen.getByRole("link", { name: "Add service" }));
    await user.type(screen.getByLabelText("Name"), "Shared service");
    await user.type(screen.getByLabelText("Endpoint URL"), "https://shared.example.test");
    await user.click(screen.getByRole("button", { name: "Save service" }));

    await act(async () => {
      finishList(jsonResponse([
        service(),
        overlappingService,
      ]));
      await Promise.resolve();
    });

    expect(await screen.findByRole("link", { name: "Public API" })).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Shared service" })).toHaveLength(1);
  });

  it("keeps other services when an existing service is edited", async () => {
    const user = userEvent.setup();
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse([
      service(),
      service({ id: 2, name: "Internal Worker", url: "https://worker.example.test" }),
    ]));
    mockFetch.mockResolvedValueOnce(jsonResponse(service({ name: "Renamed API" })));
    renderApp();
    await openEditForm(user);
    await user.clear(screen.getByLabelText("Name"));
    await user.type(screen.getByLabelText("Name"), "Renamed API");
    await user.click(screen.getByRole("button", { name: "Save changes" }));

    expect(await screen.findByRole("link", { name: "Renamed API" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Internal Worker" })).toBeInTheDocument();
  });

  it("opens the edit form with the selected service fields prefilled", async () => {
    const user = userEvent.setup();
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse([service()]));
    renderApp();
    await openEditForm(user);

    expect(screen.getByLabelText("Name")).toHaveValue("Public API");
    expect(screen.getByLabelText("Endpoint URL")).toHaveValue("https://api.example.test/health");
    expect(screen.getByLabelText(/Description/)).toHaveValue("Public API endpoint");
    expect(screen.getByLabelText(/Include in scheduled monitoring/)).toBeChecked();
    expect(screen.getByLabelText("Current path")).toHaveTextContent("/services/1/edit");
  });

  it("patches only changed fields and sends the authenticated request", async () => {
    const user = userEvent.setup();
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse([service()]));
    mockFetch.mockResolvedValueOnce(jsonResponse(service({ name: "Renamed API" })));
    renderApp();
    await openEditForm(user);
    await user.clear(screen.getByLabelText("Name"));
    await user.type(screen.getByLabelText("Name"), "Renamed API");
    await user.click(screen.getByRole("button", { name: "Save changes" }));

    expect(await screen.findByRole("link", { name: "Renamed API" })).toBeInTheDocument();
    expect(screen.getByLabelText("Current path")).toHaveTextContent("/services");
    expect(mockFetch.mock.calls[2][0]).toBe("/services/1");
    expect(mockFetch.mock.calls[2][1]).toEqual(expect.objectContaining({
      method: "PATCH",
      headers: expect.objectContaining({ Authorization: "Bearer mock-service-token" }),
      body: JSON.stringify({ name: "Renamed API" }),
    }));
    expect(JSON.parse(String(mockFetch.mock.calls[2][1]?.body))).not.toHaveProperty("user_id");
  });

  it("clears an optional description by patching null", async () => {
    const user = userEvent.setup();
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse([service()]));
    mockFetch.mockResolvedValueOnce(jsonResponse(service({ description: null })));
    renderApp();
    await openEditForm(user);
    await user.clear(screen.getByLabelText(/Description/));
    await user.click(screen.getByRole("button", { name: "Save changes" }));

    expect(await screen.findByRole("link", { name: "Public API" })).toBeInTheDocument();
    expect(mockFetch.mock.calls[2][1]).toEqual(expect.objectContaining({
      method: "PATCH",
      body: JSON.stringify({ description: null }),
    }));
    expect(screen.queryByText("Public API endpoint")).not.toBeInTheDocument();
  });

  it("rejects an over-limit edit description without truncating or sending it", async () => {
    const user = userEvent.setup();
    const description = "x".repeat(1001);
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse([service()]));
    renderApp();
    await openEditForm(user);
    const descriptionField = screen.getByLabelText(/Description/);
    fireEvent.change(descriptionField, { target: { value: description } });

    expect(descriptionField).toHaveValue(description);
    expect(screen.getByText(/Description exceeds the 1000 character limit/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save changes" }));

    expect(screen.getByText("Description must be 1000 characters or fewer.")).toBeInTheDocument();
    expect(mockFetch).toHaveBeenCalledTimes(2);
  });

  it("updates active configuration without sending unchanged fields", async () => {
    const user = userEvent.setup();
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse([service()]));
    mockFetch.mockResolvedValueOnce(jsonResponse(service({ is_active: false })));
    renderApp();
    await openEditForm(user);
    await user.click(screen.getByLabelText(/Include in scheduled monitoring/));
    await user.click(screen.getByRole("button", { name: "Save changes" }));

    expect(await screen.findByText("Paused")).toBeInTheDocument();
    await user.click(screen.getByRole("link", { name: "Dashboard" }));
    expect(screen.getByLabelText("Service configuration counts")).toHaveTextContent(/0 active\s*·\s*1 paused/);
    expect(mockFetch.mock.calls[2][1]).toEqual(expect.objectContaining({
      method: "PATCH",
      body: JSON.stringify({ is_active: false }),
    }));
  });

  it("shows safe backend validation feedback and preserves edited values", async () => {
    const user = userEvent.setup();
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse([service()]));
    mockFetch.mockResolvedValueOnce(jsonResponse({
      detail: [{ loc: ["body", "name"], msg: "invalid value private-edit-sentinel", type: "value_error" }],
    }, 422));
    renderApp();
    await openEditForm(user);
    await user.clear(screen.getByLabelText("Name"));
    await user.type(screen.getByLabelText("Name"), "Updated name");
    await user.click(screen.getByRole("button", { name: "Save changes" }));

    expect(await screen.findByText("Please check this value.")).toBeInTheDocument();
    expect(screen.getByLabelText("Name")).toHaveValue("Updated name");
    expect(document.body).not.toHaveTextContent("private-edit-sentinel");
  });

  it("handles an update 404 without exposing ownership details", async () => {
    const user = userEvent.setup();
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse([service()]));
    mockFetch.mockResolvedValueOnce(jsonResponse({ detail: "foreign owner record" }, 404));
    renderApp();
    await openEditForm(user);
    await user.clear(screen.getByLabelText("Name"));
    await user.type(screen.getByLabelText("Name"), "Updated name");
    await user.click(screen.getByRole("button", { name: "Save changes" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("This service could not be found or is no longer available.");
    expect(screen.getByLabelText("Name")).toHaveValue("Updated name");
    expect(document.body).not.toHaveTextContent("foreign owner record");
  });

  it("prevents duplicate update requests while saving", async () => {
    const user = userEvent.setup();
    let finishUpdate!: (response: Response) => void;
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse([service()]));
    mockFetch.mockImplementationOnce(() => new Promise((resolve) => { finishUpdate = resolve; }));
    renderApp();
    await openEditForm(user);
    await user.clear(screen.getByLabelText("Name"));
    await user.type(screen.getByLabelText("Name"), "Updated name");
    const form = screen.getByRole("form", { name: "Edit service" });
    fireEvent.submit(form);
    fireEvent.submit(form);

    expect(mockFetch).toHaveBeenCalledTimes(3);
    expect(screen.getByRole("button", { name: "Saving…" })).toBeDisabled();
    finishUpdate(jsonResponse(service({ name: "Updated name" })));
    expect(await screen.findByRole("link", { name: "Updated name" })).toBeInTheDocument();
  });

  it("opens a named permanent deletion confirmation and returns focus on cancel", async () => {
    const user = userEvent.setup();
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse([service()]));
    renderApp();
    await signIn(user);
    const row = screen.getByRole("link", { name: "Public API" }).closest("tr");
    const deleteButton = within(row as HTMLElement).getByRole("button", { name: "Delete" });
    await user.click(deleteButton);

    expect(screen.getByRole("alertdialog", { name: "Delete Public API?" })).toBeInTheDocument();
    expect(screen.getByText("This permanently deletes the service and cannot be undone.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Cancel" })).toHaveFocus();
    await user.keyboard("{Shift>}{Tab}{/Shift}");
    expect(screen.getByRole("button", { name: "Delete service" })).toHaveFocus();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(deleteButton).toHaveFocus();
    await user.click(deleteButton);
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(deleteButton).toHaveFocus();
    expect(mockFetch).toHaveBeenCalledTimes(2);
  });

  it("deletes only after confirmation, accepts 204, and updates inventory counts", async () => {
    const user = userEvent.setup();
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse([
      service(),
      service({ id: 2, name: "Paused Worker", is_active: false }),
    ]));
    mockFetch.mockResolvedValueOnce(new Response(null, { status: 204 }));
    renderApp();
    await signIn(user);
    await user.click(screen.getByRole("link", { name: "Services" }));
    const row = screen.getByRole("link", { name: "Public API" }).closest("tr");
    await user.click(within(row as HTMLElement).getByRole("button", { name: "Delete" }));
    await user.click(screen.getByRole("button", { name: "Delete service" }));

    expect(await screen.findByRole("link", { name: "Paused Worker" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Public API" })).not.toBeInTheDocument();
    expect(mockFetch.mock.calls[2][0]).toBe("/services/1");
    expect(mockFetch.mock.calls[2][1]).toEqual(expect.objectContaining({
      method: "DELETE",
      headers: expect.objectContaining({ Authorization: "Bearer mock-service-token" }),
    }));
    expect(mockFetch.mock.calls[2][1]).not.toHaveProperty("body");
    await user.click(screen.getByRole("link", { name: "Dashboard" }));
    expect(screen.getByLabelText("Service configuration counts")).toHaveTextContent(/1 configured\s*·\s*0 active\s*·\s*1 paused/);
    expect(mockFetch).toHaveBeenCalledTimes(3);
  });

  it("keeps a service after deletion fails and preserves the session on network errors", async () => {
    const user = userEvent.setup();
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse([service()]));
    mockFetch.mockRejectedValueOnce(new TypeError("private delete network detail"));
    renderApp();
    await signIn(user);
    await screen.findByRole("link", { name: "Public API" });
    const row = screen.getByRole("link", { name: "Public API" }).closest("tr");
    await user.click(within(row as HTMLElement).getByRole("button", { name: "Delete" }));
    await user.click(screen.getByRole("button", { name: "Delete service" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Service data could not be reached");
    expect(screen.getByRole("link", { name: "Public API" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign out" })).toBeInTheDocument();
    expect(screen.getByRole("alertdialog")).toBeInTheDocument();
    expect(document.body).not.toHaveTextContent("private delete network detail");
  });

  it("handles a delete 404 without exposing ownership information or removing the row", async () => {
    const user = userEvent.setup();
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse([service()]));
    mockFetch.mockResolvedValueOnce(jsonResponse({ detail: "belongs to another owner" }, 404));
    renderApp();
    await signIn(user);
    await screen.findByRole("link", { name: "Public API" });
    const row = screen.getByRole("link", { name: "Public API" }).closest("tr");
    await user.click(within(row as HTMLElement).getByRole("button", { name: "Delete" }));
    await user.click(screen.getByRole("button", { name: "Delete service" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("This service could not be found or is no longer available.");
    expect(screen.getByRole("link", { name: "Public API" })).toBeInTheDocument();
    expect(document.body).not.toHaveTextContent("belongs to another owner");
  });

  it("prevents duplicate deletion requests while the confirmation is pending", async () => {
    const user = userEvent.setup();
    let finishDelete!: (response: Response) => void;
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse([service()]));
    mockFetch.mockImplementationOnce(() => new Promise((resolve) => { finishDelete = resolve; }));
    renderApp();
    await signIn(user);
    await screen.findByRole("link", { name: "Public API" });
    const row = screen.getByRole("link", { name: "Public API" }).closest("tr");
    await user.click(within(row as HTMLElement).getByRole("button", { name: "Delete" }));
    const confirmButton = screen.getByRole("button", { name: "Delete service" });
    fireEvent.click(confirmButton);

    const pendingButton = screen.getByRole("button", { name: "Deleting…" });
    expect(pendingButton).toBeDisabled();
    fireEvent.click(pendingButton);
    expect(mockFetch).toHaveBeenCalledTimes(3);
    finishDelete(new Response(null, { status: 204 }));
    expect(await screen.findByText("No services registered yet")).toBeInTheDocument();
  });

  it("does not restore stale services after a pending list request and successful deletion", async () => {
    let finishRefresh!: (response: Response) => void;
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse([service()]));
    mockFetch.mockImplementationOnce(() => new Promise((resolve) => { finishRefresh = resolve; }));
    mockFetch.mockResolvedValueOnce(new Response(null, { status: 204 }));
    renderProviderHarness();
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Email"), "ada@example.com");
    await user.type(screen.getByLabelText("Password"), "correct horse battery staple");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("ready:Public API")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Provider refresh" }));
    expect(screen.getByTestId("provider-state")).toHaveTextContent("loading");
    await user.click(screen.getByRole("button", { name: "Provider remove" }));
    expect(await screen.findByText("ready:")).toBeInTheDocument();
    await act(async () => {
      finishRefresh(jsonResponse([service()]));
      await Promise.resolve();
    });
    expect(screen.getByTestId("provider-state")).toHaveTextContent("ready:");
    expect(screen.queryByText("ready:Public API")).not.toBeInTheDocument();
    expect(mockFetch).toHaveBeenCalledTimes(4);
  });

  it("sends the current in-memory bearer token with service requests", async () => {
    const user = userEvent.setup();
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse([]));
    mockFetch.mockResolvedValueOnce(jsonResponse(service({ id: 3, name: "Worker" }), 201));
    renderApp();
    await signIn(user);
    await screen.findByText("No services registered yet");

    expect(mockFetch.mock.calls[1][1]?.headers).toEqual(expect.objectContaining({ Authorization: "Bearer mock-service-token" }));
    await user.click(screen.getByRole("link", { name: "Add a service" }));
    await user.type(screen.getByLabelText("Name"), "Worker");
    await user.type(screen.getByLabelText("Endpoint URL"), "https://worker.example.test");
    await user.click(screen.getByRole("button", { name: "Save service" }));
    await screen.findByRole("link", { name: "Worker" });
    expect(mockFetch.mock.calls[2][1]?.headers).toEqual(expect.objectContaining({ Authorization: "Bearer mock-service-token" }));
  });

  it("maps backend validation errors safely and preserves entered values", async () => {
    const user = userEvent.setup();
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse([]));
    mockFetch.mockResolvedValueOnce(jsonResponse({
      detail: [{ loc: ["body", "url"], msg: "invalid value secret-sentinel", type: "value_error" }],
    }, 422));
    renderApp();
    await signIn(user);
    await screen.findByText("No services registered yet");
    await user.click(screen.getByRole("link", { name: "Add a service" }));
    await user.type(screen.getByLabelText("Name"), "Private endpoint");
    await user.type(screen.getByLabelText("Endpoint URL"), "https://private.example.test");
    await user.click(screen.getByRole("button", { name: "Save service" }));

    expect(await screen.findByText("Please check this value.")).toBeInTheDocument();
    expect(screen.getByLabelText("Name")).toHaveValue("Private endpoint");
    expect(screen.getByLabelText("Endpoint URL")).toHaveValue("https://private.example.test");
    expect(document.body).not.toHaveTextContent("secret-sentinel");
  });

  it("prevents duplicate submissions while service creation is pending", async () => {
    const user = userEvent.setup();
    let finishCreate!: (response: Response) => void;
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse([]));
    mockFetch.mockImplementationOnce(() => new Promise((resolve) => { finishCreate = resolve; }));
    renderApp();
    await signIn(user);
    await screen.findByText("No services registered yet");
    await user.click(screen.getByRole("link", { name: "Add a service" }));
    await user.type(screen.getByLabelText("Name"), "Worker");
    await user.type(screen.getByLabelText("Endpoint URL"), "https://worker.example.test");
    const form = screen.getByRole("form", { name: "Add a service" });
    fireEvent.submit(form);
    fireEvent.submit(form);

    expect(mockFetch).toHaveBeenCalledTimes(3);
    expect(screen.getByRole("button", { name: "Saving…" })).toBeDisabled();
    finishCreate(jsonResponse(service({ id: 8, name: "Worker" }), 201));
    expect(await screen.findByRole("link", { name: "Worker" })).toBeInTheDocument();
  });

  it("logs out and redirects to sign-in after a service request returns 401", async () => {
    let expireSession!: (response: Response) => void;
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockImplementationOnce(() => new Promise((resolve) => { expireSession = resolve; }));
    renderApp();
    await signIn();
    expireSession(jsonResponse({ detail: "unauthorized" }, 401));

    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
    expect(screen.getByLabelText("Current path")).toHaveTextContent("/login");
    expect(document.body).not.toHaveTextContent("mock-service-token");
  });

  it("counts only actual active configuration and does not claim service health", async () => {
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse([
      service({ id: 1, is_active: true }),
      service({ id: 2, name: "Paused one", is_active: false }),
      service({ id: 3, name: "Paused two", is_active: false }),
    ]));
    renderApp();
    await signIn();

    const counts = await screen.findByLabelText("Service configuration counts");
    expect(counts).toHaveTextContent(/3 configured\s*·\s*1 active\s*·\s*2 paused/);
    expect(screen.getByText(/configuration only, not endpoint health/i)).toBeInTheDocument();
    expect(document.body).not.toHaveTextContent("healthy");
    expect(document.body).not.toHaveTextContent("uptime percentage");
  });

  it("validates the HTTP URL scheme before sending a create request", async () => {
    const user = userEvent.setup();
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse([]));
    renderApp();
    await signIn(user);
    await screen.findByText("No services registered yet");
    await user.click(screen.getByRole("link", { name: "Add a service" }));
    await user.type(screen.getByLabelText("Name"), "Example");
    await user.type(screen.getByLabelText("Endpoint URL"), "ftp://example.test");
    await user.click(screen.getByRole("button", { name: "Save service" }));

    expect(screen.getByText("Use an HTTP or HTTPS URL.")).toBeInTheDocument();
    expect(mockFetch).toHaveBeenCalledTimes(2);
  });

  it("keeps the create form values after a network failure", async () => {
    const user = userEvent.setup();
    mockFetch.mockResolvedValueOnce(jsonResponse(tokenResponse));
    mockFetch.mockResolvedValueOnce(jsonResponse([]));
    mockFetch.mockRejectedValueOnce(new TypeError("private network detail"));
    renderApp();
    await signIn(user);
    await screen.findByText("No services registered yet");
    await user.click(screen.getByRole("link", { name: "Add a service" }));
    await user.type(screen.getByLabelText("Name"), "Retained service");
    await user.type(screen.getByLabelText("Endpoint URL"), "https://retained.example.test");
    await user.click(screen.getByRole("button", { name: "Save service" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Service data could not be reached");
    expect(screen.getByLabelText("Name")).toHaveValue("Retained service");
    expect(screen.getByLabelText("Endpoint URL")).toHaveValue("https://retained.example.test");
    expect(document.body).not.toHaveTextContent("private network detail");
  });
});
