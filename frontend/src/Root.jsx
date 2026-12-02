// Production entry: the application is only mounted for a signed-in user (Milestone 12).
// While the session is being checked nothing is requested; signed out shows the login page; an account that must
// choose a new password sees only that form.
import { Loader2 } from "lucide-react";
import App from "./App";
import { ToastProvider } from "./components/ui";
import { AuthProvider, useAuth } from "./hooks/useAuth";
import AccountPage from "./pages/AccountPage";
import LoginPage from "./pages/LoginPage";
import { ThemeProvider } from "./theme/ThemeProvider";

const Themed = ({ children }) => (
  <ThemeProvider>
    <ToastProvider>{children}</ToastProvider>
  </ThemeProvider>
);

export function AuthGate() {
  const { status, user } = useAuth();
  if (status === "loading") {
    return (
      <Themed>
        <div className="flex min-h-screen items-center justify-center text-muted" role="status" aria-live="polite">
          <Loader2 className="mr-2 h-5 w-5 animate-spin" aria-hidden="true" /> Checking session…
        </div>
      </Themed>
    );
  }
  if (status === "unreachable") return <Themed><LoginPage unreachable /></Themed>;
  if (status !== "authenticated") return <Themed><LoginPage /></Themed>;
  if (user?.must_change_password) return <Themed><AccountPage forced /></Themed>;
  return <App />;
}

export default function Root() {
  return (
    <AuthProvider>
      <AuthGate />
    </AuthProvider>
  );
}
