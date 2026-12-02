import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "./App";

afterEach(() => vi.restoreAllMocks());

const renderAt = (path) =>
  render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>
  );

describe("App shell", () => {
  it("shows all seven navigation entries", () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({ ok: true, json: () => Promise.resolve({ status: "ok" }) })));
    renderAt("/");
    for (const name of ["Dashboard", "Live Monitoring", "Video Analysis", "Cameras", "Events", "Analytics", "Settings"]) {
      expect(screen.getAllByText(name).length).toBeGreaterThan(0);
    }
  });

  it("shows online status when backend is healthy", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({ ok: true, json: () => Promise.resolve({ status: "ok" }) })));
    renderAt("/");
    await waitFor(() => expect(screen.getByText("Backend online")).toBeInTheDocument());
  });

  it("shows offline status when backend is unreachable", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.reject(new Error("network"))));
    renderAt("/");
    await waitFor(() => expect(screen.getByText("Backend offline")).toBeInTheDocument());
  });

  it("renders a not-found state for unknown routes", () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.reject(new Error("x"))));
    renderAt("/nope");
    expect(screen.getByText("Page not found")).toBeInTheDocument();
  });
});
