import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation, useParams } from "react-router";
import { describe, expect, it } from "vitest";
import ServiceInventory from "../components/services/ServiceInventory";
import type { Service } from "../types/service";
import "../styles/tokens.css";
import "../styles/global.css";

const service: Service = {
  id: 42,
  name: "Public API",
  url: "https://api.example.test/health",
  description: "Public API endpoint",
  is_active: true,
  created_at: "2026-12-01T12:00:00Z",
  updated_at: "2026-12-02T12:00:00Z",
};

function CurrentPath() {
  const location = useLocation();
  return <output aria-label="Current path">{location.pathname}</output>;
}

function DetailsRoute() {
  const { serviceId } = useParams();
  return <h1>Service details for {serviceId}</h1>;
}

describe("service inventory details navigation", () => {
  it("provides a named details link that is keyboard accessible and opens the service route", async () => {
    const user = userEvent.setup();
    render(
      <MemoryRouter initialEntries={["/services"]}>
        <Routes>
          <Route
            path="/services"
            element={(
              <ServiceInventory
                state={{ status: "ready", services: [service] }}
                onRefresh={() => undefined}
                onDelete={async () => undefined}
              />
            )}
          />
          <Route path="/services/:serviceId" element={<DetailsRoute />} />
        </Routes>
        <CurrentPath />
      </MemoryRouter>,
    );

    const row = screen.getByRole("link", { name: "Public API" }).closest("tr") as HTMLElement;
    const nameLink = within(row).getByRole("link", { name: "Public API" });
    const detailsLink = within(row).getByRole("link", { name: "View details for Public API" });
    expect(nameLink).toHaveAttribute("href", "/services/42");
    expect(detailsLink).toHaveAttribute("href", "/services/42");
    expect(within(row).getByRole("link", { name: "Edit" })).toHaveAttribute("href", "/services/42/edit");
    expect(within(row).getByRole("button", { name: "Delete" })).toBeInTheDocument();

    nameLink.focus();
    await user.tab();
    expect(detailsLink).toHaveFocus();
    expect(getComputedStyle(detailsLink).outlineWidth).toBe("3px");

    await user.click(detailsLink);
    expect(screen.getByLabelText("Current path")).toHaveTextContent("/services/42");
    expect(screen.getByRole("heading", { name: "Service details for 42" })).toBeInTheDocument();
  });
});
