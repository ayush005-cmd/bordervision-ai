import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { STORAGE_KEY } from "../theme/themes";

const ok = (body) => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(body) });
function stubFetch() {
  vi.stubGlobal("fetch", vi.fn((url) => ok(String(url).endsWith("/health") ? { status: "ok", version: "0.1.0", model_present: true } : [])));
}
const renderAt = (path = "/") => render(<MemoryRouter initialEntries={[path]}><App /></MemoryRouter>);

beforeEach(() => { localStorage.clear(); stubFetch(); });
afterEach(() => vi.restoreAllMocks());

describe("App shell", () => {
  it("the header theme switcher changes the theme at runtime and persists it", async () => {
    renderAt("/");
    const select = screen.getByLabelText("Theme");
    expect(select).toHaveValue("classic-dark");
    fireEvent.change(select, { target: { value: "premium-light" } });
    expect(document.documentElement).toHaveAttribute("data-theme", "premium-light");
    expect(JSON.parse(localStorage.getItem(STORAGE_KEY)).theme).toBe("premium-light");
    await waitFor(() => expect(screen.getByText("Backend online")).toBeInTheDocument());
  });

  it("a saved theme survives a fresh mount (page refresh)", () => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ theme: "glass", density: "default", motion: "full" }));
    renderAt("/");
    expect(document.documentElement).toHaveAttribute("data-theme", "glass");
    expect(screen.getByLabelText("Theme")).toHaveValue("glass");
  });

  it("only the VS Code theme gets the activity bar, editor tab and status bar", async () => {
    const first = renderAt("/events");
    expect(screen.queryByTestId("status-bar")).not.toBeInTheDocument();
    expect(screen.queryByTestId("activity-bar")).not.toBeInTheDocument();
    first.unmount();
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ theme: "vscode", density: "default", motion: "full" }));
    renderAt("/events");
    expect(screen.getByTestId("activity-bar")).toBeInTheDocument();
    expect(screen.getByTestId("editor-tab")).toHaveTextContent("Events");
    await waitFor(() => expect(within(screen.getByTestId("status-bar")).getByText(/backend ok/)).toBeInTheDocument());
  });

  it("navigation marks the active page", () => {
    renderAt("/analytics");
    const active = screen.getAllByRole("link", { name: "Analytics" }).find((l) => l.getAttribute("aria-current") === "page");
    expect(active).toBeTruthy();
  });

  it("small screens get a navigation drawer that opens, navigates and closes", async () => {
    renderAt("/");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Open navigation" }));
    const dlg = screen.getByRole("dialog", { name: "Navigation" });
    fireEvent.click(within(dlg).getByRole("link", { name: "Events" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(screen.getByRole("heading", { name: "Events" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Open navigation" }));
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("live monitoring is a real page (Milestone 10), not a placeholder", async () => {
    renderAt("/live");
    expect(screen.queryByText("Not implemented yet")).not.toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "Live Monitoring", level: 2 })).toBeInTheDocument();
    expect(await screen.findByText("No cameras registered")).toBeInTheDocument();
  });
});
