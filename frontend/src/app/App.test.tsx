import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { beforeEach, describe, expect, it } from "vitest";
import App from "./App";
import { AuthProvider } from "../hooks/AuthProvider";
import { ThemeProvider } from "../hooks/ThemeProvider";
import ThemeToggle from "../components/layout/ThemeToggle";

function renderApp(initialEntry = "/login") {
  return render(
    <ThemeProvider>
      <MemoryRouter initialEntries={[initialEntry]}>
        <AuthProvider>
          <App />
        </AuthProvider>
      </MemoryRouter>
    </ThemeProvider>,
  );
}

describe("application routes and theme", () => {
  beforeEach(() => {
    window.localStorage.clear();
    document.documentElement.removeAttribute("data-theme");
  });

  it("keeps login and registration available to signed-out visitors", async () => {
    const user = userEvent.setup();
    renderApp();

    expect(screen.getByRole("heading", { name: "Sign in" })).toBeInTheDocument();
    await user.click(screen.getByRole("link", { name: "Create an account" }));
    expect(await screen.findByRole("heading", { name: "Create account" })).toBeInTheDocument();
  });

  it("stores only the selected theme preference", async () => {
    const user = userEvent.setup();
    render(
      <ThemeProvider>
        <ThemeToggle />
      </ThemeProvider>,
    );
    await user.click(screen.getByRole("button", { name: "Switch to dark theme" }));

    await waitFor(() => {
      expect(document.documentElement).toHaveAttribute("data-theme", "dark");
    });
    expect(window.localStorage.getItem("service-monitor-theme")).toBe("dark");
    expect(window.localStorage.length).toBe(1);
  });

  it("keeps the not-found route available", () => {
    renderApp("/not-a-route");
    expect(screen.getByRole("heading", { name: "This route is not available" })).toBeInTheDocument();
  });
});
