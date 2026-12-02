import { render } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { ToastProvider } from "../components/ui";
import { AlertsProvider } from "../hooks/useAlerts";
import { OverviewProvider } from "../hooks/useOverview";
import { ThemeProvider } from "../theme/ThemeProvider";

/** Renders a page with the same providers the real app uses. */
export function renderPage(ui, { route = "/", alerts = false } = {}) {
  const body = alerts ? <AlertsProvider>{ui}</AlertsProvider> : ui;
  return render(
    <MemoryRouter initialEntries={[route]}>
      <ThemeProvider>
        <ToastProvider>
          <OverviewProvider>{body}</OverviewProvider>
        </ToastProvider>
      </ThemeProvider>
    </MemoryRouter>
  );
}
